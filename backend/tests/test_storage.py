"""Storage layer: migrations, connection pragmas, IDs and path derivation."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core.errors import NotFoundError
from app.storage.catalog import Catalog
from app.storage.db import connect, migrate, user_version
from app.storage.ids import is_grant_id, is_project_id, new_grant_id, new_project_id
from app.storage.layout import DataLayout
from app.storage.migrations import CATALOG_MIGRATIONS, PROJECT_MIGRATIONS


def test_migrations_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "c.sqlite"
    with connect(db) as conn:
        assert migrate(conn, CATALOG_MIGRATIONS) == len(CATALOG_MIGRATIONS)
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    with connect(db) as conn:
        assert migrate(conn, CATALOG_MIGRATIONS) == len(CATALOG_MIGRATIONS)
        assert user_version(conn) == len(CATALOG_MIGRATIONS)
        again = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"projects", "file_grants", "settings"} <= tables
    assert tables == again
    # Constructing the catalog twice on the same directory must also be harmless.
    Catalog(DataLayout(tmp_path / "d"))
    Catalog(DataLayout(tmp_path / "d"))


def test_failed_migration_step_rolls_back(tmp_path: Path) -> None:
    steps = [("CREATE TABLE a (x INTEGER)",), ("CREATE TABLE b (y INTEGER)", "THIS IS NOT SQL")]
    with connect(tmp_path / "m.sqlite") as conn:
        with pytest.raises(sqlite3.OperationalError):
            migrate(conn, steps)
        assert user_version(conn) == 1
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
        assert "a" in names and "b" not in names


def test_newer_schema_refused(tmp_path: Path) -> None:
    with connect(tmp_path / "n.sqlite") as conn:
        conn.execute("PRAGMA user_version = 99")
        with pytest.raises(RuntimeError):
            migrate(conn, PROJECT_MIGRATIONS)


def test_wal_and_foreign_keys_enabled(tmp_path: Path) -> None:
    with connect(tmp_path / "p.sqlite") as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_connection_is_closed_after_use(tmp_path: Path) -> None:
    with connect(tmp_path / "q.sqlite") as conn:
        pass
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


def test_id_formats() -> None:
    pid, gid = new_project_id(), new_grant_id()
    assert is_project_id(pid) and len(pid) == 20
    assert is_grant_id(gid) and len(gid) == 36
    assert new_project_id() != pid


@pytest.mark.parametrize("bad", [
    "../x", "prj_../../", "PRJ_0123456789ABCDEF", "prj_0123456789abcdef\n", "prj_0123456789abcde",
    "prj_0123456789abcdefa", "prj_0123456789abcdeg", "", "..", "prj_0123456789abcdef/..",
    "C:\\Windows", "prj_0123456789abc\\..",
])
def test_project_dir_rejects_invalid_ids(tmp_path: Path, bad: str) -> None:
    layout = DataLayout(tmp_path / "data")
    with pytest.raises(NotFoundError):
        layout.project_dir(bad)


def test_project_dir_is_inside_projects_root(tmp_path: Path) -> None:
    layout = DataLayout(tmp_path / "data")
    pid = new_project_id()
    assert layout.project_dir(pid).parent == layout.projects_root
