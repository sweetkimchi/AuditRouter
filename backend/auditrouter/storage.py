"""Per-matter byte storage. Local filesystem by default, per-tenant prefixed.

Production path: swap LocalStorage for an S3-backed implementation with
per-tenant prefixes + SSE encryption + signed expiring URLs; the interface is
deliberately tiny so nothing else changes.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from .config import settings


class LocalStorage:
    def __init__(self, root: Path | None = None):
        self.root = root or settings.data_dir / "blobs"

    def _path(self, matter_id: str, key: str) -> Path:
        p = (self.root / matter_id / key).resolve()
        base = (self.root / matter_id).resolve()
        if not str(p).startswith(str(base)):
            raise ValueError(f"unsafe storage key: {key}")
        return p

    def put(self, matter_id: str, key: str, data: bytes) -> str:
        p = self._path(matter_id, key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return key

    def get(self, matter_id: str, key: str) -> bytes:
        return self._path(matter_id, key).read_bytes()

    def exists(self, matter_id: str, key: str) -> bool:
        return self._path(matter_id, key).exists()

    def open_path(self, matter_id: str, key: str) -> Path:
        """Local-only escape hatch for libraries that need a real file path."""
        return self._path(matter_id, key)

    def purge_matter(self, matter_id: str) -> None:
        d = self.root / matter_id
        if d.exists():
            shutil.rmtree(d)


storage = LocalStorage()
