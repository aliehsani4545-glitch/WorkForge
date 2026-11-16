"""Per-project database (``project.sqlite``) and the audit trail stored in it."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal, get_args

from app.core.errors import NotFoundError, ValidationFailed
from app.models.core import AuditEvent
from app.storage.db import connect, migrate
from app.storage.layout import DataLayout
from app.storage.migrations import PROJECT_MIGRATIONS
from app.storage.timeutil import from_db, to_db, utcnow

Actor = Literal["user", "system", "external_reviewer"]
_ACTORS: frozenset[str] = frozenset(get_args(Actor))
MAX_AUDIT_LIMIT = 1000


class ProjectDatabases:
    """Opens per-project databases, applying migrations on every open.

    Running the migrator on each open is cheap: when the schema is current it is
    a single ``PRAGMA`` read and takes no write lock. It also means that projects
    created by an older version, or restored from an old backup in future, are
    upgraded transparently.
    """

    def __init__(self, layout: DataLayout) -> None:
        self.layout = layout

    def initialize(self, project_id: str) -> None:
        """Create a new project's database. The folder must already exist."""
        with connect(self.layout.project_db(project_id)) as conn:
            migrate(conn, PROJECT_MIGRATIONS)

    @contextmanager
    def connect(self, project_id: str) -> Iterator[sqlite3.Connection]:
        path = self.layout.project_db(project_id)
        if not path.is_file():
            # Never let sqlite3 silently create a database in a missing folder.
            raise NotFoundError("Project not found")
        with connect(path) as conn:
            migrate(conn, PROJECT_MIGRATIONS)
            yield conn


class AuditService:
    """Append-only audit trail. Engines record events through :meth:`record_audit`."""

    def __init__(self, databases: ProjectDatabases) -> None:
        self._dbs = databases

    def record_audit(self, project_id: str, actor: Actor, action: str, target: str | None = None,
                     details: dict[str, Any] | None = None) -> AuditEvent:
        if actor not in _ACTORS:
            raise ValidationFailed(f"Unknown audit actor {actor!r}", code="invalid_actor")
        if not action:
            raise ValidationFailed("Audit action must not be empty", code="invalid_action")
        payload = dict(details or {})
        details_json = json.dumps(payload, sort_keys=True, default=str)
        ts = utcnow()
        with self._dbs.connect(project_id) as conn:
            cur = conn.execute(
                "INSERT INTO audit_events (project_id, timestamp, actor, action, target, details)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (project_id, to_db(ts), actor, action, target, details_json))
            event_id = int(cur.lastrowid or 0)
        return AuditEvent(id=event_id, project_id=project_id, timestamp=ts, actor=actor,
                          action=action, target=target, details=json.loads(details_json))

    def list_events(self, project_id: str, limit: int = 100) -> list[AuditEvent]:
        """Newest first. Ordered by the autoincrement ID, which is strictly
        monotonic, whereas the Windows clock can repeat timestamps."""
        limit = max(1, min(int(limit), MAX_AUDIT_LIMIT))
        with self._dbs.connect(project_id) as conn:
            rows = conn.execute(
                "SELECT id, project_id, timestamp, actor, action, target, details"
                " FROM audit_events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [AuditEvent(id=r["id"], project_id=r["project_id"], timestamp=from_db(r["timestamp"]),
                           actor=r["actor"], action=r["action"], target=r["target"],
                           details=json.loads(r["details"])) for r in rows]
