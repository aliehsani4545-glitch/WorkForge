"""Parquet inspection: footer metadata plus Polars profiling.

The physical row count comes from the Parquet footer metadata (via
``pyarrow.parquet`` when it can be imported, otherwise via Polars'
metadata-only ``scan_parquet(...).select(pl.len())``) and is checked against
the rows actually read. Note: on machines where Windows Smart App Control
blocks pyarrow's ``_parquet`` DLL (observed on the development machine), the
Polars path is used and the row-group count is not available.

Profiling reads the whole file into memory (columnar, so typically close to the uncompressed data size). Arrow types are
mapped through the equivalent Polars dtypes (see
:func:`.profiling.polars_dtype_type`); nested and binary types are reported as
``string`` with a ``complex_type`` diagnostic.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import polars as pl

from app.core.errors import ValidationFailed
from app.models.files import Diagnostic, DiagnosticLevel, FileFormat, TableInspection

from .profiling import profile_frame
from .result import CancelCheck, FormatResult, Progress


def read_footer(path: Path) -> dict[str, Any]:
    """Return footer metadata: ``num_rows``, ``row_groups``, ``created_by``, ``reader``."""
    try:
        import pyarrow.parquet as pq  # may be blocked by OS code-integrity policy
    except ImportError:
        pq = None
    try:
        if pq is not None:
            with pq.ParquetFile(path) as pf:
                m = pf.metadata
                return {"num_rows": int(m.num_rows), "row_groups": int(m.num_row_groups),
                        "created_by": m.created_by, "reader": "pyarrow"}
        num_rows = int(pl.scan_parquet(path, glob=False).select(pl.len()).collect().item())
        return {"num_rows": num_rows, "row_groups": None, "created_by": None, "reader": "polars"}
    except Exception as exc:  # ArrowInvalid / polars ComputeError / OSError variants
        raise ValidationFailed(f"Not a readable Parquet file: {exc}", code="invalid_file") from exc


def inspect_parquet(path: Path, *, preview_rows: int, cancel_check: CancelCheck,
                    progress: Progress) -> FormatResult:
    """Inspect a ``.parquet`` file."""
    diagnostics: list[Diagnostic] = []
    if progress:
        progress(0.1, "Reading Parquet metadata")
    meta = read_footer(path)
    if cancel_check is not None:
        cancel_check()
    if progress:
        progress(0.3, "Loading data")
    try:
        df = pl.read_parquet(path, glob=False)
    except Exception as exc:
        raise ValidationFailed(f"Could not read Parquet data: {exc}", code="parse_error") from exc
    num_rows = meta["num_rows"]
    if df.height != num_rows:
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.warning, code="row_count_mismatch",
            message=f"Footer metadata reports {num_rows} rows but {df.height} were read."))
    diagnostics.append(Diagnostic(
        level=DiagnosticLevel.info, code="parquet_metadata",
        location=meta,
        message=(f"Parquet footer: {num_rows} rows"
                 + (f" in {meta['row_groups']} row group(s)" if meta.get("row_groups") is not None else "")
                 + f" (metadata read with {meta['reader']}).")))
    if progress:
        progress(0.6, "Profiling columns")
    result = profile_frame(df, preview_rows=preview_rows, cancel_check=cancel_check,
                           location={"table_id": "data"})
    diagnostics.extend(result.diagnostics)
    table = TableInspection(
        table_id="data", name=path.name, kind="dataset", detection="exact", header_row=None,
        row_count=result.row_count, column_count=len(result.columns), columns=result.columns,
        duplicate_row_count=result.duplicate_row_count, empty_row_count=result.empty_row_count,
        preview=result.preview, preview_truncated=result.preview_truncated, value_source="literal")
    return FormatResult(format=FileFormat.parquet, tables=[table], diagnostics=diagnostics)
