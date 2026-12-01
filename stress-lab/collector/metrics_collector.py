#!/usr/bin/env python3
"""Coleta métricas reais a cada 5s e envia para stress-api / Postgres."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from typing import Any

import requests

import lab_config
from log_metrics_parser import parse_metrics_lines

SCHEMA_VERSION = 1
INTERVAL = float(os.getenv("COLLECT_INTERVAL_SEC", "5"))
API_URL = os.getenv("STRESS_API_URL", "http://stress-api:8080")
EVENT_QUEUE_KEY = lab_config.event_queue_key()
REDIS_PREFIX = lab_config.redis_prefix()

WORKER_CONTAINER = os.getenv("WORKER_CONTAINER", "confvision-worker-stress")
API_CONTAINER = os.getenv(
    "STRESS_CONTAINER_API",
    "stress-api,confvision-stress-lab-stress-api",
)
MTX_CONTAINER = os.getenv(
    "STRESS_CONTAINER_MTX",
    "stress-mediamtx,confvision-stress-lab-stress-mediamtx",
)

METRICS_LINE = re.compile(r"\[(METRICS|YOLO-METRICS)\]")

_prev_net: dict[str, float] | None = None
_prev_net_ts: float = 0.0


def _docker_cmd(args: list[str], timeout: int = 20) -> str | None:
    if not shutil.which("docker"):
        return None
    try:
        return subprocess.check_output(
            ["docker", *args],
            text=True,
            timeout=timeout,
            stderr=subprocess.STDOUT,
        ).strip()
    except Exception:
        return None


def _resolve_container(candidates: str) -> str | None:
    names = [n.strip() for n in candidates.split(",") if n.strip()]
    for needle in names:
        out = _docker_cmd(
            ["ps", "--filter", f"name={needle}", "--format", "{{.Names}}"]
        )
        if not out:
            continue
        rows = [ln for ln in out.splitlines() if ln.strip()]
        if rows:
            return rows[0]
    return None


def _docker_stats_json(name: str) -> dict[str, Any]:
    out = _docker_cmd(
        ["stats", name, "--no-stream", "--format", "{{json .}}"],
        timeout=15,
    )
    if not out:
        return {}
    try:
        return json.loads(out.splitlines()[-1])
    except Exception:
        return {}


def _docker_inspect_limits(name: str) -> dict[str, Any]:
    out = _docker_cmd(["inspect", name, "--format", "{{json .}}"], timeout=15)
    if not out:
        return {}
    try:
        data = json.loads(out)
        if isinstance(data, list):
            data = data[0] if data else {}
        host = data.get("HostConfig") or {}
        state = data.get("State") or {}
        nano = host.get("NanoCpus") or 0
        mem_limit = host.get("Memory") or 0
        cpu_quota = host.get("CpuQuota")
        cpu_period = host.get("CpuPeriod")
        cpu_limit = None
        if nano and nano > 0:
            cpu_limit = nano / 1e9
        elif cpu_quota and cpu_period and cpu_period > 0:
            cpu_limit = float(cpu_quota) / float(cpu_period)
        return {
            "cpu_limit_cores": cpu_limit,
            "memory_limit_bytes": int(mem_limit) if mem_limit else None,
            "memory_reservation_bytes": host.get("MemoryReservation") or None,
            "state": state.get("Status"),
            "running": state.get("Running"),
            "mem_limit_from_stats": data.get("HostConfig", {}).get("Memory"),
        }
    except Exception:
        return {}


def collect_container(role: str, candidates: str) -> dict[str, Any]:
    name = _resolve_container(candidates)
    if not name:
        return {"role": role, "resolved_name": None, "found": False}
    stats = _docker_stats_json(name)
    limits = _docker_inspect_limits(name)
    mem_pct = stats.get("MemPerc", "").replace("%", "")
    cpu_pct = stats.get("CPUPerc", "").replace("%", "")
    payload: dict[str, Any] = {
        "role": role,
        "resolved_name": name,
        "found": True,
        "state": limits.get("state"),
        "running": limits.get("running"),
        "cpu_percent": float(cpu_pct) if cpu_pct else None,
        "memory_usage": stats.get("MemUsage"),
        "memory_percent": float(mem_pct) if mem_pct else None,
        "memory_limit_bytes": limits.get("memory_limit_bytes"),
        "cpu_limit_cores": limits.get("cpu_limit_cores"),
        "block_io": stats.get("BlockIO"),
        "net_io": stats.get("NetIO"),
        "pids": stats.get("PIDs"),
    }
    return payload


def collect_system() -> dict[str, Any]:
    data: dict[str, Any] = {}
    try:
        import psutil  # type: ignore

        data["cpu_count_logical"] = psutil.cpu_count(logical=True)
        data["cpu_count_physical"] = psutil.cpu_count(logical=False)
        data["cpu_percent_total"] = psutil.cpu_percent(interval=None)
        data["cpu_percent_per_core"] = psutil.cpu_percent(
            interval=None, percpu=True
        )
        vm = psutil.virtual_memory()
        data["ram_total_bytes"] = vm.total
        data["ram_available_bytes"] = vm.available
        data["ram_used_bytes"] = vm.total - vm.available
        data["ram_percent_used"] = vm.percent
        swap = psutil.swap_memory()
        data["swap_used_bytes"] = swap.used
        du = psutil.disk_usage("/")
        data["disk_total_bytes"] = du.total
        data["disk_used_bytes"] = du.used
        data["disk_free_bytes"] = du.free
        data["disk_percent_used"] = du.percent
        data["uptime_sec"] = max(0.0, time.time() - psutil.boot_time())
        global _prev_net, _prev_net_ts
        net = psutil.net_io_counters()
        now = time.monotonic()
        if net:
            data["net_bytes_sent"] = net.bytes_sent
            data["net_bytes_recv"] = net.bytes_recv
            if _prev_net and _prev_net_ts > 0:
                dt = max(0.001, now - _prev_net_ts)
                data["net_send_bps"] = (
                    net.bytes_sent - _prev_net["bytes_sent"]
                ) / dt
                data["net_recv_bps"] = (
                    net.bytes_recv - _prev_net["bytes_recv"]
                ) / dt
            _prev_net = {"bytes_sent": net.bytes_sent, "bytes_recv": net.bytes_recv}
            _prev_net_ts = now
    except Exception as exc:
        data["error"] = str(exc)[:200]
    return data


def collect_redis(rds) -> dict[str, Any]:
    out: dict[str, Any] = {"event_queue_key": EVENT_QUEUE_KEY}
    try:
        out["event_queue_len"] = int(rds.llen(EVENT_QUEUE_KEY))
    except Exception as exc:
        out["event_queue_error"] = str(exc)[:120]
        out["event_queue_len"] = None
    queues: dict[str, int] = {}
    try:
        match = f"{REDIS_PREFIX}*"
        scanned = 0
        for key in rds.scan_iter(match=match, count=32):
            scanned += 1
            if scanned > 40:
                break
            try:
                if rds.type(key) == "list":
                    queues[key] = int(rds.llen(key))
            except Exception:
                continue
        out["prefix"] = REDIS_PREFIX
        out["list_queues"] = queues
    except Exception as exc:
        out["scan_error"] = str(exc)[:120]
    return out


def tail_worker_metric_lines(container: str, lines: int = 120) -> list[str]:
    if not shutil.which("docker"):
        return []
    name = _resolve_container(container)
    if not name:
        name = container
    out = _docker_cmd(
        ["logs", name, "--tail", str(lines)],
        timeout=25,
    )
    if not out:
        return []
    return [ln for ln in out.splitlines() if METRICS_LINE.search(ln)]


def event_counts_db() -> dict[str, Any]:
    try:
        with lab_config.connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
SELECT status, COUNT(*) FROM vis_evento WHERE teste GROUP BY status"""
            )
            by_status = dict(cur.fetchall())
            cur.execute(
                "SELECT COUNT(*) FROM vis_camera WHERE ativo AND deteccao_humano"
            )
            ativas = cur.fetchone()[0]
        return {"eventos_por_status": by_status, "cameras_ativas_db": ativas}
    except Exception as exc:
        return {"error": str(exc)[:200]}


def build_yolo_summary(parsed: dict[str, Any]) -> dict[str, Any]:
    cams = parsed.get("cameras") or []
    if not cams:
        return {
            "cameras_with_metrics": 0,
            "yolo_log_lines": len(parsed.get("yolo_metrics_lines") or []),
        }
    def _avg_field(field: str) -> float | None:
        vals = [
            float(c[field])
            for c in cams
            if c.get(field) is not None and isinstance(c.get(field), (int, float))
        ]
        if not vals:
            return None
        return sum(vals) / len(vals)

    return {
        "cameras_with_metrics": len(cams),
        "fps_recebido_avg": _avg_field("fps_recebido"),
        "fps_analisado_avg": _avg_field("fps_analisado"),
        "yolo_inference_ms_medio_avg": _avg_field("yolo_inference_ms_medio"),
        "yolo_inference_ms_p95_avg": _avg_field("yolo_inference_ms_p95"),
        "inferencias_sum": sum(int(c.get("inferencias") or 0) for c in cams),
        "yolo_log_lines": len(parsed.get("yolo_metrics_lines") or []),
        "per_camera": [
            {
                "camera_id": c.get("camera_id"),
                "fps_recebido": c.get("fps_recebido"),
                "fps_analisado": c.get("fps_analisado"),
                "inferencias": c.get("inferencias"),
                "yolo_inference_ms_medio": c.get("yolo_inference_ms_medio"),
                "yolo_inference_ms_p95": c.get("yolo_inference_ms_p95"),
                "yolo_total_ms_medio": c.get("yolo_total_ms_medio"),
                "yolo_fila_ms_medio": c.get("yolo_fila_ms_medio"),
                "gate": c.get("gate"),
            }
            for c in cams
        ],
    }


def build_payload() -> dict[str, Any]:
    lines = tail_worker_metric_lines(WORKER_CONTAINER)
    parsed = parse_metrics_lines(lines[-40:])
    return {
        "schema_version": SCHEMA_VERSION,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "source": "stress-collector",
        "system": collect_system(),
        "containers": {
            "stress-api": collect_container("stress-api", API_CONTAINER),
            "confvision-worker-stress": collect_container(
                "worker", WORKER_CONTAINER
            ),
            "stress-mediamtx": collect_container("stress-mediamtx", MTX_CONTAINER),
        },
        "redis": {},
        "worker": {
            "container_query": WORKER_CONTAINER,
            "metrics_log": parsed,
            "eventos_db": event_counts_db(),
        },
        "yolo": build_yolo_summary(parsed),
        # Compatibilidade painel legado (ultima_metrica)
        "filas": {},
        "eventos": {},
        "infra": {},
        "worker_metrics_lines": lines[-20:],
    }


def main() -> None:
    print(
        f"[collector] schema_version={SCHEMA_VERSION} interval={INTERVAL}s api={API_URL}",
        flush=True,
    )
    try:
        rds = lab_config.redis_client()
    except Exception as exc:
        print(f"[collector] redis indisponivel: {exc}", flush=True)
        rds = None
    while True:
        payload = build_payload()
        if rds is not None:
            try:
                payload["redis"] = collect_redis(rds)
            except Exception as exc:
                payload["redis"] = {"error": str(exc)[:200]}
        else:
            payload["redis"] = {"error": "redis_client_unavailable"}
        q_len = payload["redis"].get("event_queue_len")
        payload["filas"] = {"eventos_redis": q_len}
        payload["eventos"] = payload["worker"].get("eventos_db") or {}
        worker_d = payload["containers"].get("confvision-worker-stress") or {}
        if worker_d.get("found"):
            payload["infra"]["worker_docker"] = {
                "Name": worker_d.get("resolved_name"),
                "CPUPerc": worker_d.get("cpu_percent"),
                "MemPerc": worker_d.get("memory_percent"),
                "MemUsage": worker_d.get("memory_usage"),
            }
        if payload["system"].get("ram_percent_used") is not None:
            payload["infra"]["ram_percent_used"] = payload["system"]["ram_percent_used"]
        try:
            resp = requests.post(
                f"{API_URL.rstrip('/')}/api/stress/metrics",
                json=payload,
                timeout=12,
            )
            resp.raise_for_status()
        except Exception as exc:
            print(f"[collector] falha ingest: {exc}", flush=True)
        else:
            cores = payload["system"].get("cpu_count_logical")
            print(
                f"[collector] ok fila={q_len} cores={cores} "
                f"cam_metrics={payload['yolo'].get('cameras_with_metrics', 0)}",
                flush=True,
            )
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()