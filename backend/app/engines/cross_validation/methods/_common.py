"""Helpers shared by the table-based methods."""

from __future__ import annotations

from typing import Any

import polars as pl

from app.core.errors import ValidationFailed
from app.engines.datasets import LoadedTable

from ..providers import VerificationContext

NUMERIC_DTYPES = (pl.Int8, pl.Int16, pl.Int32, pl.Int64, pl.UInt8, pl.UInt16, pl.UInt32, pl.UInt64,
                  pl.Float32, pl.Float64)
MAX_LISTED_COLUMNS = 50


def load(ctx: VerificationContext, params: dict[str, Any]) -> LoadedTable:
    return ctx.load_table(params["file_id"], params["table_id"])


def require_columns(table: LoadedTable, columns: list[str]) -> None:
    """Raise ``ValidationFailed(code='unknown_column')`` naming every absent column.

    Column names are reviewer-supplied data: they are only compared with the
    table's column names, never interpreted.
    """
    present = set(table.df.columns)
    missing = [c for c in columns if c not in present]
    if missing:
        available = table.df.columns[:MAX_LISTED_COLUMNS]
        raise ValidationFailed(
            f"Unknown column(s) {missing!r} in table {table.table_id!r}; available columns: {available!r}"
            + (" (truncated)" if len(table.df.columns) > MAX_LISTED_COLUMNS else ""),
            code="unknown_column", details={"missing": missing})


def is_numeric(s: pl.Series) -> bool:
    return isinstance(s.dtype, NUMERIC_DTYPES) or s.dtype == pl.Boolean


def require_numeric(table: LoadedTable, column: str) -> pl.Series:
    s = table.df.get_column(column)
    if not (isinstance(s.dtype, NUMERIC_DTYPES)):
        raise ValidationFailed(
            f"Column {column!r} is not numeric (dtype {s.dtype}, inferred "
            f"{table.column_types.get(column, 'unknown')}); values are not converted.",
            code="column_not_numeric")
    return s


def table_ref(params: dict[str, Any], **extra: Any) -> dict[str, Any]:
    ref = {"file_id": params["file_id"], "table_id": params["table_id"]}
    ref.update({k: v for k, v in extra.items() if v is not None})
    return ref


def as_text_key(s: pl.Series) -> pl.Series:
    """Entity/group values as text, for matching ``entities`` filters (compared as text)."""
    if s.dtype == pl.Boolean:
        return s.cast(pl.String).str.to_lowercase()
    return s.cast(pl.String)


def entity_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)
