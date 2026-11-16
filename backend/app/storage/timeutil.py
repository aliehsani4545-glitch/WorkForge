"""UTC timestamp helpers shared by the storage layer."""

from __future__ import annotations

from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_db(ts: datetime) -> str:
    """Fixed-width ISO-8601 in UTC, so lexical order equals chronological order."""
    return ts.astimezone(timezone.utc).isoformat(timespec="microseconds")


def from_db(value: str) -> datetime:
    return datetime.fromisoformat(value)


def file_stamp(ts: datetime) -> str:
    """Compact UTC stamp that is safe in Windows file names (no colons)."""
    return ts.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
