"""File grants: opaque handles to files the user picked in a native dialog.

The Electron main process registers a path after a native file dialog. The IPC
allowlist stops the renderer from calling ``POST /files/grants``. The resolved
path stays inside the backend; API responses and the renderer only ever see
the ``grant_id``.
"""

from __future__ import annotations

import os
import sqlite3
import stat
from pathlib import Path

from app.core.errors import NotFoundError, ValidationFailed
from app.models.core import FileGrant, FileGrantCreate
from app.storage.catalog import Catalog
from app.storage.db import transaction
from app.storage.ids import is_grant_id, new_grant_id
from app.storage.settings_store import SettingsService
from app.storage.timeutil import from_db, to_db, utcnow

ALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {"xlsx", "xlsm", "csv", "tsv", "json", "parquet", "zip", "md", "txt", "xml", "docx", "pdf"})


def _reject(code: str, message: str) -> ValidationFailed:
    # Deliberately no path in the error details: error bodies can reach the renderer.
    return ValidationFailed(message, code=code)


def _resolve_regular_file(raw: str) -> tuple[Path, os.stat_result]:
    """Validate a raw path and return its resolved target and stat result.

    Absoluteness is checked on the raw input before resolving, because
    ``resolve()`` would quietly anchor a relative path to the backend's cwd.
    Symlinks are followed with ``strict=True``. All later checks (type,
    extension, size) apply to the final target, not to the link.
    """
    if "\x00" in raw:
        raise _reject("invalid_path", "Path contains a NUL character")
    candidate = Path(raw)
    if not candidate.is_absolute():
        raise _reject("path_not_absolute", "Path must be absolute")
    try:
        resolved = candidate.resolve(strict=True)
        st = os.stat(resolved)
    except (FileNotFoundError, NotADirectoryError):
        raise _reject("file_not_found", "File does not exist") from None
    except (OSError, RuntimeError, ValueError):
        raise _reject("file_not_accessible", "File cannot be accessed") from None
    if not stat.S_ISREG(st.st_mode):
        raise _reject("not_a_regular_file", "Path is not a regular file")
    return resolved, st


class GrantService:
    def __init__(self, catalog: Catalog, settings: SettingsService) -> None:
        self._catalog = catalog
        self._settings = settings

    def create(self, data: FileGrantCreate) -> FileGrant:
        resolved, st = _resolve_regular_file(data.path)
        extension = resolved.suffix.lower().lstrip(".")
        if extension not in ALLOWED_EXTENSIONS:
            raise ValidationFailed("File type is not allowed", code="extension_not_allowed",
                                   details={"extension": extension,
                                            "allowed": sorted(ALLOWED_EXTENSIONS)})
        max_mb = self._settings.get().max_import_mb
        if st.st_size > max_mb * 1024 * 1024:
            raise ValidationFailed("File exceeds the maximum import size", code="file_too_large",
                                   details={"size_bytes": st.st_size, "max_import_mb": max_mb})
        grant = FileGrant(grant_id=new_grant_id(), name=resolved.name, extension=extension,
                          size_bytes=st.st_size, created_at=utcnow())
        with self._catalog.connect() as conn:
            with transaction(conn):
                conn.execute(
                    "INSERT INTO file_grants (id, path, name, extension, size_bytes, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (grant.grant_id, str(resolved), grant.name, grant.extension, grant.size_bytes,
                     to_db(grant.created_at)))
        return grant

    def get(self, grant_id: str) -> FileGrant:
        row = self._row(grant_id)
        return FileGrant(grant_id=row["id"], name=row["name"], extension=row["extension"],
                         size_bytes=row["size_bytes"], created_at=from_db(row["created_at"]))

    def resolve_grant(self, grant_id: str) -> Path:
        """Internal: return the granted file's path for engines to read.

        Re-checks that the file still exists and is a regular file. It may have
        been moved or replaced since the grant was issued.
        """
        row = self._row(grant_id)
        path = Path(row["path"])
        try:
            st = os.stat(path)
        except OSError:
            raise NotFoundError("Granted file no longer exists", code="grant_file_missing") from None
        if not stat.S_ISREG(st.st_mode):
            raise NotFoundError("Granted file is no longer a regular file", code="grant_file_missing")
        return path

    def _row(self, grant_id: str) -> sqlite3.Row:
        if not is_grant_id(grant_id):
            raise NotFoundError("File grant not found")
        with self._catalog.connect() as conn:
            row = conn.execute("SELECT id, path, name, extension, size_bytes, created_at"
                               " FROM file_grants WHERE id = ?", (grant_id,)).fetchone()
        if row is None:
            raise NotFoundError("File grant not found")
        return row
