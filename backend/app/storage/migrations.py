"""Schema migrations. Append new steps; never edit a released step."""

from __future__ import annotations

from app.storage.db import MigrationStep

CATALOG_MIGRATIONS: list[MigrationStep] = [
    # v1: projects index, file grants, settings key-value store.
    (
        """CREATE TABLE projects (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            name_key TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1)),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
        # name_key holds name.casefold(), because SQLite's NOCASE only folds ASCII.
        "CREATE UNIQUE INDEX ux_projects_active_name ON projects(name_key) WHERE archived = 0",
        "CREATE INDEX ix_projects_updated ON projects(updated_at)",
        """CREATE TABLE file_grants (
            id TEXT PRIMARY KEY,
            path TEXT NOT NULL,
            name TEXT NOT NULL,
            extension TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )""",
        """CREATE TABLE settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""",
    ),
]

PROJECT_MIGRATIONS: list[MigrationStep] = [
    # v1: audit trail.
    (
        """CREATE TABLE audit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            actor TEXT NOT NULL CHECK (actor IN ('user', 'system', 'external_reviewer')),
            action TEXT NOT NULL,
            target TEXT,
            details TEXT NOT NULL DEFAULT '{}'
        )""",
    ),
]
