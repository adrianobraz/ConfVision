"""Serviço ConfVision: auth RTMP (MediaMTX) + ban/desban + falhas.

EasyPanel:
  Arguments: -u rtmp_guard_main.py

Porta padrão: 8100
"""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional
from urllib.parse import parse_qs, urlparse

from rtmp_ban import BanStore
from rtmp_guard import RtmpGuard
from rtmp_online import listar_online
from rtmp_publish_health import PublishHealthStore
from rtmp_token import publish_secret
from rtmp_watch import RtmpLogParser, RtmpWatchStore, follow_file


def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def _env_bool(name: str, default: str = "1") -> bool:
    v = _env(name, default).lower()
    return v in ("1", "true", "yes", "sim")


BANS = BanStore(
    _env("RTMP_BAN_JSON", "/recordings/rtmp_bans.json"),
    max_fails=int(_env("RTMP_BAN_MAX_FAILS", "3") or "3"),
    window_sec=int(_env("RTMP_BAN_WINDOW_SEC", "60") or "60"),
    ban_ttl_sec=int(_env("RTMP_BAN_TTL_SEC", "3600") or "3600"),
    soft_max_fails=int(_env("RTMP_BAN_SOFT_MAX_FAILS", "0") or "0"),
    soft_window_sec=int(_env("RTMP_BAN_SOFT_WINDOW_SEC", "300") or "300"),
    soft_ban_ttl_sec=int(_env("RTMP_BAN_SOFT_TTL_SEC", "600") or "600"),
    auto_unban_on_publish=_env_bool("RTMP_BAN_AUTO_UNBAN", "1"),
)
GUARD = RtmpGuard(BANS)
STORE = RtmpWatchStore(
    max_items=int(_env("RTMP_WATCH_MAX", "500") or "500"),
    dedupe_sec=int(_env("RTMP_WATCH_DEDUPE_SEC", "60") or "60"),
)
HEALTH = PublishHealthStore(_env("RTMP_PUBLISH_HEALTH_JSON", "/recordings/rtmp_publish_health.json"))
ADMIN_KEY = _env("RTMP_GUARD_ADMIN_KEY")


def _online_paths() -> set[str]:
    data = listar_online(fallback_publishers=PARSER.publishers)
    out: set[str] = set()
    for item in data.get("dados") or []:
        if isinstance(item, dict):
            p = str(item.get("path") or "").strip().rstrip("/")
            if p:
                out.add(p)
    return out


class _WatchWithBan(RtmpLogParser):
    """Falhas → auto-ban (limiar por motivo); publish OK → health + desban."""

    def _handle_rtmp_conn(self, ts: str, sub: str, msg: str):
        from rtmp_watch import RE_CONN, RE_PUBLISH

        cm = RE_CONN.match(sub) if sub else None
        if cm:
            pub = RE_PUBLISH.search(msg or "")
            if pub:
                HEALTH.registrar_publish(
                    pub.group(1).rstrip("/"),
                    ip=cm.group("ip"),
                    fonte="log",
                )
                BANS.registrar_sucesso(cm.group("ip"))

        falha = super()._handle_rtmp_conn(ts, sub, msg)
        if falha and falha.motivo_codigo in (
            "eof_sem_publish",
            "path_barra_final",
            "auth_falhou",
            "path_invalido",
            "chave_invalida",
        ):
            motivo = falha.motivo_codigo
            if motivo == "auth_falhou":
                raw = (falha.motivo_raw or "").lower()
                if "chave_invalida" in raw or "invalid credentials" in raw:
                    motivo = "chave_invalida"
                elif "path_invalido" in raw or "invalid path" in raw:
                    motivo = "path_invalido"
            BANS.registrar_falha(falha.ip, motivo=motivo)
        return falha


PARSER = _WatchWithBan(STORE)


def _admin_ok(handler: BaseHTTPRequestHandler) -> bool:
    if not ADMIN_KEY:
        return True
    key = handler.headers.get("X-RTMP-Guard-Key") or ""
    if key == ADMIN_KEY:
        return True
    u = urlparse(handler.path)
    qs = parse_qs(u.query)
    return (qs.get("key") or [""])[0] == ADMIN_KEY


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _json(self, code: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            n = 0
        raw = self.rfile.read(n) if n > 0 else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-RTMP-Guard-Key")
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        path = u.path.rstrip("/") or "/"

        if path in ("/", "/health"):
            self._json(
                200,
                {
                    "status": "ok",
                    "service": "confvision-rtmp-guard",
                    "secret_configured": bool(publish_secret()),
                    "bans": len(BANS.listar()),
                },
            )
            return

        if path == "/falhas":
            if not _admin_ok(self):
                self._json(401, {"status": "nao autorizado"})
                return
            limit = int((qs.get("limit") or ["100"])[0] or "100")
            ip = (qs.get("ip") or [""])[0]
            stream = (qs.get("path") or [""])[0]
            self._json(
                200,
                {
                    "status": "ok",
                    "dados": STORE.listar(limit=limit, ip=ip, path=stream),
                    "resumo": STORE.resumo(),
                },
            )
            return

        if path == "/resumo":
            if not _admin_ok(self):
                self._json(401, {"status": "nao autorizado"})
                return
            self._json(200, {"status": "ok", "dados": STORE.resumo()})
            return

        if path == "/bans":
            if not _admin_ok(self):
                self._json(401, {"status": "nao autorizado"})
                return
            self._json(200, {"status": "ok", "dados": BANS.listar()})
            return

        if path == "/online":
            if not _admin_ok(self):
                self._json(401, {"status": "nao autorizado"})
                return
            self._json(200, listar_online(fallback_publishers=PARSER.publishers))
            return

        if path == "/health/publishers":
            if not _admin_ok(self):
                self._json(401, {"status": "nao autorizado"})
                return
            offline_apos = int((qs.get("offline_apos") or ["300"])[0] or "300")
            online = _online_paths()
            self._json(
                200,
                {
                    "status": "ok",
                    "dados": HEALTH.listar(online_paths=online, offline_apos_sec=offline_apos),
                    "resumo": HEALTH.resumo(online_paths=online),
                    "online_paths": sorted(online),
                },
            )
            return

        self._json(404, {"status": "nao encontrado"})

    def do_POST(self):
        u = urlparse(self.path)
        path = u.path.rstrip("/") or "/"

        if path == "/auth":
            payload = self._read_json()
            code, motivo, meta = GUARD.authorize(payload)
            # MediaMTX: 2xx = ok; qualquer outro = fail
            body = {
                "status": "ok" if code < 300 else "negado",
                "motivo": motivo,
                "path": meta.get("path") or "",
                "hash": meta.get("hash") or "",
                "camera_id": meta.get("camera_id") or "",
                "plano": meta.get("plano") or "",
            }
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            action = str(payload.get("action") or "").strip().lower()
            ip = str(payload.get("ip") or "").strip() or "-"
            path_v = meta.get("path") or payload.get("path") or "-"
            hash_v = meta.get("hash") or "-"
            cam_v = meta.get("camera_id") if meta.get("camera_id") != "" else "-"
            plano_v = meta.get("plano") or "-"
            if code >= 400:
                print(
                    f"[RTMP-GUARD] NEGADO action={action} ip={ip} path={path_v} "
                    f"hash={hash_v} camera_id={cam_v} plano={plano_v} motivo={motivo}",
                    flush=True,
                )
            elif action in ("publish", "read", "playback"):
                print(
                    f"[RTMP-GUARD] OK {action} ip={ip} path={path_v} "
                    f"hash={hash_v} camera_id={cam_v} plano={plano_v} motivo={motivo}",
                    flush=True,
                )
                if action == "publish" and code < 300 and ip and ip != "-":
                    p = str(path_v or "").strip().rstrip("/")
                    if p:
                        HEALTH.registrar_publish(
                            p,
                            ip=ip,
                            camera_id=meta.get("camera_id"),
                            fonte="auth",
                        )
                    BANS.registrar_sucesso(ip)
            return

        if path == "/ban":
            if not _admin_ok(self):
                self._json(401, {"status": "nao autorizado"})
                return
            data = self._read_json()
            ip = str(data.get("ip") or "").strip()
            if not ip:
                self._json(400, {"status": "ip obrigatorio"})
                return
            motivo = str(data.get("motivo") or "manual").strip() or "manual"
            ttl = data.get("ttl_sec")
            entry = BANS.ban(
                ip,
                motivo=motivo,
                manual=True,
                ttl_sec=int(ttl) if ttl is not None else None,
            )
            self._json(200, {"status": "ok", "dados": entry.to_dict()})
            return

        if path == "/unban":
            if not _admin_ok(self):
                self._json(401, {"status": "nao autorizado"})
                return
            data = self._read_json()
            ip = str(data.get("ip") or "").strip()
            if not ip:
                self._json(400, {"status": "ip obrigatorio"})
                return
            ok = BANS.unban(ip)
            self._json(200, {"status": "ok", "desbanido": ok, "ip": ip})
            return

        if path == "/cache/invalidate":
            if not _admin_ok(self):
                self._json(401, {"status": "nao autorizado"})
                return
            data = self._read_json()
            cid = data.get("vis_camera_id") or data.get("camera_id")
            if cid is None:
                self._json(400, {"status": "vis_camera_id obrigatorio"})
                return
            GUARD.cache.invalidate(int(cid))
            try:
                from config_cache import invalidate_rtmp_auth
                from rtmp_token import chave_rtmp

                hash_ = chave_rtmp(int(cid))
                invalidate_rtmp_auth(int(cid), hash_ or None)
            except Exception:
                pass
            self._json(200, {"status": "ok"})
            return

        self._json(404, {"status": "nao encontrado"})


def _stream_status_sync_loop() -> None:
    """Opcional: pede ao ConfCam para alinhar vis_camera.status com /online."""
    import time

    import requests

    from vis_api_auth import vis_api_headers

    base = _env("XANO_BASE_URL").rstrip("/")
    if not base or not _env_bool("STREAM_STATUS_SYNC_ENABLED", "0"):
        return
    interval = max(30, int(_env("STREAM_STATUS_SYNC_SEC", "90") or "90"))
    url = f"{base}/ops/vis_camera/sync_stream_status"
    while True:
        time.sleep(interval)
        try:
            resp = requests.post(url, json={}, headers=vis_api_headers(), timeout=25)
            if resp.status_code >= 400:
                print(
                    f"[RTMP-GUARD] sync_stream_status HTTP {resp.status_code}",
                    flush=True,
                )
        except Exception as exc:
            print(f"[RTMP-GUARD] sync_stream_status falhou: {exc}", flush=True)


def main():
    log_file = _env("MTX_LOG_FILE", "/recordings/mediamtx.log")
    json_out = _env("RTMP_WATCH_JSON", "/recordings/rtmp_falhas.json")
    port = int(_env("RTMP_GUARD_HTTP_PORT", "8100") or "8100")

    print(
        f"[RTMP-GUARD] START | auth+ban+watch | log={log_file} | http=:{port} | secret={'sim' if publish_secret() else 'NAO'}",
        flush=True,
    )
    print(
        f"[RTMP-GUARD] ban hard={BANS.hard.max_fails}/{BANS.hard.window_sec}s "
        f"soft_eof={BANS.soft.max_fails}/{BANS.soft.window_sec}s auto_unban={'sim' if BANS.auto_unban_on_publish else 'nao'}",
        flush=True,
    )

    t = threading.Thread(
        target=follow_file,
        args=(log_file, PARSER, STORE, json_out),
        name="rtmp-log-follow",
        daemon=True,
    )
    t.start()

    threading.Thread(
        target=_stream_status_sync_loop,
        name="stream-status-sync",
        daemon=True,
    ).start()

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(
        f"[RTMP-GUARD] HTTP 0.0.0.0:{port}  POST /auth /ban /unban  "
        f"GET /falhas /bans /online /health/publishers /health",
        flush=True,
    )
    server.serve_forever()


if __name__ == "__main__":
    main()
