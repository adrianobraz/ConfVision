#!/usr/bin/env python3
"""Limpeza opt-in de arquivos antigos em STRESS_STORAGE_PATH (somente stress-lab)."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

# Permite rodar a partir da raiz stress-lab/
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from storage.local_backend import storage_root  # noqa: E402


def _allowed_root() -> Path:
    root = storage_root()
    env_path = (os.getenv("STRESS_STORAGE_PATH") or "/data/stress-lab").strip()
    if root.as_posix() != Path(env_path).resolve().as_posix():
        raise RuntimeError("storage root inconsistente com STRESS_STORAGE_PATH")
    return root


def prune(max_age_days: int, dry_run: bool) -> dict:
    root = _allowed_root()
    if max_age_days < 1:
        raise ValueError("max_age_days deve ser >= 1")
    cutoff = time.time() - (max_age_days * 86400)
    removed = 0
    freed = 0
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime >= cutoff:
            continue
        size = path.stat().st_size
        if dry_run:
            removed += 1
            freed += size
            continue
        path.unlink(missing_ok=True)
        removed += 1
        freed += size
    return {"files": removed, "bytes_freed": freed, "root": root.as_posix()}


def main() -> int:
    parser = argparse.ArgumentParser(description="Prune storage Stress Lab")
    parser.add_argument(
        "--max-age-days",
        type=int,
        default=int(os.getenv("STRESS_STORAGE_PRUNE_MAX_AGE_DAYS", "30")),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="apenas listar o que seria removido",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="obrigatorio para executar remocao real",
    )
    args = parser.parse_args()

    if os.getenv("STRESS_STORAGE_PRUNE_ENABLED", "").strip().lower() not in (
        "1",
        "true",
        "yes",
    ):
        print(
            "ABORT: defina STRESS_STORAGE_PRUNE_ENABLED=1 para permitir prune",
            file=sys.stderr,
        )
        return 2

    if not args.dry_run and not args.confirm:
        print(
            "ABORT: use --dry-run ou --confirm (nunca prune automatico em teste)",
            file=sys.stderr,
        )
        return 2

    stats = prune(args.max_age_days, dry_run=args.dry_run or not args.confirm)
    mode = "dry-run" if args.dry_run or not args.confirm else "removed"
    print(f"[storage_prune] mode={mode} stats={stats}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())