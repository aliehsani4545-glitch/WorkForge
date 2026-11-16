"""Project backups: a ZIP of the project folder with consistent SQLite snapshots.

A live SQLite database in WAL mode cannot be safely copied file-by-file, since
committed pages may still sit in ``-wal``. Each ``*.sqlite`` file is therefore
snapshotted with the sqlite3 online backup API, switched to a self-contained
rollback journal, and stored in the ZIP under its original name. ``-wal``,
``-shm`` and ``-journal`` sidecars are skipped.

Every archive ``<backup_id>.zip`` has a sidecar manifest ``<backup_id>.json``
holding its :class:`BackupInfo`. Backups therefore stay self-describing even
after the project's catalog row is gone, which a future restore feature needs.
Restore itself is not implemented yet.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

from pydantic import ValidationError

from app.models.core import BackupInfo
from app.storage.audit import AuditService
from app.storage.db import connect
from app.storage.layout import DataLayout
from app.storage.projects import ProjectService
from app.storage.timeutil import file_stamp, utcnow

log = logging.getLogger("workforge.backups")

MANIFEST_NAME = "workforge-backup.json"
BACKUP_FORMAT_VERSION = 1
_SKIP_SUFFIXES = ("-wal", "-shm", "-journal")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _snapshot_sqlite(src_path: Path, dst_path: Path) -> None:
    with connect(src_path) as src, closing(sqlite3.connect(str(dst_path))) as dst:
        src.backup(dst)
        # A rollback-journal database needs no sidecar files once it is extracted.
        dst.execute("PRAGMA journal_mode = DELETE")


class BackupService:
    def __init__(self, layout: DataLayout, projects: ProjectService, audit: AuditService,
                 app_version: str) -> None:
        self._layout = layout
        self._projects = projects
        self._audit = audit
        self._app_version = app_version

    def create(self, project_id: str) -> BackupInfo:
        project = self._projects.get(project_id)
        folder = self._layout.project_dir(project_id)
        backups = self._layout.backups_dir
        backups.mkdir(parents=True, exist_ok=True)
        created_at = utcnow()
        backup_id = self._unique_id(project_id, created_at)
        final = backups / f"{backup_id}.zip"
        partial = backups / f"{backup_id}.zip.partial"

        manifest = {"format_version": BACKUP_FORMAT_VERSION, "app_version": self._app_version,
                    "backup_id": backup_id, "created_at": created_at.isoformat(),
                    "project": project.model_dump(mode="json")}
        with tempfile.TemporaryDirectory(dir=backups, prefix=".tmp-") as tmp:
            try:
                with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr(MANIFEST_NAME, json.dumps(manifest, indent=2))
                    self._add_folder(zf, folder, Path(tmp))
                os.replace(partial, final)
            except BaseException:
                partial.unlink(missing_ok=True)
                raise

        info = BackupInfo(backup_id=backup_id, project_id=project_id, created_at=created_at,
                          size_bytes=final.stat().st_size, sha256=sha256_file(final))
        (backups / f"{backup_id}.json").write_text(info.model_dump_json(indent=2), encoding="utf-8")
        # Recorded after the archive exists, so the archive does not contain its own event.
        self._audit.record_audit(project_id, "user", "backup.created", target=backup_id,
                                 details={"sha256": info.sha256, "size_bytes": info.size_bytes})
        log.info("Backup %s created (%d bytes)", backup_id, info.size_bytes)
        return info

    def list(self, project_id: str) -> list[BackupInfo]:
        self._projects.get(project_id)  # 404 for unknown/invalid IDs before touching the filesystem
        result: list[BackupInfo] = []
        for sidecar in self._layout.backups_dir.glob(f"{project_id}-*.json"):
            try:
                info = BackupInfo.model_validate_json(sidecar.read_text(encoding="utf-8"))
            except (OSError, ValidationError):
                log.warning("Ignoring unreadable backup manifest %s", sidecar.name)
                continue
            if info.project_id == project_id and (sidecar.with_suffix(".zip")).is_file():
                result.append(info)
        result.sort(key=lambda b: (b.created_at, b.backup_id), reverse=True)
        return result

    def _unique_id(self, project_id: str, ts: datetime) -> str:
        base = f"{project_id}-{file_stamp(ts)}"
        candidate, n = base, 1
        while (self._layout.backups_dir / f"{candidate}.zip").exists():
            candidate = f"{base}-{n}"
            n += 1
        return candidate

    @staticmethod
    def _add_folder(zf: zipfile.ZipFile, folder: Path, tmp: Path) -> None:
        """Add the folder's contents. Symlinks are skipped, so nothing outside
        the project folder can be pulled into the archive."""
        for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
            current = Path(dirpath)
            dirnames[:] = sorted(d for d in dirnames if not (current / d).is_symlink())
            rel_dir = current.relative_to(folder)
            if rel_dir != Path("."):
                zf.write(current, rel_dir.as_posix() + "/")
            for name in sorted(filenames):
                src = current / name
                if src.is_symlink() or name.endswith(_SKIP_SUFFIXES):
                    continue
                arcname = (rel_dir / name).as_posix()
                if name.endswith(".sqlite"):
                    snap = tmp / f"snap-{len(zf.namelist())}.sqlite"
                    _snapshot_sqlite(src, snap)
                    zf.write(snap, arcname)
                else:
                    zf.write(src, arcname)
