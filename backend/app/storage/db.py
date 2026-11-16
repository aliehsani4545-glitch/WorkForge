"""SQLite connection helper and ``PRAGMA user_version`` migration runner.

Connection strategy: **one short-lived connection per operation.**

* Thread safety: FastAPI runs sync endpoints on a threadpool, and jobs run on
  their own workers. A connection is never shared between threads, so no global
  lock is needed and ``check_same_thread`` keeps its default protection.
* Windows file locking: a project folder can only be renamed into the trash
  when no handle on its ``project.sqlite`` is open. Short-lived connections
  guarantee that between operations; a long-lived pooled connection would not.
* Cost: opening a local SQLite file takes well under a millisecond, which is
  negligible next to HTTP handling.

SQLite itself serialises concurrent writers. ``busy_timeout`` makes a writer
wait for the lock instead of failing immediately.

Connections run in autocommit mode (``isolation_level=None``) and transactions
are explicit through :func:`transaction`, so where one starts and ends is always
visible in the code.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path

BUSY_TIMEOUT_MS = 5000

MigrationStep = Sequence[str]
"""One migration step: SQL statements applied together in one transaction."""


def _configure(conn: sqlite3.Connection) -> None:
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    # journal_mode cannot change inside a transaction; autocommit mode guarantees none is open.
    mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]
    if str(mode).lower() != "wal":
        raise RuntimeError(f"could not enable WAL journal mode (got {mode!r})")
    conn.execute("PRAGMA foreign_keys = ON")


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    """Open a configured connection and always close it.

    ``with sqlite3.connect(...)`` on its own only commits; it never closes.
    """
    conn = sqlite3.connect(str(path), isolation_level=None, timeout=BUSY_TIMEOUT_MS / 1000)
    with closing(conn):
        _configure(conn)
        yield conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Explicit write transaction.

    ``BEGIN IMMEDIATE`` takes the write lock up front, which makes
    check-then-write sequences atomic across connections.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def user_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def migrate(conn: sqlite3.Connection, steps: Sequence[MigrationStep]) -> int:
    """Apply any pending migration steps in order and return the resulting version.

    Step ``i`` (0-based) upgrades the schema from version ``i`` to ``i + 1``.
    Each step runs in its own ``BEGIN IMMEDIATE`` transaction together with the
    ``user_version`` bump, so a failed step leaves the database at the previous
    version. The version is re-read inside the transaction, so two connections
    migrating at the same time cannot apply a step twice. ``executescript`` is
    avoided because it commits any open transaction before it runs.
    """
    target = len(steps)
    found = user_version(conn)
    if found > target:
        raise RuntimeError(f"database schema version {found} is newer than supported ({target})")
    if found == target:  # fast path: no write lock is taken when the schema is current
        return found
    while True:
        with transaction(conn):
            current = user_version(conn)
            if current >= target:
                return current
            for statement in steps[current]:
                conn.execute(statement)
            # PRAGMA values cannot be bound as parameters. This is a trusted int, not user data.
            conn.execute(f"PRAGMA user_version = {int(current + 1)}")
