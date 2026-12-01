"""Project lifecycle: create, read, update, archive and move-to-trash deletion."""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.models.core import Project, ProjectCreate, ProjectUpdate
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.catalog import Catalog
from app.storage.db import transaction
from app.storage.ids import is_project_id, new_project_id
from app.storage.layout import PROJECT_SUBDIRS
from app.storage.timeutil import file_stamp, from_db, to_db, utcnow

log = logging.getLogger("workforge.projects")

_COLUMNS = "id, name, description, archived, created_at, updated_at"


@dataclass(frozen=True)
class TrashResult:
    folder_moved: bool
    trash_path_name: str | None


def _normalize_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned:
        raise ValidationFailed("Project name must not be blank", code="invalid_name")
    return cleaned


def _row_to_project(row: sqlite3.Row, file_count: int = 0) -> Project:
    return Project(id=row["id"], name=row["name"], description=row["description"],
                   archived=bool(row["archived"]), created_at=from_db(row["created_at"]),
                   updated_at=from_db(row["updated_at"]), file_count=file_count)


def _duplicate_name(name: str) -> ConflictError:
    return ConflictError(f"An active project named {name!r} already exists",
                         details={"reason": "duplicate_project_name", "name": name})


def _next_timestamp(conn: sqlite3.Connection) -> str:
    """Return a write timestamp strictly later than every existing ``updated_at``.

    The Windows system clock can repeat a value for several milliseconds. This
    must be called inside the write transaction, so that "most recently
    updated first" ordering stays exact.
    """
    now = utcnow()
    row = conn.execute("SELECT MAX(updated_at) FROM projects").fetchone()
    if row[0] is not None:
        latest = from_db(row[0])
        if now <= latest:
            now = latest + timedelta(microseconds=1)
    return to_db(now)


def _diff(current: Project, new_name: str | None, patch: ProjectUpdate) -> dict[str, object]:
    changes: dict[str, object] = {}
    if new_name is not None and new_name != current.name:
        changes["name"] = new_name
    if patch.description is not None and patch.description != current.description:
        changes["description"] = patch.description
    if patch.archived is not None and patch.archived != current.archived:
        changes["archived"] = patch.archived
    return changes


class ProjectService:
    def __init__(self, catalog: Catalog, databases: ProjectDatabases, audit: AuditService) -> None:
        self._catalog = catalog
        self._dbs = databases
        self._audit = audit
        self._layout = catalog.layout

    # ------------------------------------------------------------- queries
    def _file_count(self, project_id: str) -> int:
        """Attached files, counted in the project database (the source of truth).

        Returns 0 when the project database is missing (e.g. its folder vanished),
        so reads and the folder-missing delete path keep working.
        """
        try:
            with self._dbs.connect(project_id) as conn:
                return int(conn.execute("SELECT COUNT(*) FROM project_files").fetchone()[0])
        except NotFoundError:
            return 0

    def _with_count(self, row: sqlite3.Row) -> Project:
        return _row_to_project(row, self._file_count(row["id"]))

    def get(self, project_id: str) -> Project:
        if not is_project_id(project_id):
            raise NotFoundError("Project not found")
        with self._catalog.connect() as conn:
            row = conn.execute(f"SELECT {_COLUMNS} FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            raise NotFoundError("Project not found")
        return self._with_count(row)

    def list(self, include_archived: bool = False) -> list[Project]:
        # rowid breaks ties, because consecutive updates can share a timestamp on Windows.
        sql = f"SELECT {_COLUMNS} FROM projects"
        if not include_archived:
            sql += " WHERE archived = 0"
        sql += " ORDER BY updated_at DESC, rowid DESC"
        with self._catalog.connect() as conn:
            rows = conn.execute(sql).fetchall()
        return [self._with_count(r) for r in rows]

    # ------------------------------------------------------------- commands
    def create(self, data: ProjectCreate) -> Project:
        name = _normalize_name(data.name)
        project_id = new_project_id()
        folder = self._layout.project_dir(project_id)
        with self._catalog.connect() as conn:
            try:
                # The folder and database are created inside the catalog
                # transaction. If either step fails, the catalog row is rolled back.
                with transaction(conn):
                    now = _next_timestamp(conn)
                    conn.execute(
                        "INSERT INTO projects (id, name, name_key, description, archived, created_at,"
                        " updated_at) VALUES (?, ?, ?, ?, 0, ?, ?)",
                        (project_id, name, name.casefold(), data.description, now, now))
                    folder.mkdir(parents=False, exist_ok=False)
                    for sub in PROJECT_SUBDIRS:
                        (folder / sub).mkdir()
                    self._dbs.initialize(project_id)
            except sqlite3.IntegrityError as exc:
                raise _duplicate_name(name) from exc
        self._audit.record_audit(project_id, "user", "project.created", target=project_id,
                                 details={"name": name})
        return self.get(project_id)

    def adopt(self, project_id: str, name: str, description: str, populate: Callable[[Path], None]) -> Project:
        """Register a project whose folder is produced by ``populate(folder)`` (used by backup restore).

        The catalog row and the folder are created in one catalog transaction: if ``populate`` fails, the row
        is rolled back and the partial folder removed. ``name`` gets a numbered suffix when it is taken.
        """
        if not is_project_id(project_id):
            raise ValidationFailed("Invalid project id", code="invalid_project_id")
        folder = self._layout.project_dir(project_id)
        if folder.exists():
            raise ConflictError("A project folder with this id already exists",
                                details={"reason": "project_folder_exists"})
        base = _normalize_name(name)
        with self._catalog.connect() as conn:
            for n in range(1, 1000):
                candidate = base if n == 1 else f"{base} ({n})"
                try:
                    with transaction(conn):
                        now = _next_timestamp(conn)
                        conn.execute(
                            "INSERT INTO projects (id, name, name_key, description, archived, created_at,"
                            " updated_at) VALUES (?, ?, ?, ?, 0, ?, ?)",
                            (project_id, candidate, candidate.casefold(), description, now, now))
                        try:
                            populate(folder)
                        except BaseException:
                            shutil.rmtree(folder, ignore_errors=True)
                            raise
                    break
                except sqlite3.IntegrityError as exc:
                    if "name_key" in str(exc):
                        continue  # name taken by an active project: try the next suffix
                    raise ConflictError("A project with this id already exists",
                                        details={"reason": "project_exists"}) from exc
            else:
                raise _duplicate_name(base)
        return self.get(project_id)

    def update(self, project_id: str, patch: ProjectUpdate) -> Project:
        if not is_project_id(project_id):
            raise NotFoundError("Project not found")
        new_name = _normalize_name(patch.name) if patch.name is not None else None
        with self._catalog.connect() as conn:
            try:
                # Read and write in one transaction, so concurrent PATCHes cannot
                # lose each other's changes or record a wrong audit diff.
                with transaction(conn):
                    row = conn.execute(f"SELECT {_COLUMNS} FROM projects WHERE id = ?",
                                       (project_id,)).fetchone()
                    if row is None:
                        raise NotFoundError("Project not found")
                    current = _row_to_project(row)
                    changes = _diff(current, new_name, patch)
                    if not changes:
                        return self._with_count(row)
                    name = str(changes.get("name", current.name))
                    description = str(changes.get("description", current.description))
                    archived = bool(changes.get("archived", current.archived))
                    conn.execute(
                        "UPDATE projects SET name = ?, name_key = ?, description = ?, archived = ?,"
                        " updated_at = ? WHERE id = ?",
                        (name, name.casefold(), description, int(archived), _next_timestamp(conn),
                         project_id))
            except sqlite3.IntegrityError as exc:
                # Renaming or unarchiving onto the name of another active project.
                raise _duplicate_name(name) from exc

        field_changes = {k: v for k, v in changes.items() if k != "archived"}
        if field_changes:
            self._audit.record_audit(project_id, "user", "project.updated", target=project_id,
                                     details={"changed": sorted(field_changes),
                                              **({"previous_name": current.name}
                                                 if "name" in field_changes else {})})
        if "archived" in changes:
            action = "project.archived" if archived else "project.unarchived"
            self._audit.record_audit(project_id, "user", action, target=project_id)
        return self.get(project_id)

    def move_to_trash(self, project_id: str, confirm: str | None) -> TrashResult:
        """Delete a project by moving its folder into ``trash/`` and removing
        its catalog row. Nothing is ever recursively deleted.

        ``confirm`` must equal the project's name exactly (case-sensitive).
        """
        project = self.get(project_id)
        if confirm is None or confirm != project.name:
            raise ValidationFailed("Type the exact project name to confirm deletion",
                                   code="confirmation_required")
        folder = self._layout.project_dir(project_id)
        moved_to: Path | None = None
        with self._catalog.connect() as conn:
            try:
                # The write lock is held while the folder moves, so no concurrent
                # request can modify the row in between.
                with transaction(conn):
                    if folder.exists():
                        target = self._unique_trash_path(project_id)
                        # Same volume as the source: an atomic rename, never copy-and-delete.
                        os.replace(folder, target)
                        moved_to = target
                    else:
                        log.warning("Project %s folder missing; removing catalog row only", project_id)
                    conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            except BaseException:
                if moved_to is not None:  # catalog unchanged: put the folder back
                    os.replace(moved_to, folder)
                raise
        log.info("Project %s moved to trash (%s)", project_id, moved_to.name if moved_to else "-")
        return TrashResult(folder_moved=moved_to is not None,
                           trash_path_name=moved_to.name if moved_to else None)

    def _unique_trash_path(self, project_id: str) -> Path:
        self._layout.trash_dir.mkdir(parents=True, exist_ok=True)
        base = f"{project_id}-{file_stamp(utcnow())}"
        candidate = self._layout.trash_dir / base
        n = 1
        while candidate.exists():
            candidate = self._layout.trash_dir / f"{base}-{n}"
            n += 1
        return candidate
