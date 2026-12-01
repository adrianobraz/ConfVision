#!/usr/bin/env python3
"""Publica vídeos em loop no MediaMTX (uma path por câmera sintética)."""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import lab_config  # noqa: E402
PIDS: list[subprocess.Popen] = []


def _scale_filter(resolution: str, fps: int) -> list[str]:
    w, h = resolution.lower().split("x", 1)
    return [
        "-vf",
        f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps={fps}",
    ]


def stop_publishers():
    for proc in PIDS:
        try:
            proc.terminate()
        except Exception:
            pass
    deadline = time.time() + 10
    for proc in PIDS:
        if proc.poll() is None and time.time() < deadline:
            try:
                proc.wait(timeout=max(0, deadline - time.time()))
            except Exception:
                proc.kill()
    PIDS.clear()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", required=True, help="MP4 com pessoas (licenciado)")
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--mediamtx-rtsp", default=os.getenv("STRESS_MTX_RTSP", "rtsp://localhost:58554"))
    parser.add_argument(
        "--database-url",
        default=os.getenv("STRESS_DATABASE_URL", "postgresql://stress:stress@localhost:55432/stresslab"),
    )
    parser.add_argument("--fps", type=int, default=15)
    parser.add_argument("--resolution", default="1280x720")
    args = parser.parse_args()

    video = Path(args.video)
    if not video.is_file():
        print(f"Video nao encontrado: {video}", file=sys.stderr)
        return 1

    signal.signal(signal.SIGINT, lambda *_: (stop_publishers(), sys.exit(0)))
    signal.signal(signal.SIGTERM, lambda *_: (stop_publishers(), sys.exit(0)))

    with lab_config.connect(args.database_url or None) as conn, conn.cursor() as cur:
        for seq in range(1, args.count + 1):
            path = f"stress/cam{seq:04d}"
            url = f"{args.mediamtx_rtsp.rstrip('/')}/{path}"
            cmd = [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-re",
                "-stream_loop",
                "-1",
                "-i",
                str(video),
                *_scale_filter(args.resolution, args.fps),
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-tune",
                "zerolatency",
                "-g",
                str(args.fps * 2),
                "-an",
                "-f",
                "rtsp",
                "-rtsp_transport",
                "tcp",
                url,
            ]
            proc = subprocess.Popen(cmd)
            PIDS.append(proc)
            cur.execute(
                "UPDATE stress_camera_state SET publisher_pid=%s, connected=TRUE WHERE camera_id=%s",
                (proc.pid, 900_000 + seq),
            )
        conn.commit()

    print(f"Publishers ativos: {len(PIDS)} → {args.mediamtx_rtsp}/stress/camXXXX")
    print("Ctrl+C para encerrar.")
    while True:
        time.sleep(5)
        dead = [p for p in PIDS if p.poll() is not None]
        if dead:
            print(f"AVISO: {len(dead)} publisher(s) morreu(am)", file=sys.stderr)
            break
    stop_publishers()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())