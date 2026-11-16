"""Streaming SHA-256 of a file (opened read-only, never modified)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path

CHUNK_SIZE = 1024 * 1024


def sha256_file(path: Path, cancel_check: Callable[[], None] | None = None) -> str:
    """Return the hex SHA-256 digest of ``path``, reading 1 MiB chunks.

    ``cancel_check`` (if given) is called before every chunk; if it raises,
    the exception propagates.
    """
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            if cancel_check is not None:
                cancel_check()
            chunk = fh.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()
