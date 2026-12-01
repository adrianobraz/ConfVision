#!/usr/bin/env python3
"""Aplica schema/003_stress_dashboard.sql se stress_metric_sample ainda nao existir."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import lab_config  # noqa: E402

MIGRATION = ROOT / "schema" / "003_stress_dashboard.sql"
TABLE = "stress_metric_sample"


def main() -> int:
    if not MIGRATION.is_file():
        print(f"Arquivo ausente: {MIGRATION}", file=sys.stderr)
        return 1
    schema = lab_config.db_schema()
    ddl = MIGRATION.read_text(encoding="utf-8")
    with lab_config.connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
SELECT 1 FROM information_schema.tables
WHERE table_schema = %s AND table_name = %s
""",
            (schema, TABLE),
        )
        if cur.fetchone():
            print(f"[migration-003] {schema}.{TABLE} ja existe — nada a fazer")
            return 0
        print(f"[migration-003] aplicando {MIGRATION.name} em {schema}...")
        cur.execute(ddl)
        conn.commit()
    print("[migration-003] concluido")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())