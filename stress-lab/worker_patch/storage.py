"""Substituto de confvision/storage.py no worker Stress Lab (bind mount no compose).

Nao altera o codigo de producao — apenas este arquivo e montado em /app/storage.py.
"""

import os
import sys

_LAB_ROOT = (os.getenv("STRESS_LAB_ROOT") or "/stress-lab").strip()
if _LAB_ROOT not in sys.path:
    sys.path.insert(0, _LAB_ROOT)

from storage.local_backend import (  # noqa: E402
    evento_clip_key,
    evento_prefix,
    evento_snapshot_key,
    upload_bytes,
    upload_file,
)

__all__ = [
    "evento_clip_key",
    "evento_prefix",
    "evento_snapshot_key",
    "upload_bytes",
    "upload_file",
]