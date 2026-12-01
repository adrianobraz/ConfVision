#!/usr/bin/env python3
"""Monitor de produção somente leitura (HTTP GET). Não toca no Postgres/Redis de produção."""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

INTERVAL = float(os.getenv("STRESS_PROD_WATCH_INTERVAL_SEC", "60"))
TIMEOUT = float(os.getenv("STRESS_PROD_WATCH_TIMEOUT_SEC", "15"))
URLS = [u.strip() for u in os.getenv("STRESS_PROD_WATCH_URLS", "").split(",") if u.strip()]
LOG_PATH = os.getenv("STRESS_PROD_WATCH_LOG", "").strip()


def probe(url: str) -> dict:
    t0 = time.monotonic()
    try:
        req = Request(url, headers={"User-Agent": "ConfVision-StressLab-ProdWatch/1.0"})
        with urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read(2048)
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            return {
                "url": url,
                "ok": 200 <= resp.status < 300,
                "status": resp.status,
                "elapsed_ms": elapsed_ms,
                "snippet": body[:200].decode("utf-8", errors="replace"),
            }
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        return {
            "url": url,
            "ok": False,
            "status": None,
            "elapsed_ms": elapsed_ms,
            "error": type(exc).__name__,
            "detail": str(exc)[:300],
        }


def main() -> int:
    if not URLS:
        print(
            "[prod-watch] STRESS_PROD_WATCH_URLS vazio — configure healthchecks de produção (somente GET).",
            flush=True,
        )
        return 0
    log_fp = None
    if LOG_PATH:
        Path(LOG_PATH).parent.mkdir(parents=True, exist_ok=True)
        log_fp = open(LOG_PATH, "a", encoding="utf-8")
    print(f"[prod-watch] monitorando {len(URLS)} URL(s) a cada {INTERVAL}s", flush=True)
    while True:
        ts = datetime.now(timezone.utc).isoformat()
        for url in URLS:
            row = {"ts": ts, **probe(url)}
            line = json.dumps(row, ensure_ascii=False)
            print(line, flush=True)
            if log_fp:
                log_fp.write(line + "\n")
                log_fp.flush()
        time.sleep(INTERVAL)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)