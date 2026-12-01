#!/usr/bin/env python3
"""CLI de emergência — usa apenas Postgres + Redis (não depende do worker)."""

from __future__ import annotations

import argparse
import json
import sys

from control.lab_control import clear_emergency, emergency_stop, stop_load


def main() -> int:
    parser = argparse.ArgumentParser(description="ConfVision Stress Lab — controle de emergência")
    parser.add_argument(
        "action",
        choices=("emergency", "stop", "clear-emergency"),
        help="emergency: parada total; stop: parar carga; clear-emergency: limpar flag",
    )
    parser.add_argument("--reason", default="emergency_cli", help="Motivo registrado no banco")
    args = parser.parse_args()
    if args.action == "emergency":
        out = emergency_stop(reason=args.reason)
    elif args.action == "stop":
        out = stop_load(reason=args.reason)
    else:
        out = clear_emergency()
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())