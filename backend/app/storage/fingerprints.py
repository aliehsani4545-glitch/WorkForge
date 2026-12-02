"""Current fingerprints of project items, shared by the case model and the risk register.

A file's fingerprint is the SHA-256 recorded by its latest inspection (``project_files.sha256``); WorkForge does
not re-hash files behind the user's back, so a file changed on disk but not re-inspected still shows its last
inspected hash. Models are fingerprinted by the SHA-256 of their stored record; results by their input fingerprint
(results are immutable); review imports by the SHA-256 of the imported raw file.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

# kind -> (table, label column, fingerprint expression)
_TABLES: dict[str, tuple[str, str, str]] = {
    "schedule_model": ("schedule_models", "name", "record"),
    "simulation_model": ("simulation_models", "name", "record"),
    "optimization_model": ("optimization_models", "name", "record"),
}


def current_file_hashes(conn: sqlite3.Connection) -> dict[str, str | None]:
    return {str(r["id"]): r["sha256"] for r in conn.execute("SELECT id, sha256 FROM project_files")}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def lookup(conn: sqlite3.Connection, kind: str, ref: str, table_id: str | None = None
           ) -> tuple[str, str | None] | None:
    """(label, fingerprint) of an item as it is now, or None when it does not exist."""
    if kind in ("file", "table"):
        row = conn.execute("SELECT name, sha256 FROM project_files WHERE id = ?", (ref,)).fetchone()
        if row is None:
            return None
        if kind == "file":
            return str(row["name"]), row["sha256"]
        return f"{row['name']} · {table_id}", (None if row["sha256"] is None else f"{row['sha256']}:{table_id}")
    if kind in _TABLES:
        table, label, rec = _TABLES[kind]
        row = conn.execute(f"SELECT {label} AS label, {rec} AS rec FROM {table} WHERE id = ?", (ref,)).fetchone()  # noqa: S608
        return None if row is None else (str(row["label"]), _sha(str(row["rec"])))
    if kind == "result":
        row = conn.execute("SELECT title, input_fingerprint FROM analysis_results WHERE id = ?", (ref,)).fetchone()
        return None if row is None else (str(row["title"]), str(row["input_fingerprint"]))
    if kind == "review_import":
        row = conn.execute("SELECT raw_file_name, round, raw_sha256 FROM review_imports WHERE id = ?",
                           (ref,)).fetchone()
        return None if row is None else (f"{row['raw_file_name']} (round {row['round']})", str(row["raw_sha256"]))
    raise ValueError(f"unknown reference kind {kind!r}")


def canonical_hash(items: list[dict[str, Any]]) -> str:
    return _sha(json.dumps(items, sort_keys=True, separators=(",", ":"), ensure_ascii=False))
