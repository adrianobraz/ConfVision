"""API de teste compatível com o worker ConfVision (paths usados por xano_client)."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from typing import Any

import redis
from fastapi import FastAPI, Header, HTTPException, Request

import lab_config
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from storage.local_backend import ensure_layout, resolve_serve_path

API_KEY = os.getenv("STRESS_API_KEY", "stress-lab-key")
PANEL_TOKEN = os.getenv("STRESS_PANEL_TOKEN", "").strip()
EVENT_QUEUE_KEY = lab_config.event_queue_key()


def _lab_root() -> str:
    root = os.getenv("STRESS_LAB_ROOT", "").strip()
    if root:
        return root
    return os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


app = FastAPI(title="ConfVision Stress Lab API", version="0.1.0")


def _apply_migration_003() -> None:
    try:
        from scripts.apply_migration_003 import main as apply003

        apply003()
    except Exception as exc:
        print(f"[stress-api] migration 003 ignorada: {exc}", flush=True)


@app.on_event("startup")
def _storage_startup():
    if lab_config.storage_backend() == "local":
        ensure_layout()
    _apply_migration_003()


def _active_run_id(cur) -> int | None:
    cur.execute(
        """
SELECT id FROM stress_test_run
WHERE ended_at IS NULL
ORDER BY started_at DESC
LIMIT 1"""
    )
    row = cur.fetchone()
    return int(row[0]) if row else None


def _parse_collected_at(body: dict) -> datetime:
    raw = body.get("collected_at")
    if not raw:
        return datetime.now(timezone.utc)
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return datetime.now(timezone.utc)


def _auth(key: str | None) -> None:
    if API_KEY and key != API_KEY:
        raise HTTPException(status_code=401, detail="X-Vis-Worker-Key invalido")


def _panel_auth(token: str | None) -> None:
    if not PANEL_TOKEN:
        raise HTTPException(
            status_code=503,
            detail="STRESS_PANEL_TOKEN nao configurado — painel somente leitura",
        )
    if not token or token != PANEL_TOKEN:
        raise HTTPException(status_code=401, detail="Token do painel invalido")


def _db():
    return lab_config.connect()


def _redis() -> redis.Redis:
    return lab_config.redis_client()


@app.get("/health")
def health():
    return {"ok": True, "ts": datetime.now(timezone.utc).isoformat()}


@app.get("/storage/{category}/{subpath:path}")
def storage_get(category: str, subpath: str):
    try:
        path = resolve_serve_path(category, subpath)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="arquivo nao encontrado") from exc
    media = "application/octet-stream"
    if subpath.lower().endswith(".jpg") or subpath.lower().endswith(".jpeg"):
        media = "image/jpeg"
    elif subpath.lower().endswith(".mp4"):
        media = "video/mp4"
    return FileResponse(path, media_type=media)


@app.get("/vis_camera_sync_ativas")
def vis_camera_sync_ativas(
    request: Request,
    x_vis_worker_key: str | None = Header(None, alias="X-Vis-Worker-Key"),
):
    _auth(x_vis_worker_key)
    q = request.query_params
    worker_id = (q.get("worker_id") or "").strip()
    with _db() as conn, conn.cursor() as cur:
        sql = """
SELECT c.id, c.ativo, c.bloqueado, c.nome, c.id_franqueado, c.id_cliente,
       c.id_dispositivo, c.conta, c.particao, c.canal, c.setor, c.protocolo,
       c.fonte_ingresso, c.rtsp_url_sec, c.confianca_min, c.cooldown_seg,
       c.somente_armado, c.deteccao_humano, c.captura_analitico, c.analitico_pausado,
       c.evento_grava_foto, c.evento_grava_video, c.modo_deteccao, c.worker_id,
       c.vis_mediamtx_node_id, n.rtsp_internal AS mediamtx_rtsp_base
FROM vis_camera c
LEFT JOIN vis_mediamtx_node n ON n.id = c.vis_mediamtx_node_id
WHERE c.ativo = TRUE AND c.deteccao_humano = TRUE
  AND COALESCE(c.analitico_pausado, FALSE) = FALSE
"""
        args: list[Any] = []
        if worker_id:
            sql += " AND c.worker_id = %s"
            args.append(worker_id)
        sql += " ORDER BY c.id"
        cur.execute(sql, args)
        cols = [d[0] for d in cur.description]
        cameras = [dict(zip(cols, row)) for row in cur.fetchall()]

        cur.execute(
            """
SELECT id, vis_camera_id, nome, ativo, poligono_json, cor
FROM vis_camera_area WHERE ativo = TRUE ORDER BY vis_camera_id, id"""
        )
        acols = [d[0] for d in cur.description]
        areas = []
        for row in cur.fetchall():
            item = dict(zip(acols, row))
            if isinstance(item.get("poligono_json"), (dict, list)):
                item["poligono_json"] = json.dumps(item["poligono_json"])
            areas.append(item)

    version = f"stress-{len(cameras)}-{len(areas)}-{int(time.time())}"
    return {
        "dados": {
            "unchanged": False,
            "config_version": version,
            "cameras": cameras,
            "areas": areas,
            "gravacao": [],
        }
    }


@app.post("/vis_evento")
async def vis_evento_create(request: Request, x_vis_worker_key: str | None = Header(None)):
    _auth(x_vis_worker_key)
    body = await request.json()
    with _db() as conn, conn.cursor() as cur:
        cur.execute(
            """
INSERT INTO vis_evento (
    vis_camera_id, id_franqueado, id_cliente, tipo_deteccao, confianca, status, clip_count, teste
) VALUES (%s, %s, %s, %s, %s, %s, %s, TRUE)
RETURNING id, created_at""",
            (
                body.get("vis_camera_id"),
                body.get("id_franqueado"),
                body.get("id_cliente"),
                body.get("tipo_deteccao") or "humano",
                body.get("confianca"),
                body.get("status") or "capturando",
                int(body.get("clip_count") or 0),
            ),
        )
        row = cur.fetchone()
        conn.commit()
        evento_id = row[0]
    return {"id": evento_id, "dados": {"id": evento_id}}


@app.put("/vis_evento/{evento_id}")
async def vis_evento_put(
    evento_id: int,
    request: Request,
    x_vis_worker_key: str | None = Header(None),
):
    _auth(x_vis_worker_key)
    body = await request.json()
    fields = []
    args: list[Any] = []
    for key in (
        "status",
        "snapshot_url",
        "video_url",
        "clip_count",
        "processado",
        "confianca",
        "bbox_json",
    ):
        if key in body:
            fields.append(f"{key} = %s")
            args.append(body[key])
    if not fields:
        return {"id": evento_id}
    args.append(evento_id)
    with _db() as conn, conn.cursor() as cur:
        cur.execute(f"UPDATE vis_evento SET {', '.join(fields)} WHERE id = %s", args)
        conn.commit()
    return {"id": evento_id}


@app.post("/vis_evento_finalizar")
async def vis_evento_finalizar(request: Request, x_vis_worker_key: str | None = Header(None)):
    _auth(x_vis_worker_key)
    body = await request.json()
    evento_id = int(body["vis_evento_id"])
    with _db() as conn, conn.cursor() as cur:
        cur.execute(
            """
UPDATE vis_evento SET
  snapshot_url = COALESCE(%s, snapshot_url),
  video_url = COALESCE(%s, video_url),
  status = %s,
  clip_count = COALESCE(%s, clip_count),
  clip_duracao_seg = COALESCE(%s, clip_duracao_seg),
  processado = COALESCE(%s, processado),
  bbox_json = COALESCE(%s, bbox_json)
WHERE id = %s""",
            (
                body.get("snapshot_url"),
                body.get("video_url"),
                body.get("status") or "pronto",
                body.get("clip_count"),
                body.get("clip_duracao_seg"),
                body.get("processado"),
                body.get("bbox_json"),
                evento_id,
            ),
        )
        conn.commit()
    return {"id": evento_id, "status": body.get("status") or "pronto"}


@app.post("/vis_worker_ping")
async def vis_worker_ping(request: Request, x_vis_worker_key: str | None = Header(None)):
    _auth(x_vis_worker_key)
    body = await request.json()
    return {"ok": True, "received": body}


@app.post("/vis_evento_clip")
async def vis_evento_clip(request: Request, x_vis_worker_key: str | None = Header(None)):
    _auth(x_vis_worker_key)
    return await request.json()


@app.get("/api/stress/status")
def stress_status():
    with _db() as conn, conn.cursor() as cur:
        cur.execute(
            """
SELECT cameras_enabled, profile, status, max_cameras_lab, emergency, load_armed
FROM stress_lab_control WHERE id=1"""
        )
        ctrl = cur.fetchone()
        cur.execute("SELECT COUNT(*) FROM vis_camera WHERE ativo AND deteccao_humano")
        cadastradas = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM vis_evento WHERE teste")
        eventos = cur.fetchone()[0]
        cur.execute(
            "SELECT COUNT(*) FROM vis_evento WHERE teste AND status = 'pronto'"
        )
        prontos = cur.fetchone()[0]
        cur.execute(
            "SELECT COUNT(*) FROM vis_evento WHERE teste AND status NOT IN ('pronto', 'erro')"
        )
        pendentes = cur.fetchone()[0]
    r = _redis()
    q_len = r.llen(EVENT_QUEUE_KEY) if r else 0
    metrics = None
    try:
        with _db() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT payload FROM stress_metrics ORDER BY collected_at DESC LIMIT 1"
            )
            row = cur.fetchone()
            if row:
                metrics = row[0]
    except Exception:
        metrics = None
    return {
        "control": {
            "cameras_enabled": ctrl[0],
            "profile": ctrl[1],
            "status": ctrl[2],
            "max_cameras_lab": ctrl[3],
            "emergency": ctrl[4],
            "load_armed": ctrl[5],
        },
        "cameras": {
            "cadastradas_ativas": cadastradas,
            "configuradas_vs_processadas_hint": (
                "Compare cadastradas com log [SYNC] do worker"
            ),
        },
        "eventos": {
            "total_teste": eventos,
            "prontos": prontos,
            "pendentes_captura": pendentes,
        },
        "filas": {"eventos_redis": q_len},
        "ultima_metrica": metrics,
    }


@app.post("/api/stress/control/arm")
async def control_arm(
    request: Request,
    x_stress_panel_token: str | None = Header(None, alias="X-Stress-Panel-Token"),
):
    _panel_auth(x_stress_panel_token)
    body = await request.json() if request.headers.get("content-type") else {}
    from control.lab_control import arm_test

    profile = (body or {}).get("profile") or "video"
    note = (body or {}).get("note") or "armed_from_panel"
    return arm_test(profile=profile, note=note)


@app.post("/api/stress/control/stop")
async def control_stop(
    x_stress_panel_token: str | None = Header(None, alias="X-Stress-Panel-Token"),
):
    _panel_auth(x_stress_panel_token)
    from control.lab_control import stop_load

    return stop_load()


@app.post("/api/stress/control/emergency")
async def control_emergency(
    request: Request,
    x_stress_panel_token: str | None = Header(None, alias="X-Stress-Panel-Token"),
):
    _panel_auth(x_stress_panel_token)
    body = {}
    try:
        body = await request.json()
    except Exception:
        pass
    from control.lab_control import emergency_stop

    reason = (body or {}).get("reason") or "emergency_panel"
    return emergency_stop(reason=reason)


@app.post("/api/stress/control/clear-emergency")
async def control_clear_emergency(
    x_stress_panel_token: str | None = Header(None, alias="X-Stress-Panel-Token"),
):
    _panel_auth(x_stress_panel_token)
    from control.lab_control import clear_emergency

    return clear_emergency()


@app.get("/api/stress/runs")
def stress_runs(limit: int = 20):
    with _db() as conn, conn.cursor() as cur:
        cur.execute(
            """
SELECT id, started_at, ended_at, profile, cameras_target, status, abort_reason
FROM stress_test_run ORDER BY started_at DESC LIMIT %s
""",
            (min(100, max(1, limit)),),
        )
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, row)) for row in cur.fetchall()]
    return {"runs": rows}


@app.post("/api/stress/metrics")
async def ingest_metrics(request: Request):
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="payload invalido")
    collected_at = _parse_collected_at(body)
    schema_version = int(body.get("schema_version") or 0)
    kind = "collector" if schema_version >= 1 else "legacy"
    blob = json.dumps(body)
    sample_persisted = False
    sample_error: str | None = None
    with _db() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO stress_metrics (payload) VALUES (%s::jsonb)", (blob,))
        run_id = _active_run_id(cur)
        try:
            cur.execute(
                """
INSERT INTO stress_metric_sample (run_id, kind, ts, payload)
VALUES (%s, %s, %s, %s::jsonb)""",
                (run_id, kind, collected_at, blob),
            )
            sample_persisted = True
        except Exception as exc:
            sample_error = str(exc)[:300]
            print(f"[stress-api] stress_metric_sample: {sample_error}", flush=True)
        conn.commit()
    out: dict[str, Any] = {
        "ok": True,
        "kind": kind,
        "schema_version": schema_version,
        "sample_persisted": sample_persisted,
    }
    if sample_error:
        out["sample_warning"] = sample_error
    return out


@app.get("/")
def dashboard():
    path = os.path.join(_lab_root(), "dashboard", "index.html")
    return FileResponse(path)


static_dir = os.path.join(_lab_root(), "dashboard")
if os.path.isdir(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")