"""Parser de linhas [METRICS] e [YOLO-METRICS] do log do worker (somente leitura)."""

from __future__ import annotations

import re
from typing import Any

_RE_PROCESSO = re.compile(r"^\[METRICS\]\s+processo\s+(.*)$")
_RE_CAMERA = re.compile(r"^\[METRICS\]\s+camera=(\d+)\s+(.*)$")
_RE_YOLO = re.compile(r"^\[YOLO-METRICS\]\s+(.*)$")
_KV = re.compile(r"(\w+)=(-|\S.*?)(?=\s+\w+=|$)")


def _parse_kv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in _KV.finditer(text.strip()):
        key, val = m.group(1), m.group(2).strip()
        if val == "-":
            continue
        out[key] = val
    return out


def _coerce_numbers(data: dict[str, str]) -> dict[str, Any]:
    parsed: dict[str, Any] = {}
    for key, val in data.items():
        try:
            if "." in val:
                parsed[key] = float(val)
            else:
                parsed[key] = int(val)
        except ValueError:
            parsed[key] = val
    return parsed


def parse_metrics_lines(lines: list[str]) -> dict[str, Any]:
    """Extrai processo, cameras e yolo somente do que estiver nas linhas."""
    proceso: dict[str, Any] | None = None
    cameras: list[dict[str, Any]] = []
    yolo_lines: list[dict[str, Any]] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        m_cam = _RE_CAMERA.match(line)
        if m_cam:
            cid = int(m_cam.group(1))
            fields = _coerce_numbers(_parse_kv(m_cam.group(2)))
            cameras.append({"camera_id": cid, **fields})
            continue
        m_proc = _RE_PROCESSO.match(line)
        if m_proc:
            proceso = _coerce_numbers(_parse_kv(m_proc.group(1)))
            continue
        m_yolo = _RE_YOLO.match(line)
        if m_yolo:
            yolo_lines.append(_coerce_numbers(_parse_kv(m_yolo.group(1))))
    return {
        "processo": proceso,
        "cameras": cameras,
        "yolo_metrics_lines": yolo_lines,
        "lines_parsed": len(lines),
    }