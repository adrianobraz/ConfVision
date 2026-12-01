"""Conexão Postgres (schema cv_stress) e Redis (prefixo cv_stress:) — Stress Lab."""

from __future__ import annotations

import os
import re

import psycopg
import redis
from psycopg import sql

_SCHEMA_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def db_schema() -> str:
    schema = os.getenv("STRESS_DB_SCHEMA", "cv_stress").strip()
    if not _SCHEMA_RE.match(schema):
        raise ValueError("STRESS_DB_SCHEMA invalido")
    return schema


def database_url() -> str:
    return os.getenv("STRESS_DATABASE_URL", "").strip()


def redis_url() -> str:
    return os.getenv("STRESS_REDIS_URL", "").strip()


def redis_prefix() -> str:
    prefix = os.getenv("STRESS_REDIS_PREFIX", "cv_stress:").strip()
    if prefix and not prefix.endswith(":"):
        prefix += ":"
    return prefix


def redis_key(name: str) -> str:
    if not name or ":" in name:
        raise ValueError("nome de chave Redis invalido")
    return f"{redis_prefix()}{name}"


def event_queue_key() -> str:
    explicit = os.getenv("EVENT_QUEUE_KEY", "").strip()
    if explicit:
        return explicit
    return redis_key("eventos")


def connect(url: str | None = None):
    """Conexão psycopg com search_path exclusivo do lab."""
    u = (url or database_url()).strip()
    if not u:
        raise RuntimeError("STRESS_DATABASE_URL nao configurado")
    schema = db_schema()
    conn = psycopg.connect(u)
    with conn.cursor() as cur:
        cur.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
    conn.commit()
    return conn


def redis_client() -> redis.Redis:
    url = redis_url()
    if not url:
        raise RuntimeError("STRESS_REDIS_URL nao configurado")
    return redis.from_url(url, decode_responses=True)


def storage_backend() -> str:
    return os.getenv("STRESS_STORAGE_BACKEND", "local").strip().lower()


def storage_path() -> str:
    return os.getenv("STRESS_STORAGE_PATH", "/data/stress-lab").strip()