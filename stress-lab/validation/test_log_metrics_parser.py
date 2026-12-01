#!/usr/bin/env python3
"""Teste offline do parser de [METRICS]."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "collector"))

from log_metrics_parser import parse_metrics_lines  # noqa: E402

SAMPLE = [
    "[METRICS] processo worker=stress-worker-lab pid=1 cpu_pct=12.5 rss_mb=800.0 cameras_ativas=2 fila_eventos=0",
    "[METRICS] camera=900001 resolucao=640x480 fps_recebido=5.00 inferencias=3 yolo_inference_ms_medio=45.2 yolo_inference_ms_p95=60.1 gate=aberto",
]


def main() -> int:
    parsed = parse_metrics_lines(SAMPLE)
    assert parsed["processo"]["worker"] == "stress-worker-lab"
    assert parsed["cameras"][0]["camera_id"] == 900001
    assert parsed["cameras"][0]["fps_recebido"] == 5.0
    print("test_log_metrics_parser: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())