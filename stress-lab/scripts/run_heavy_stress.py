#!/usr/bin/env python3
"""
Orquestra carga progressiva do Stress Lab (12..600+).
Requer: Docker, stack stress-lab up, vídeo MP4, yolov8n.pt na raiz do repo.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import lab_config  # noqa: E402
REPO_ROOT = ROOT.parent
LEVELS = [12, 25, 50, 100, 150, 200, 300, 400, 500, 600]

API_URL = os.getenv("STRESS_API_URL", "http://localhost:58080")
WORKER_CONTAINER = os.getenv("WORKER_CONTAINER", "confvision-worker-stress")
METRICS_RE = re.compile(
    r"\[METRICS\]\s+camera=(?P<cid>\d+)\s+(?P<body>.+)$"
)


@dataclass
class LevelResult:
    level: int
    started_at: str
    duration_sec: float
    stable: bool
    abort_reason: str | None = None
    samples: list[dict] = field(default_factory=list)
    sync_cameras: int | None = None


def require_bin(name: str) -> bool:
    return shutil.which(name) is not None


def preflight() -> list[str]:
    errors: list[str] = []
    if not require_bin("docker"):
        errors.append("Docker CLI ausente — instale Docker ou execute na VPS com EasyPanel/Docker.")
    try:
        requests.get(f"{API_URL}/health", timeout=5)
    except Exception:
        errors.append(f"stress-api indisponível em {API_URL} — rode scripts/start_lab.ps1")
    video = ROOT / "videos" / os.getenv("STRESS_VIDEO", "pedestrians_720p.mp4")
    if not video.is_file():
        errors.append(f"Vídeo não encontrado: {video}")
    model = REPO_ROOT / "yolov8n.pt"
    if not model.is_file():
        errors.append(f"Modelo YOLO ausente: {model}")
    return errors


def run(cmd: list[str], cwd: Path | None = None, timeout: int | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd or ROOT, check=True, timeout=timeout)


def docker_worker_running() -> bool:
    if not require_bin("docker"):
        return False
    out = subprocess.check_output(
        ["docker", "ps", "--filter", f"name={WORKER_CONTAINER}", "--format", "{{.Names}}"],
        text=True,
    ).strip()
    return WORKER_CONTAINER in out


def ensure_stack() -> None:
    run(["docker", "compose", "up", "-d", "stress-postgres", "stress-redis", "stress-minio", "stress-mediamtx", "stress-api"], cwd=ROOT)
    time.sleep(8)
    run(["docker", "compose", "--profile", "metrics", "up", "-d", "stress-collector"], cwd=ROOT)
    if not docker_worker_running():
        run(["docker", "compose", "--profile", "worker", "up", "-d", WORKER_CONTAINER], cwd=ROOT)


def kill_publishers():
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/IM", "ffmpeg.exe"], capture_output=True)
    else:
        subprocess.run(["pkill", "-f", "stress/cam"], capture_output=True)


def start_publishers(count: int, video: Path) -> None:
    kill_publishers()
    env = os.environ.copy()
    env["STRESS_DATABASE_URL"] = lab_config.database_url() or os.environ.get("STRESS_DATABASE_URL", "")
    run(
        [
            sys.executable,
            str(ROOT / "scripts" / "publish_streams.py"),
            "--video",
            str(video),
            "--count",
            str(count),
        ],
        timeout=None,
    )


def publishers_background(count: int, video: Path) -> subprocess.Popen:
    kill_publishers()
    env = os.environ.copy()
    env["STRESS_DATABASE_URL"] = lab_config.database_url() or os.environ.get("STRESS_DATABASE_URL", "")
    return subprocess.Popen(
        [
            sys.executable,
            str(ROOT / "scripts" / "publish_streams.py"),
            "--video",
            str(video),
            "--count",
            str(count),
        ],
        cwd=ROOT,
        env=env,
    )


def apply_level(total: int, active: int, profile: str) -> None:
    run(
        [
            sys.executable,
            str(ROOT / "scripts" / "generate_cameras.py"),
            "--count",
            str(total),
            "--enable",
            str(active),
        ],
    )
    run(
        [
            sys.executable,
            str(ROOT / "scripts" / "load_controller.py"),
            "apply",
            "--total",
            str(total),
            "--active",
            str(active),
            "--profile",
            profile,
        ],
    )


def parse_sync_line(line: str) -> int | None:
    m = re.search(r"\[SYNC\]\s+(\d+)\s+camera", line)
    return int(m.group(1)) if m else None


def worker_sync_count() -> int | None:
    if not require_bin("docker"):
        return None
    try:
        out = subprocess.check_output(
            ["docker", "logs", WORKER_CONTAINER, "--tail", "200"],
            text=True,
            stderr=subprocess.STDOUT,
            timeout=30,
        )
    except Exception:
        return None
    last = None
    for line in out.splitlines():
        n = parse_sync_line(line)
        if n is not None:
            last = n
    return last


def parse_metrics_lines(lines: list[str]) -> dict[str, Any]:
    agg: dict[str, Any] = {
        "inferencias_sample": [],
        "yolo_ms_sample": [],
        "inferencias_aguardando": [],
        "cameras_abertas": [],
    }
    for line in lines:
        if "[METRICS]" not in line:
            continue
        m = re.search(r"inferencias=(?P<i>\d+)", line)
        if m:
            agg["inferencias_sample"].append(int(m.group("i")))
        m2 = re.search(r"inferencias_aguardando=(?P<a>\d+)", line)
        if m2:
            agg["inferencias_aguardando"].append(int(m2.group("a")))
        m3 = re.search(r"yolo_inference_ms_medio=(?P<y>[\d.]+)", line)
        if m3:
            agg["yolo_ms_sample"].append(float(m3.group("y")))
        m4 = re.search(r"cameras_abertas=(?P<c>\d+)", line)
        if m4:
            agg["cameras_abertas"].append(int(m4.group("c")))
    return agg


def tail_worker_metrics(n: int = 150) -> list[str]:
    if not require_bin("docker"):
        return []
    try:
        out = subprocess.check_output(
            ["docker", "logs", WORKER_CONTAINER, "--tail", str(n)],
            text=True,
            stderr=subprocess.STDOUT,
            timeout=30,
        )
        return [ln for ln in out.splitlines() if "[METRICS]" in ln]
    except Exception:
        return []


def fetch_api_status() -> dict:
    r = requests.get(f"{API_URL}/api/stress/status", timeout=15)
    r.raise_for_status()
    return r.json()


def fetch_latest_metric_payload() -> dict | None:
    try:
        with lab_config.connect() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT payload FROM stress_metrics ORDER BY collected_at DESC LIMIT 1"
            )
            row = cur.fetchone()
            return row[0] if row else None
    except Exception:
        return None


def sample_once(configured: int) -> dict:
    status = fetch_api_status()
    payload = fetch_latest_metric_payload() or {}
    sync_n = worker_sync_count()
    metrics_lines = tail_worker_metrics(80)
    parsed = parse_metrics_lines(metrics_lines)
    infra = payload.get("infra") or {}
    if isinstance(infra, str):
        try:
            infra = json.loads(infra)
        except Exception:
            infra = {}
    fila = (status.get("filas") or {}).get("eventos_redis")
    ev = status.get("eventos") or {}
    return {
        "ts": datetime.now(timezone.utc).isoformat(),
        "cameras_configuradas": configured,
        "cameras_sync_worker": sync_n,
        "cameras_rtsp_connected_db": None,
        "fila_eventos_redis": fila,
        "eventos_total": ev.get("total_teste"),
        "eventos_prontos": ev.get("prontos"),
        "eventos_pendentes": ev.get("pendentes_captura"),
        "cpu_percent": infra.get("cpu_percent_total"),
        "ram_percent": infra.get("ram_percent_used"),
        "rss_worker_docker": (infra.get("worker_docker") or {}).get("MemUsage"),
        "inferencias_aguardando_last": (parsed["inferencias_aguardando"] or [None])[-1],
        "metrics_parsed": parsed,
        "raw_infra": infra,
    }


def queue_trend(samples: list[dict]) -> float:
    qs = [s.get("fila_eventos_redis") or 0 for s in samples[-12:]]
    if len(qs) < 6:
        return 0.0
    return qs[-1] - qs[0]


def stability_ok(samples: list[dict], thresholds: dict) -> tuple[bool, str | None]:
    if len(samples) < 12:
        return False, "amostras insuficientes"
    recent = samples[-12:]
    cpus = [s["cpu_percent"] for s in recent if s.get("cpu_percent") is not None]
    rams = [s["ram_percent"] for s in recent if s.get("ram_percent") is not None]
    if cpus and mean(cpus) > thresholds["cpu_max"]:
        return False, f"CPU média {mean(cpus):.1f}%"
    if rams and mean(rams) > thresholds["ram_max"]:
        return False, f"RAM média {mean(rams):.1f}%"
    trend = queue_trend(samples)
    if trend > thresholds["queue_growth_max"]:
        return False, f"fila eventos cresceu {trend}"
    syncs = [s.get("cameras_sync_worker") for s in recent if s.get("cameras_sync_worker") is not None]
    if syncs and mean(syncs) < recent[0].get("cameras_configuradas", 0) * thresholds["sync_min_ratio"]:
        return False, "worker processa menos câmeras que configurado"
    return True, None


def run_level(
    level: int,
    total_registered: int,
    duration_stable_sec: int,
    duration_near_limit_sec: int,
    interval_sec: float,
    thresholds: dict,
    publisher: subprocess.Popen | None,
) -> LevelResult:
    profile = "worst_case" if level >= 100 else "motion_moderate"
    apply_level(total_registered, level, profile)
    time.sleep(30)
    dur_target = duration_near_limit_sec if level >= 200 else duration_stable_sec
    started = datetime.now(timezone.utc).isoformat()
    t0 = time.time()
    samples: list[dict] = []
    abort = None
    stable = False
    sync0 = worker_sync_count()

    while time.time() - t0 < dur_target:
        try:
            samples.append(sample_once(level))
        except Exception as exc:
            abort = f"amostragem falhou: {exc}"
            break
        ok, reason = stability_ok(samples, thresholds)
        if not ok and len(samples) >= 12:
            abort = reason
            break
        if ok and (time.time() - t0) >= min(duration_stable_sec, dur_target):
            stable = True
        time.sleep(interval_sec)

    if publisher and publisher.poll() is not None:
        abort = abort or "publisher ffmpeg encerrou"

    return LevelResult(
        level=level,
        started_at=started,
        duration_sec=time.time() - t0,
        stable=stable and not abort,
        abort_reason=abort,
        samples=samples,
        sync_cameras=sync0,
    )


def export_results(out_dir: Path, levels: list[LevelResult]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "levels.json").write_text(
        json.dumps([lr.__dict__ for lr in levels], indent=2, default=str),
        encoding="utf-8",
    )
    flat: list[dict] = []
    for lr in levels:
        for s in lr.samples:
            flat.append({**s, "level": lr.level})
    with (out_dir / "samples.csv").open("w", newline="", encoding="utf-8") as f:
        if flat:
            w = csv.DictWriter(f, fieldnames=sorted({k for row in flat for k in row.keys()}))
            w.writeheader()
            for row in flat:
                w.writerow({k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in row.items()})


def write_report(out_dir: Path, levels: list[LevelResult], aborted: bool) -> None:
    if not levels:
        (out_dir / "REPORT.md").write_text("# Sem dados coletados\n", encoding="utf-8")
        return
    max_cfg = max(lr.level for lr in levels)
    stable_levels = [lr for lr in levels if lr.stable]
    max_sust = max((lr.level for lr in stable_levels), default=0)
    syncs = [lr.sync_cameras for lr in levels if lr.sync_cameras is not None]
    max_proc = max(syncs) if syncs else None
    sat = next((lr for lr in levels if lr.abort_reason), None)
    lines = [
        "# Relatório Stress Lab — execução",
        f"Gerado: {datetime.now(timezone.utc).isoformat()}",
        "",
        "## Resumo",
        f"1. Maior câmeras configuradas (nível tentado): **{max_cfg}**",
        f"2. Maior câmeras processadas ([SYNC] worker): **{max_proc if max_proc is not None else 'N/D'}**",
        f"3. Maior sustentável (nível estável): **{max_sust or 'N/D'}**",
        f"4. Primeira saturação: **{sat.level if sat else 'N/D'}** — {sat.abort_reason if sat else ''}",
        f"5. Teste abortado: **{aborted}**",
        "",
        "## Níveis",
    ]
    for lr in levels:
        cpus = [s.get("cpu_percent") for s in lr.samples if s.get("cpu_percent") is not None]
        rams = [s.get("ram_percent") for s in lr.samples if s.get("ram_percent") is not None]
        lines.append(
            f"- Nível **{lr.level}**: dur={lr.duration_sec:.0f}s estável={lr.stable} "
            f"CPU_avg={mean(cpus) if cpus else 'N/D'} RAM_avg={mean(rams) if rams else 'N/D'} "
            f"abort={lr.abort_reason or '-'}"
        )
    lines.append("")
    lines.append("Dados brutos: `samples.csv`, `levels.json`")
    (out_dir / "REPORT.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-minutes", type=float, default=10)
    parser.add_argument("--near-limit-minutes", type=float, default=20)
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--max-level", type=int, default=600)
    parser.add_argument("--continue-after", type=int, default=600, help="Increment after max-level if stable")
    parser.add_argument("--skip-stack", action="store_true")
    args = parser.parse_args()

    errs = preflight()
    if errs and not args.skip_stack:
        print("BLOQUEIO PREFLIGHT:", file=sys.stderr)
        for e in errs:
            print(f"  - {e}", file=sys.stderr)
        return 2

    video = ROOT / "videos" / os.getenv("STRESS_VIDEO", "pedestrians_720p.mp4")
    out_dir = ROOT / "results" / datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    thresholds = {"cpu_max": 90.0, "ram_max": 90.0, "queue_growth_max": 200, "sync_min_ratio": 0.85}

    if not args.skip_stack:
        ensure_stack()

    levels_plan = [n for n in LEVELS if n <= args.max_level]
    extra = args.max_level
    while extra < args.continue_after:
        extra += 50
    if args.continue_after > args.max_level:
        levels_plan.extend(range(args.max_level + 50, args.continue_after + 1, 50))

    publisher: subprocess.Popen | None = None
    results: list[LevelResult] = []
    aborted_global = False

    try:
        total_reg = max(levels_plan)
        publisher = None

        for level in levels_plan:
            if publisher:
                publisher.terminate()
                publisher.wait(timeout=10)
            publisher = publishers_background(level, video)
            lr = run_level(
                level,
                total_reg,
                int(args.min_minutes * 60),
                int(args.near_limit_minutes * 60),
                args.interval,
                thresholds,
                publisher,
            )
            results.append(lr)
            export_results(out_dir, results)
            write_report(out_dir, results, aborted_global)
            if lr.abort_reason:
                aborted_global = True
                print(f"SATURAÇÃO no nível {level}: {lr.abort_reason}", file=sys.stderr)
                break
    finally:
        kill_publishers()
        export_results(out_dir, results)
        write_report(out_dir, results, aborted_global)
        print(f"Resultados em {out_dir}")

    return 0 if results and not aborted_global else 3


if __name__ == "__main__":
    raise SystemExit(main())