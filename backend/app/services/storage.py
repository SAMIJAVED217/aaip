"""Object-storage abstraction.

``LocalStorage`` is implemented and used in development/demo. ``S3Storage`` is
the documented extension point for S3-compatible storage; it is intentionally
not implemented in the MVP (see docs/FEATURE_STATUS.md) and raises a clear
error rather than silently pretending to work.
"""

from __future__ import annotations

import hashlib
import secrets
from pathlib import Path
from typing import Protocol

from app.config import get_settings


class Storage(Protocol):
    def put(self, key: str, data: bytes) -> None: ...
    def get(self, key: str) -> bytes: ...
    def path(self, key: str) -> Path: ...
    def exists(self, key: str) -> bool: ...


class LocalStorage:
    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not str(p).startswith(str(self.root)):
            raise ValueError("Invalid storage key")
        return p

    def put(self, key: str, data: bytes) -> None:
        p = self._safe(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        # write then rename, so a reader never sees a half-written file
        tmp = p.with_name(f"{p.name}.{secrets.token_hex(4)}.tmp")
        tmp.write_bytes(data)
        tmp.replace(p)

    def get(self, key: str) -> bytes:
        return self._safe(key).read_bytes()

    def path(self, key: str) -> Path:
        return self._safe(key)

    def exists(self, key: str) -> bool:
        return self._safe(key).exists()


class S3Storage:  # pragma: no cover - extension point
    def __init__(self, *_, **__):
        raise NotImplementedError(
            "S3-compatible storage is not implemented in this MVP. Set AAIP_STORAGE_BACKEND=local, "
            "or implement S3Storage with boto3 (put_object/get_object) — see docs/DEPLOYMENT.md."
        )


_storage: Storage | None = None


def get_storage() -> Storage:
    global _storage
    if _storage is None:
        s = get_settings()
        _storage = LocalStorage(s.storage_dir) if s.storage_backend == "local" else S3Storage()
    return _storage


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
