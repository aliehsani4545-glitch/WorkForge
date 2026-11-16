"""Access to the global catalog database (projects index, grants, settings)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from app.storage.db import connect, migrate
from app.storage.layout import DataLayout
from app.storage.migrations import CATALOG_MIGRATIONS


class Catalog:
    """Owns ``catalog.sqlite``. Migrations run once, when the catalog is opened."""

    def __init__(self, layout: DataLayout) -> None:
        self.layout = layout
        layout.ensure()
        with connect(layout.catalog_db) as conn:
            migrate(conn, CATALOG_MIGRATIONS)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with connect(self.layout.catalog_db) as conn:
            yield conn
