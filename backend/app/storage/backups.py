"""Project backups: a ZIP of the project folder with consistent SQLite snapshots.

A live SQLite database in WAL mode cannot be safely copied file-by-file, since
committed pages may still sit in ``-wal``. Each ``*.sqlite`` file is therefore
snapshotted with the sqlite3 online backup API, switched to a self-contained
rollback journal, and stored in the ZIP under its original name. ``-wal``,
``-shm`` and ``-journal`` sidecars are skipped.

Every archive ``<backup_id>.zip`` has a sidecar manifest ``<backup_id>.json``
holding its :class:`BackupInfo`. Backups therefore stay self-describing even
after the project's catalog row is gone.

Restore never overwrites anything. If the backed-up project still exists, the backup becomes a new project
(new id, name marked as restored). If it no longer exists, it is restored under its original id, so ids
stored inside the project (review packages, records) stay valid. The archive's SHA-256 must match its
manifest; every member is checked (no absolute paths, no "..", no links, size and ratio limits); the
project database must pass ``PRAGMA integrity_check`` and must not be newer than this WorkForge version.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from pydantic import ValidationError

from app.core.errors import NotFoundError, ValidationFailed
from app.models.core import BackupInfo, Project
from app.storage.audit import AuditService
from app.storage.db import connect, user_version
from app.storage.ids import is_project_id, new_project_id
from app.storage.layout import PROJECT_SUBDIRS, DataLayout
from app.storage.migrations import PROJECT_MIGRATIONS
from app.storage.projects import ProjectService
from app.storage.timeutil import file_stamp, utcnow

log = logging.getLogger("workforge.backups")

MANIFEST_NAME = "workforge-backup.json"
BACKUP_FORMAT_VERSION = 1
BACKUP_ID_RE = re.compile(r"prj_[0-9a-f]{16}-[0-9A-Za-z]{6,24}(-[0-9]{1,4})?")
MAX_RESTORE_MEMBERS = 200_000
MAX_RESTORE_BYTES = 20 * 1024 ** 3   # uncompressed total
MAX_COMPRESSION_RATIO = 1000          # guards against zip bombs
_SKIP_SUFFIXES = ("-wal", "-shm", "-journal")
# Pre-upgrade snapshots (app.storage.db.snapshot_before_migration) stay next to the database, outside backups.
_PRE_MIGRATION = re.compile(r"\.pre-migration-v\d+\.bak(\.[\w-]+\.tmp)?$")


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
                if src.is_symlink() or name.endswith(_SKIP_SUFFIXES) or _PRE_MIGRATION.search(name):
                    continue
                arcname = (rel_dir / name).as_posix()
                if name.endswith(".sqlite"):
                    snap = tmp / f"snap-{len(zf.namelist())}.sqlite"
                    _snapshot_sqlite(src, snap)
                    zf.write(snap, arcname)
                else:
                    zf.write(src, arcname)

    # ------------------------------------------------------------- restore
    def list_all(self) -> list[BackupInfo]:
        """Every backup with a readable manifest, including backups of projects that no longer exist."""
        result: list[BackupInfo] = []
        for sidecar in self._layout.backups_dir.glob("prj_*.json"):
            try:
                info = BackupInfo.model_validate_json(sidecar.read_text(encoding="utf-8"))
            except (OSError, ValidationError):
                log.warning("Ignoring unreadable backup manifest %s", sidecar.name)
                continue
            if sidecar.stem == info.backup_id and sidecar.with_suffix(".zip").is_file():
                result.append(info)
        result.sort(key=lambda b: (b.created_at, b.backup_id), reverse=True)
        return result

    def restore(self, backup_id: str, name: str | None = None) -> Project:
        if not BACKUP_ID_RE.fullmatch(backup_id):
            raise NotFoundError("Backup not found", code="backup_not_found")
        archive = self._layout.backups_dir / f"{backup_id}.zip"
        sidecar = self._layout.backups_dir / f"{backup_id}.json"
        if not archive.is_file() or not sidecar.is_file():
            raise NotFoundError("Backup not found", code="backup_not_found")
        try:
            info = BackupInfo.model_validate_json(sidecar.read_text(encoding="utf-8"))
        except (OSError, ValidationError) as exc:
            raise ValidationFailed("The backup manifest is unreadable", code="backup_corrupt") from exc
        if info.backup_id != backup_id or sha256_file(archive) != info.sha256:
            raise ValidationFailed("The backup archive does not match its recorded SHA-256. It was changed or "
                                   "damaged, so it is not restored", code="backup_corrupt")
        with zipfile.ZipFile(archive) as zf:
            manifest = self._check_archive(zf)
            source: dict[str, Any] = manifest.get("project") or {}
            source_id = source.get("id")
            if source_id != info.project_id or not is_project_id(source_id):
                raise ValidationFailed("The backup manifest does not match its project", code="backup_corrupt")
            as_copy = self._project_exists(source_id)
            project_id = new_project_id() if as_copy else source_id
            stamp = info.created_at.strftime("%Y-%m-%d %H:%M")
            default_name = str(source.get("name") or "Restored project")
            new_name = name or (f"{default_name} (restored {stamp})" if as_copy else default_name)

            def populate(folder: Path) -> None:
                tmp = Path(tempfile.mkdtemp(dir=self._layout.projects_root, prefix=".restore-"))
                try:
                    self._extract(zf, tmp)
                    self._check_database(tmp / "project.sqlite")
                    os.replace(tmp, folder)
                except BaseException:
                    shutil.rmtree(tmp, ignore_errors=True)
                    raise

            project = self._projects.adopt(project_id, new_name, str(source.get("description") or ""), populate)
        self._audit.record_audit(project.id, "user", "project.restored", target=project.id,
                                 details={"backup_id": backup_id, "source_project_id": source_id,
                                          "as_copy": as_copy, "sha256": info.sha256})
        if as_copy:
            self._audit.record_audit(source_id, "user", "backup.restored_as_copy", target=backup_id,
                                     details={"new_project_id": project.id})
        log.info("Backup %s restored as project %s", backup_id, project.id)
        return project

    def _project_exists(self, project_id: str) -> bool:
        try:
            self._projects.get(project_id)
            return True
        except NotFoundError:
            return self._layout.project_dir(project_id).exists()

    @staticmethod
    def _check_archive(zf: zipfile.ZipFile) -> dict[str, Any]:
        members = zf.infolist()
        if len(members) > MAX_RESTORE_MEMBERS:
            raise ValidationFailed("The backup has too many files", code="backup_unsafe")
        total = 0
        for m in members:
            name = m.filename
            parts = PurePosixPath(name).parts
            if (name.startswith("/") or "\\" in name or ":" in name or ".." in parts
                    or stat.S_ISLNK(m.external_attr >> 16)):
                raise ValidationFailed(f"Unsafe path in backup: {name!r}", code="backup_unsafe")
            total += m.file_size
            if m.compress_size and m.file_size / m.compress_size > MAX_COMPRESSION_RATIO:
                raise ValidationFailed("The backup has an implausible compression ratio", code="backup_unsafe")
        if total > MAX_RESTORE_BYTES:
            raise ValidationFailed("The backup is larger than 20 GB uncompressed", code="backup_unsafe")
        try:
            manifest = json.loads(zf.read(MANIFEST_NAME))
        except (KeyError, ValueError) as exc:
            raise ValidationFailed("The backup has no readable manifest", code="backup_corrupt") from exc
        if not isinstance(manifest, dict):
            raise ValidationFailed("The backup has no readable manifest", code="backup_corrupt")
        if int(manifest.get("format_version", 0)) > BACKUP_FORMAT_VERSION:
            raise ValidationFailed("The backup was made by a newer WorkForge version", code="backup_too_new")
        if "project.sqlite" not in zf.namelist():
            raise ValidationFailed("The backup has no project database", code="backup_corrupt")
        return manifest

    @staticmethod
    def _extract(zf: zipfile.ZipFile, dest: Path) -> None:
        root = dest.resolve()
        for m in zf.infolist():
            if m.filename == MANIFEST_NAME:
                continue
            target = (dest / m.filename).resolve()
            if not target.is_relative_to(root):
                raise ValidationFailed(f"Unsafe path in backup: {m.filename!r}", code="backup_unsafe")
            if m.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(m) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
        for sub in PROJECT_SUBDIRS:
            (dest / sub).mkdir(exist_ok=True)

    @staticmethod
    def _check_database(path: Path) -> None:
        with closing(sqlite3.connect(str(path))) as conn:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValidationFailed("The project database in the backup is damaged", code="backup_corrupt")
            version = user_version(conn)
        if version > len(PROJECT_MIGRATIONS):
            raise ValidationFailed(f"The backup was made by a newer WorkForge version (database schema {version}, "
                                   f"this version supports {len(PROJECT_MIGRATIONS)})", code="backup_too_new")
