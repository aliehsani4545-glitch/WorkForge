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
    # v2: project files (attached grants) and their File Intelligence inspection records.
    # 'missing' is never stored: it is computed live from the grant on every read.
    (
        """CREATE TABLE project_files (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            grant_id TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            extension TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            sha256 TEXT,
            status TEXT NOT NULL CHECK (status IN ('attached', 'inspected', 'failed')),
            attached_at TEXT NOT NULL,
            last_inspected_at TEXT,
            latest_inspection_id TEXT
        )""",
        """CREATE TABLE file_inspections (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            file_id TEXT NOT NULL REFERENCES project_files(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
        "CREATE INDEX ix_file_inspections_file ON file_inspections(file_id, seq)",
    ),
    # v3: Workbook X-Ray records (Phase 3). Rows are removed with their project file
    # through ON DELETE CASCADE (connections always run with PRAGMA foreign_keys = ON).
    (
        """CREATE TABLE workbook_xrays (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            file_id TEXT NOT NULL REFERENCES project_files(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
        "CREATE INDEX ix_workbook_xrays_file ON workbook_xrays(file_id, seq)",
    ),
]
