#!/usr/bin/env python3
"""Cria schema cv_stress e aplica DDL idempotente (somente nesse schema)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg
from psycopg import sql

import lab_config  # noqa: E402

SCHEMA_DIR = ROOT / "schema"
CONTROL_TABLE = "stress_lab_control"


def _run_sql_file(conn, path: Path) -> None:
    ddl = path.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(ddl)
    conn.commit()


def main() -> int:
    schema = lab_config.db_schema()
    url = lab_config.database_url()
    if not url:
        print("STRESS_DATABASE_URL ausente", file=sys.stderr)
        return 1
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
        conn.commit()
    with lab_config.connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = %s AND table_name = %s",
            (schema, CONTROL_TABLE),
        )
        if cur.fetchone():
            print(f"[schema-init] {schema}.{CONTROL_TABLE} ja existe — nada a fazer")
            return 0

    print(f"[schema-init] aplicando DDL em schema {schema}...")
    with lab_config.connect() as conn:
        for name in ("001_stress_lab.sql", "002_stress_runs.sql"):
            path = SCHEMA_DIR / name
            if not path.is_file():
                print(f"Arquivo ausente: {path}", file=sys.stderr)
                return 1
            _run_sql_file(conn, path)
    print("[schema-init] concluido")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())