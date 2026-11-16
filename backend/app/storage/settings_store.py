"""Application settings, stored as one JSON document in the catalog."""

from __future__ import annotations

import json
import logging
import sqlite3

from pydantic import ValidationError

from app.models.core import AppSettings, AppSettingsUpdate
from app.storage.catalog import Catalog
from app.storage.db import transaction
from app.storage.timeutil import to_db, utcnow

log = logging.getLogger("workforge.settings")

SETTINGS_KEY = "app_settings"


class SettingsService:
    def __init__(self, catalog: Catalog) -> None:
        self._catalog = catalog

    def get(self) -> AppSettings:
        """Return the stored settings merged over defaults.

        Fields added in later versions take their defaults. A stored document
        that no longer validates, for example after a bound was tightened, is
        logged and replaced by defaults rather than failing every request.
        """
        with self._catalog.connect() as conn:
            return self._read(conn)

    @staticmethod
    def _read(conn: sqlite3.Connection) -> AppSettings:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (SETTINGS_KEY,)).fetchone()
        if row is None:
            return AppSettings()
        try:
            stored = json.loads(row["value"])
            known = {k: v for k, v in stored.items() if k in AppSettings.model_fields}
            return AppSettings.model_validate(known)
        except (ValueError, AttributeError, ValidationError):
            log.warning("Stored settings are invalid; using defaults")
            return AppSettings()

    def update(self, patch: AppSettingsUpdate) -> AppSettings:
        # An explicit null in the patch means "leave unchanged".
        changes = patch.model_dump(exclude_unset=True, exclude_none=True)
        with self._catalog.connect() as conn:
            # Read, merge and write inside one transaction, so concurrent PATCHes cannot lose fields.
            with transaction(conn):
                merged = AppSettings.model_validate({**self._read(conn).model_dump(), **changes})
                conn.execute(
                    "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)"
                    " ON CONFLICT(key) DO UPDATE SET value = excluded.value,"
                    " updated_at = excluded.updated_at",
                    (SETTINGS_KEY, merged.model_dump_json(), to_db(utcnow())))
        return merged
