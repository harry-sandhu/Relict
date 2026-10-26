from __future__ import annotations

import hashlib
from pathlib import Path

from . import config


def record_id_for_path(path: str) -> str:
    """Stable record id derived from the absolute path (not the content)."""
    return hashlib.sha1(path.encode("utf-8", "surrogateescape")).hexdigest()


def content_hash(path: Path, size: int) -> str | None:
    """sha256 of file bytes, or None if too large / unreadable. Never used on media files."""
    if size > config.MAX_HASH_BYTES:
        return None
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None
