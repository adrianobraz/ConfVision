#!/usr/bin/env python3
"""Controla perfil de carga e abortagem automatica (nao inicia publishers sozinho)."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

from pathlib import Path

import requests

_LAB_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_LAB_ROOT))
import lab_config  # noqa: E402

PROFILES = ("video", "motion_moderate", "worst_case", "event_storm", "stability")

STATUS_OK = ("NORMAL", "ALTA CARGA", "SATURANDO", "LIMITE ATINGIDO", "TESTE INTERROMPIDO")


def set_status(conn, status: str, profile: str, notes: str = "") -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
UPDATE stress_lab_control SET status=%s, profile=%s, notes=%s, updated_at=NOW() WHERE id=1
""",
            (status, profile, notes),
        )
    conn.commit()


def enable_cameras(conn, total: int, active: int) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
UPDATE vis_camera SET ativo = (id - 900000) <= %s
WHERE id >= 900001 AND id < 900001 + %s
""",
            (active, total),
        )
        cur.execute(
            "UPDATE stress_lab_control SET cameras_enabled=%s, updated_at=NOW() WHERE id=1",
            (active,),
        )
    conn.commit()


def fetch_metrics(api_url: str) -> dict:
    r = requests.get(f"{api_url.rstrip('/')}/api/stress/status", timeout=10)
    r.raise_for_status()
    return r.json()


def abort_check(payload: dict, thresholds: dict) -> str | None:
    m = payload.get("ultima_metrica") or {}
    infra = m.get("infra") or {}
    cpu = infra.get("cpu_percent_total")
    if cpu is not None and cpu > thresholds["cpu_max"]:
        return f"CPU {cpu}% > {thresholds['cpu_max']}%"
    ram = infra.get("ram_percent_used")
    if ram is not None and ram > thresholds["ram_max"]:
        return f"RAM {ram}% > {thresholds['ram_max']}%"
    fila = (payload.get("filas") or {}).get("eventos_redis", 0)
    if fila > thresholds["queue_max"]:
        return f"Fila eventos {fila} > {thresholds['queue_max']}"
    swap = infra.get("swap_used_mb", 0)
    if swap and swap > thresholds.get("swap_max_mb", 256):
        return f"Swap {swap}MB"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Controlador de carga Stress Lab")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_apply = sub.add_parser("apply", help="Define N câmeras ativas e perfil")
    p_apply.add_argument("--total", type=int, required=True)
    p_apply.add_argument("--active", type=int, required=True)
    p_apply.add_argument("--profile", choices=PROFILES, default="video")

    p_watch = sub.add_parser("watch", help="Monitora e aborta se limites ultrapassados")
    p_watch.add_argument("--interval", type=float, default=5.0)
    p_watch.add_argument("--duration-min", type=float, default=0, help="0 = ate abortar manualmente")
    p_watch.add_argument("--cpu-max", type=float, default=90.0)
    p_watch.add_argument("--ram-max", type=float, default=90.0)
    p_watch.add_argument("--queue-max", type=int, default=4000)

    p_step = sub.add_parser("progressive", help="Plano 25/50/75/100 (nao executa sozinho publishers)")
    p_step.add_argument("--total", type=int, required=True)
    p_step.add_argument("--dry-run", action="store_true")

    parser.add_argument(
        "--database-url",
        default=os.getenv("STRESS_DATABASE_URL", "postgresql://stress:stress@localhost:55432/stresslab"),
    )
    parser.add_argument("--api-url", default=os.getenv("STRESS_API_URL", "http://localhost:58080"))
    args = parser.parse_args()

    if args.cmd == "progressive":
        steps = []
        for pct in (25, 50, 75, 100):
            n = max(1, round(args.total * pct / 100))
            steps.append((pct, n))
        if args.total >= 150:
            for extra in (150, 200, 300):
                if extra <= args.total:
                    steps.append((int(100 * extra / args.total), extra))
        print("Etapas sugeridas (active cameras):")
        for pct, n in steps:
            print(f"  {pct}% -> {n} ativas (de {args.total} cadastradas)")
        if args.dry_run:
            return 0
        print("Execute cada etapa manualmente: generate_cameras + publish_streams + apply")
        return 0

    with lab_config.connect(args.database_url or None) as conn:
        if args.cmd == "apply":
            enable_cameras(conn, args.total, args.active)
            set_status(conn, "ALTA CARGA", args.profile, f"active={args.active}/{args.total}")
            print(f"Perfil={args.profile} active={args.active}/{args.total}")
            return 0

        if args.cmd == "watch":
            thresholds = {
                "cpu_max": args.cpu_max,
                "ram_max": args.ram_max,
                "queue_max": args.queue_max,
            }
            end = time.time() + args.duration_min * 60 if args.duration_min > 0 else None
            while True:
                if end and time.time() > end:
                    set_status(conn, "NORMAL", "idle", "watch duration encerrado")
                    break
                try:
                    payload = fetch_metrics(args.api_url)
                except Exception as exc:
                    print(f"[watch] api erro: {exc}", file=sys.stderr)
                    time.sleep(args.interval)
                    continue
                reason = abort_check(payload, thresholds)
                if reason:
                    set_status(conn, "TESTE INTERROMPIDO", "aborted", reason)
                    print(f"ABORT: {reason}", file=sys.stderr)
                    return 3
                st = payload.get("control", {}).get("status", "NORMAL")
                print(datetime.now(timezone.utc).isoformat(), st, json.dumps(payload.get("filas")))
                time.sleep(args.interval)
            return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())