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


def _append_only(table: str) -> list[str]:
    """Triggers that make ``table`` permanent: rows can be inserted, never changed or removed."""
    return [f"""CREATE TRIGGER trg_{table}_no_{op.lower()} BEFORE {op} ON {table}
            BEGIN SELECT RAISE(ABORT, 'append-only'); END""" for op in ("UPDATE", "DELETE")]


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
    # v4: Data Intelligence quality records (Phase 4) - cascade with their project file -
    # and Rule Engine rules and runs (Phase 5). Rules and runs deliberately have no FK to
    # project_files: a rule bound to a detached file is kept (it errors at run time) and
    # past runs keep their results after rules are edited or deleted.
    (
        """CREATE TABLE data_quality_records (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            file_id TEXT NOT NULL REFERENCES project_files(id) ON DELETE CASCADE,
            table_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
        "CREATE INDEX ix_data_quality_records_table ON data_quality_records(file_id, table_id, seq)",
        """CREATE TABLE rules (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            priority INTEGER NOT NULL,
            version INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
        "CREATE INDEX ix_rules_order ON rules(priority, name, id)",
        """CREATE TABLE rule_runs (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            hard_violations INTEGER NOT NULL,
            soft_penalty REAL NOT NULL,
            rules_passed INTEGER NOT NULL,
            rules_violated INTEGER NOT NULL,
            rules_errored INTEGER NOT NULL,
            record TEXT NOT NULL
        )""",
    ),
    # v5: WorkForge Review Protocol (Phase 6). Exported packages, imported reviews, their
    # findings, verification records and user decisions. None of these tables references
    # project_files (no cascade path): detaching a file never touches review history; the
    # files used are recorded by id and sha256 in JSON columns instead.
    # Imports, findings, verification records and decisions are permanent: SQLite triggers
    # abort every UPDATE and DELETE, so rows must be inserted with their final values. A
    # finding's current status is derived from its latest verification record / decision
    # (no mutable status column anywhere).
    (
        """CREATE TABLE review_exports (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            document_type TEXT NOT NULL CHECK (document_type IN ('review_package', 'verification_response')),
            round INTEGER NOT NULL,
            related_import_id TEXT,
            created_at TEXT NOT NULL,
            mode TEXT NOT NULL,
            format TEXT NOT NULL CHECK (format IN ('json', 'markdown', 'zip')),
            file_name TEXT NOT NULL UNIQUE,
            sha256 TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            source_file_ids TEXT NOT NULL DEFAULT '[]',
            source_hashes TEXT NOT NULL DEFAULT '{}',
            included TEXT NOT NULL DEFAULT '[]',
            excluded TEXT NOT NULL DEFAULT '[]'
        )""",
        "CREATE INDEX ix_review_exports_type ON review_exports(document_type, seq)",
        """CREATE TABLE review_imports (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            review_id TEXT NOT NULL,
            linked_export_id TEXT,
            round INTEGER NOT NULL,
            reviewer_provider TEXT NOT NULL,
            reviewer TEXT NOT NULL DEFAULT '{}',
            protocol_version TEXT NOT NULL,
            imported_at TEXT NOT NULL,
            raw_sha256 TEXT NOT NULL UNIQUE,
            raw_file_name TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('structured', 'markdown_only')),
            finding_count INTEGER NOT NULL DEFAULT 0,
            rejected TEXT NOT NULL DEFAULT '[]',
            warnings TEXT NOT NULL DEFAULT '[]',
            ignored_members TEXT NOT NULL DEFAULT '[]',
            project_mismatch_accepted INTEGER NOT NULL DEFAULT 0 CHECK (project_mismatch_accepted IN (0, 1)),
            has_markdown INTEGER NOT NULL DEFAULT 0 CHECK (has_markdown IN (0, 1)),
            markdown_text TEXT
        )""",
        "CREATE INDEX ix_review_imports_review ON review_imports(review_id, seq)",
        """CREATE TABLE review_findings (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            import_id TEXT NOT NULL REFERENCES review_imports(id),
            finding_id TEXT NOT NULL,
            raw TEXT NOT NULL,
            normalized TEXT NOT NULL,
            category TEXT,
            severity TEXT,
            reviewer_provider TEXT,
            round INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (import_id, finding_id)
        )""",
        "CREATE INDEX ix_review_findings_import ON review_findings(import_id, seq)",
        """CREATE TABLE verification_records (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            finding_key TEXT NOT NULL REFERENCES review_findings(id),
            record TEXT NOT NULL,
            status TEXT NOT NULL,
            decided_by TEXT NOT NULL CHECK (decided_by IN ('system', 'user')),
            file_hashes TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        )""",
        "CREATE INDEX ix_verification_records_finding ON verification_records(finding_key, seq)",
        """CREATE TABLE user_decisions (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            finding_key TEXT NOT NULL REFERENCES review_findings(id),
            decision TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""",
        "CREATE INDEX ix_user_decisions_finding ON user_decisions(finding_key, seq)",
        *_append_only("review_imports"),
        *_append_only("review_findings"),
        *_append_only("verification_records"),
        *_append_only("user_decisions"),
    ),
    # v6: scheduling models (editable user configuration) and schedule runs (append-only results).
    (
        """CREATE TABLE schedule_models (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            version INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
        """CREATE TABLE schedule_runs (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            problem_name TEXT NOT NULL,
            problem_fingerprint TEXT NOT NULL,
            status TEXT NOT NULL,
            scenario_count INTEGER NOT NULL,
            max_abs_deviation REAL,
            record TEXT NOT NULL
        )""",
        *_append_only("schedule_runs"),
    ),
    # v7: deep workbook structure records (regions, classifications, dependency map, risks),
    # removed with their project file like X-Ray records.
    (
        """CREATE TABLE workbook_structures (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            file_id TEXT NOT NULL REFERENCES project_files(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
        "CREATE INDEX ix_workbook_structures_file ON workbook_structures(file_id, seq)",
    ),
    # v8: schedule imports (proposal from a workbook, plus every confirmed apply and its provenance),
    # removed with their project file. The scheduling models they created are kept.
    (
        """CREATE TABLE schedule_imports (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            file_id TEXT NOT NULL REFERENCES project_files(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
        "CREATE INDEX ix_schedule_imports_file ON schedule_imports(file_id, seq)",
    ),
    # v9: schedule exports (Excel files in the project's export folder; blocked write-backs keep their
    # measured losses). Runs are append-only, so exports reference them without a foreign key.
    (
        """CREATE TABLE schedule_exports (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            run_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('written', 'blocked')),
            file_name TEXT,
            sha256 TEXT,
            record TEXT NOT NULL
        )""",
        "CREATE INDEX ix_schedule_exports_run ON schedule_exports(run_id, seq)",
    ),
    # v10: change-impact analyses of a scheduling model, removed with the model.
    (
        """CREATE TABLE schedule_impacts (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            model_id TEXT NOT NULL REFERENCES schedule_models(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
        "CREATE INDEX ix_schedule_impacts_model ON schedule_impacts(model_id, seq)",
    ),
    # v11: identifiers a review package contains (finding ids, scheduling models with their employee and shift
    # ids and fingerprints), so a reviewer's references can be checked on import. '{}' = not recorded.
    (
        "ALTER TABLE review_exports ADD COLUMN reference_index TEXT NOT NULL DEFAULT '{}'",
    ),
    # v12: the results index shared by all analytical modules (app.models.results). Results are immutable.
    (
        """CREATE TABLE analysis_results (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            module TEXT NOT NULL,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            input_fingerprint TEXT NOT NULL,
            envelope TEXT NOT NULL,
            payload TEXT NOT NULL
        )""",
        "CREATE INDEX ix_analysis_results_module ON analysis_results(module, kind, seq)",
        "CREATE INDEX ix_analysis_results_fingerprint ON analysis_results(input_fingerprint)",
        *_append_only("analysis_results"),
    ),
    # v13: Simulation Lab saved model definitions (parametric, staffing, queue); editable, versioned.
    # Simulation results themselves live in analysis_results.
    (
        """CREATE TABLE simulation_models (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('parametric', 'staffing', 'queue')),
            version INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
        "CREATE INDEX ix_simulation_models_updated ON simulation_models(updated_at)",
    ),
    # v14: Optimization Lab saved, editable model definitions (versioned on every update). Solves are stored in
    # analysis_results, not here.
    (
        """CREATE TABLE optimization_models (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            version INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
    ),
    # v15: analytical cases. A case header (renamable, archivable, never deleted) and its versions: permanent
    # reference sets with the fingerprints pinned at the time, each pointing at its parent version.
    (
        """CREATE TABLE analysis_cases (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            latest_version INTEGER NOT NULL,
            archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0, 1))
        )""",
        """CREATE TABLE case_versions (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            case_id TEXT NOT NULL REFERENCES analysis_cases(id),
            version INTEGER NOT NULL,
            parent_id TEXT,
            created_at TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            content_hash TEXT NOT NULL,
            record TEXT NOT NULL,
            UNIQUE (case_id, version)
        )""",
        *_append_only("case_versions"),
    ),
    # v16: Report Studio: editable report definitions (title, description, audience, ordered sections referencing
    # results by id), stored whole as JSON with a version for optimistic concurrency.
    (
        """CREATE TABLE reports (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            version INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
    ),
    # v17: Model Studio: saved, editable workflow definitions (versioned on every update) and their runs (per-step status,
    # updated while a run executes). Each finished run is also stored in analysis_results (kind workflow_run).
    (
        """CREATE TABLE workflows (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            version INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
        """CREATE TABLE workflow_runs (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
            job_id TEXT,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
        "CREATE INDEX ix_workflow_runs_workflow ON workflow_runs(workflow_id, seq)",
    ),
    # v18: Workbook X-Ray dependency index (derived data, only the latest per file is kept; cascades with its X-Ray
    # record and its file), approved X-Ray anomaly exceptions (per file, keyed by a finding key that includes both
    # formula forms, so an approval goes stale when the formula changes), and the local history of analysis exports
    # (what was exported, from which source, in which format and mode, with which settings; no telemetry).
    (
        """CREATE TABLE xray_indexes (
            xray_id TEXT PRIMARY KEY REFERENCES workbook_xrays(id) ON DELETE CASCADE,
            file_id TEXT NOT NULL REFERENCES project_files(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            format TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            data BLOB NOT NULL
        )""",
        "CREATE INDEX ix_xray_indexes_file ON xray_indexes(file_id)",
        """CREATE TABLE xray_exceptions (
            id TEXT PRIMARY KEY,
            file_id TEXT NOT NULL REFERENCES project_files(id) ON DELETE CASCADE,
            finding_key TEXT NOT NULL,
            created_at TEXT NOT NULL,
            record TEXT NOT NULL,
            UNIQUE (file_id, finding_key)
        )""",
        """CREATE TABLE analysis_exports (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            module TEXT NOT NULL,
            created_at TEXT NOT NULL,
            status TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
        "CREATE INDEX ix_analysis_exports_module ON analysis_exports(module, seq)",
    ),
    # v19: focused X-Ray analyses (cell-level results for chosen sheets/ranges, answered from the dependency index).
    # One row per run, updated after every finished unit so a cancelled run resumes where it stopped. Cascades with
    # its X-Ray record (a newer X-Ray deletes the older index, so older focus results can be read but not resumed).
    (
        """CREATE TABLE xray_focus (
            id TEXT PRIMARY KEY,
            xray_id TEXT NOT NULL REFERENCES workbook_xrays(id) ON DELETE CASCADE,
            file_id TEXT NOT NULL REFERENCES project_files(id) ON DELETE CASCADE,
            request_key TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            status TEXT NOT NULL,
            record TEXT NOT NULL
        )""",
        "CREATE INDEX ix_xray_focus_file ON xray_focus(file_id, updated_at)",
        "CREATE INDEX ix_xray_focus_request ON xray_focus(xray_id, request_key)",
    ),
]
