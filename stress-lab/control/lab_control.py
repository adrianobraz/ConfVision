"""Controle do laboratório — independente do worker de estresse."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

import psycopg
import redis

DATABASE_URL = os.getenv(
    "STRESS_DATABASE_URL",
    "postgresql://stress:stress@stress-postgres:5432/stresslab",
)
REDIS_URL = os.getenv("STRESS_REDIS_URL", "redis://stress-redis:6379/0")
EMERGENCY_KEY = "stress:emergency"
LOAD_ARMED_KEY = "stress:load_armed"


def _redis() -> redis.Redis:
    return redis.from_url(REDIS_URL, decode_responses=True)


def emergency_stop(reason: str = "emergency_panel") -> dict:
    """Para carga: desativa câmeras, flags Redis, estado painel."""
    r = _redis()
    r.set(EMERGENCY_KEY, "1")
    r.delete(LOAD_ARMED_KEY)
    with psycopg.connect(DATABASE_URL) as conn, conn.cursor() as cur:
        cur.execute(
            """
UPDATE vis_camera SET ativo = FALSE, analitico_pausado = TRUE
WHERE id >= 900001"""
        )
        cur.execute(
            """
UPDATE stress_lab_control SET
  status = 'TESTE INTERROMPIDO',
  emergency = TRUE,
  load_armed = FALSE,
  cameras_enabled = 0,
  notes = %s,
  updated_at = NOW()
WHERE id = 1
""",
            (reason,),
        )
        cur.execute(
            """
INSERT INTO stress_test_run (profile, cameras_target, status, ended_at, abort_reason)
VALUES ('emergency', 0, 'interrompido', NOW(), %s)
""",
            (reason,),
        )
        conn.commit()
    return {"ok": True, "action": "emergency_stop", "reason": reason}


def stop_load(reason: str = "stop_load_panel") -> dict:
    r = _redis()
    r.delete(LOAD_ARMED_KEY)
    with psycopg.connect(DATABASE_URL) as conn, conn.cursor() as cur:
        cur.execute(
            """
UPDATE vis_camera SET ativo = FALSE
WHERE id >= 900001"""
        )
        cur.execute(
            """
UPDATE stress_lab_control SET
  load_armed = FALSE,
  cameras_enabled = 0,
  status = 'NORMAL',
  notes = %s,
  updated_at = NOW()
WHERE id = 1
""",
            (reason,),
        )
        conn.commit()
    return {"ok": True, "action": "stop_load"}


def arm_test(profile: str = "video", note: str = "") -> dict:
    """Prepara teste sem aumentar câmeras — operador executa publishers/runner depois."""
    r = _redis()
    if r.get(EMERGENCY_KEY) == "1":
        return {"ok": False, "error": "emergency_ativo"}
    r.set(LOAD_ARMED_KEY, profile)
    with psycopg.connect(DATABASE_URL) as conn, conn.cursor() as cur:
        cur.execute(
            """
UPDATE stress_lab_control SET
  load_armed = TRUE,
  profile = %s,
  status = 'ALTA CARGA',
  emergency = FALSE,
  notes = %s,
  updated_at = NOW()
WHERE id = 1
""",
            (profile, note),
        )
        cur.execute(
            """
INSERT INTO stress_test_run (profile, cameras_target, status, meta)
VALUES (%s, 0, 'preparado', %s::jsonb)
RETURNING id
""",
            (profile, json.dumps({"note": note})),
        )
        run_id = cur.fetchone()[0]
        conn.commit()
    return {"ok": True, "action": "arm_test", "run_id": run_id, "profile": profile}


def clear_emergency() -> dict:
    r = _redis()
    r.delete(EMERGENCY_KEY)
    with psycopg.connect(DATABASE_URL) as conn, conn.cursor() as cur:
        cur.execute(
            """
UPDATE stress_lab_control SET emergency = FALSE, status = 'NORMAL', updated_at = NOW()
WHERE id = 1"""
        )
        conn.commit()
    return {"ok": True, "action": "clear_emergency"}