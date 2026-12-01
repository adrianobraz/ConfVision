"""Armazenamento local do Stress Lab — volume /data/stress-lab (sem S3/MinIO)."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

_CATEGORIES = frozenset({"snapshots", "clips", "reports"})
_SAFE_PART = re.compile(r"^[a-zA-Z0-9_.\-]+$")


def _backend() -> str:
    return (os.getenv("STRESS_STORAGE_BACKEND") or "local").strip().lower()


def storage_root() -> Path:
    root = Path((os.getenv("STRESS_STORAGE_PATH") or "/data/stress-lab").strip())
    return root.resolve()


def public_base_url() -> str:
    base = (os.getenv("STRESS_STORAGE_PUBLIC_BASE_URL") or "http://stress-api:8080").strip()
    return base.rstrip("/")


def max_bytes() -> int:
    raw = (os.getenv("STRESS_STORAGE_MAX_BYTES") or "0").strip()
    try:
        return max(0, int(raw))
    except ValueError:
        return 0


def ensure_layout() -> None:
    root = storage_root()
    for name in _CATEGORIES:
        (root / name).mkdir(parents=True, exist_ok=True)


def _resolve_under_root(rel: str | Path) -> Path:
    root = storage_root()
    target = (root / rel).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise RuntimeError(f"caminho fora do storage do lab: {rel}") from exc
    return target


def _category_for(key: str, content_type: str) -> str:
    key_l = key.lower()
    ct = (content_type or "").lower()
    if "video" in ct or key_l.endswith(".mp4"):
        return "clips"
    if "image" in ct or key_l.endswith((".jpg", ".jpeg", ".png")):
        return "snapshots"
    return "reports"


def _relative_path_for_key(key: str, content_type: str) -> Path:
    """Mapeia chave S3 legada confvision/eventos/{franq}/{id}/file → {cat}/{franq}/{id}/file."""
    key = key.lstrip("/")
    prefix = "confvision/eventos/"
    if key.startswith(prefix):
        rest = key[len(prefix) :]
        parts = rest.split("/")
        if len(parts) >= 3:
            franq, evento_id, filename = parts[0], parts[1], "/".join(parts[2:])
            if _SAFE_PART.match(franq) and _SAFE_PART.match(evento_id):
                cat = _category_for(filename, content_type)
                return Path(cat) / franq / evento_id / filename
    cat = _category_for(key, content_type)
    safe_name = key.replace("/", "_").replace("..", "_")
    return Path(cat) / safe_name


def _public_url(relative: Path) -> str:
    rel = relative.as_posix().lstrip("/")
    return f"{public_base_url()}/storage/{rel}"


def _assert_quota(extra: int) -> None:
    limit = max_bytes()
    if limit <= 0:
        return
    root = storage_root()
    total = 0
    if root.is_dir():
        for p in root.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError:
                    continue
    if total + extra > limit:
        raise RuntimeError(
            f"STRESS_STORAGE_MAX_BYTES excedido ({total + extra} > {limit})"
        )


def evento_prefix(id_franqueado, vis_evento_id: int) -> str:
    franq = str(id_franqueado or "sem-franqueado").strip()
    return f"confvision/eventos/{franq}/{vis_evento_id}"


def evento_snapshot_key(id_franqueado, vis_evento_id: int) -> str:
    return f"{evento_prefix(id_franqueado, vis_evento_id)}/snapshot.jpg"


def evento_clip_key(id_franqueado, vis_evento_id: int, seq: int) -> str:
    return f"{evento_prefix(id_franqueado, vis_evento_id)}/clip_{seq:03d}.mp4"


def upload_bytes(key: str, data: bytes, content_type: str) -> str:
    if _backend() != "local":
        raise RuntimeError(
            "stress lab: STRESS_STORAGE_BACKEND deve ser 'local' (sem S3)"
        )
    if not data:
        raise RuntimeError("upload_bytes: payload vazio")
    rel = _relative_path_for_key(key, content_type)
    dest = _resolve_under_root(rel)
    _assert_quota(len(data))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return _public_url(rel)


def upload_file(file_path, key: str, content_type: str) -> str:
    if _backend() != "local":
        raise RuntimeError(
            "stress lab: STRESS_STORAGE_BACKEND deve ser 'local' (sem S3)"
        )
    path = Path(file_path) if not isinstance(file_path, Path) else file_path
    if not path.exists() or path.stat().st_size == 0:
        raise RuntimeError(f"arquivo vazio ou inexistente: {path}")
    rel = _relative_path_for_key(key, content_type)
    dest = _resolve_under_root(rel)
    size = path.stat().st_size
    _assert_quota(size)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)
    return _public_url(rel)


def resolve_serve_path(category: str, subpath: str) -> Path:
    if category not in _CATEGORIES:
        raise ValueError("categoria invalida")
    clean = subpath.replace("\\", "/").lstrip("/")
    if ".." in clean.split("/"):
        raise ValueError("path invalido")
    rel = Path(category) / clean
    target = _resolve_under_root(rel)
    if not target.is_file():
        raise FileNotFoundError(rel.as_posix())
    return target