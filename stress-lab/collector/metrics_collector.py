#!/usr/bin/env python3
"""Coleta métricas a cada 5s e envia para stress-api / Postgres."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone

import psycopg
import redis
import requests

INTERVAL = float(os.getenv("COLLECT_INTERVAL_SEC", "5"))
DATABASE_URL = os.getenv(
    "STRESS_DATABASE_URL", "postgresql://stress:stress@stress-postgres:5432/stresslab"
)
API_URL = os.getenv("STRESS_API_URL", "http://stress-api:8080")
REDIS_URL = os.getenv("STRESS_REDIS_URL", "redis://stress-redis:6379/0")
EVENT_QUEUE_KEY = os.getenv("EVENT_QUEUE_KEY", "confvision:eventos")
WORKER_CONTAINER = os.getenv("WORKER_CONTAINER", "confvision-worker-stress")

METRICS_LINE = re.compile(r"\[METRICS\]")


def docker_stats(container: str) -> dict:
    if not shutil.which("docker"):
        return {}
    try:
        out = subprocess.check_output(
            ["docker", "stats", container, "--no-stream", "--format", "{{json .}}"],
            text=True,
            timeout=15,
        ).strip()
        if out:
            return json.loads(out.splitlines()[-1])
    except Exception:
        pass
    return {}


def host_mem() -> dict:
    try:
        import psutil  # type: ignore

        v = psutil.virtual_memory()
        return {
            "ram_total_mb": round(v.total / (1024 * 1024)),
            "ram_available_mb": round(v.available / (1024 * 1024)),
            "ram_percent_used": v.percent,
            "swap_used_mb": round(psutil.swap_memory().used / (1024 * 1024)),
        }
    except Exception:
        return {}


def tail_worker_metrics(container: str, lines: int = 80) -> list[str]:
    if not shutil.which("docker"):
        return []
    try:
        out = subprocess.check_output(
            ["docker", "logs", container, "--tail", str(lines)],
            text=True,
            stderr=subprocess.STDOUT,
            timeout=20,
        )
        return [ln for ln in out.splitlines() if METRICS_LINE.search(ln)]
    except Exception:
        return []


def event_counts() -> dict:
    with psycopg.connect(DATABASE_URL) as conn, conn.cursor() as cur:
        cur.execute(
            """
SELECT status, COUNT(*) FROM vis_evento WHERE teste GROUP BY status"""
        )
        by_status = dict(cur.fetchall())
        cur.execute("SELECT COUNT(*) FROM vis_camera WHERE ativo AND deteccao_humano")
        ativas = cur.fetchone()[0]
    return {"eventos_por_status": by_status, "cameras_ativas_db": ativas}


def main() -> None:
    rds = redis.from_url(REDIS_URL, decode_responses=True)
    while True:
        payload = {
            "collected_at": datetime.now(timezone.utc).isoformat(),
            "infra": {},
            "filas": {},
            "eventos": {},
            "worker_metrics_lines": [],
        }
        dstats = docker_stats(WORKER_CONTAINER)
        if dstats:
            payload["infra"]["worker_docker"] = dstats
        mem = host_mem()
        if mem:
            payload["infra"].update(mem)
        try:
            cpu = dstats.get("CPUPerc", "").replace("%", "")
            if cpu:
                payload["infra"]["cpu_percent_total"] = float(cpu)
        except Exception:
            pass
        payload["filas"]["eventos_redis"] = rds.llen(EVENT_QUEUE_KEY)
        payload["eventos"] = event_counts()
        payload["worker_metrics_lines"] = tail_worker_metrics(WORKER_CONTAINER)[-20:]
        try:
            requests.post(f"{API_URL.rstrip('/')}/api/stress/metrics", json=payload, timeout=10)
        except Exception as exc:
            print(f"[collector] falha ingest: {exc}", flush=True)
        else:
            print(f"[collector] ok fila={payload['filas']['eventos_redis']}", flush=True)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()