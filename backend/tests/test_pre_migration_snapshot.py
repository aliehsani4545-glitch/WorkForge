"""Upgrades keep a copy of the database as it was before its schema changes (data preservation)."""

from __future__ import annotations

import sqlite3
import threading
import zipfile
from pathlib import Path

from app.storage.db import connect, migrate, pre_migration_path, user_version

STEPS = [
    ["CREATE TABLE notes (id INTEGER PRIMARY KEY, text TEXT NOT NULL)"],
    ["ALTER TABLE notes ADD COLUMN tag TEXT"],
    ["CREATE TABLE extra (id INTEGER PRIMARY KEY)"],
]


def _rows(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute("SELECT id, text FROM notes ORDER BY id").fetchall()
    finally:
        conn.close()


def test_upgrade_snapshots_the_old_database_once_and_never_overwrites_it(tmp_path: Path) -> None:
    db = tmp_path / "project.sqlite"
    with connect(db) as conn:
        assert migrate(conn, STEPS[:1]) == 1
        conn.execute("INSERT INTO notes (text) VALUES ('kept in the WAL')")  # committed, may still sit in -wal
        assert not pre_migration_path(db, 1).exists()  # a brand-new database has nothing to preserve

    with connect(db) as conn:
        assert migrate(conn, STEPS[:2]) == 2
    snap = pre_migration_path(db, 1)
    assert snap.is_file() and not list(tmp_path.glob("*.tmp"))
    s = sqlite3.connect(str(snap))
    try:
        assert user_version(s) == 1
        assert [r[1] for r in s.execute("PRAGMA table_info(notes)")] == ["id", "text"]  # the old schema
        assert s.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        s.close()
    assert _rows(snap) == [(1, "kept in the WAL")]
    before = snap.read_bytes()

    with connect(db) as conn:
        conn.execute("INSERT INTO notes (text) VALUES ('after')")
        assert migrate(conn, STEPS) == 3
    assert pre_migration_path(db, 2).is_file()
    assert snap.read_bytes() == before  # the v1 snapshot is untouched
    assert _rows(pre_migration_path(db, 2)) == [(1, "kept in the WAL"), (2, "after")]

    with connect(db) as conn:  # current schema: no new snapshot, no write
        assert migrate(conn, STEPS) == 3
    assert sorted(p.name for p in tmp_path.glob("*.bak")) == [pre_migration_path(db, 1).name,
                                                            pre_migration_path(db, 2).name]


def test_backups_leave_pre_migration_snapshots_out(client, services, settings) -> None:
    from tests.test_backup_restore import _backup, _project_with_data

    pid = _project_with_data(client, services)
    db = settings.data_dir / "projects" / pid / "project.sqlite"
    assert db.is_file()
    snap = pre_migration_path(db, 1)
    snap.write_bytes(b"old schema copy")
    archive = settings.data_dir / "backups" / f"{_backup(client, pid)['backup_id']}.zip"
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
    assert "project.sqlite" in names and snap.name not in names


def test_concurrent_first_opens_after_an_upgrade_both_succeed_with_one_copy(tmp_path: Path) -> None:
    db = tmp_path / "project.sqlite"
    with connect(db) as conn:
        migrate(conn, STEPS[:1])
        conn.execute("INSERT INTO notes (text) VALUES ('x')")
    for round_ in range(5):  # repeat: the race window is small
        if round_:
            for p in tmp_path.glob("*.bak"):
                p.unlink()
            with connect(db) as conn:  # back to an old version for the next round
                conn.execute("PRAGMA user_version = 1")
                conn.execute("DROP TABLE IF EXISTS extra")
        barrier, errors, versions = threading.Barrier(4), [], []

        def open_project() -> None:
            try:
                with connect(db) as conn:
                    barrier.wait()
                    versions.append(migrate(conn, [STEPS[0], [], STEPS[2]]))
            except BaseException as exc:  # noqa: BLE001 - collected and asserted below
                errors.append(exc)

        threads = [threading.Thread(target=open_project) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == [] and versions == [3, 3, 3, 3]
        assert [p.name for p in tmp_path.glob("*.bak")] == [pre_migration_path(db, 1).name]
        assert not list(tmp_path.glob("*.tmp"))
        assert _rows(pre_migration_path(db, 1)) == [(1, "x")]
