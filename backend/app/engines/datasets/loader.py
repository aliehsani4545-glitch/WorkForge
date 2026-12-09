"""Dataset loader: one table of a tabular file -> a Polars DataFrame.

Table boundaries, header rows and column names are *identical* to
:func:`app.engines.file_intelligence.inspect_file` for the same ``table_id``
(tested). To guarantee that, the loader reuses File Intelligence's own helpers
(header detection, header repair, encoding/delimiter detection, JSON parsing
and flattening). Some of those helpers are module-private in File Intelligence
and are imported here deliberately (``delimited._parse``, ``delimited._read_sample``,
``delimited._DECIMAL_COMMA``, ``excel._load``, ``excel._header_names``, ``excel._SheetGrid``, ``jsonfile._parse``,
``jsonfile._is_records``); File Intelligence itself is not modified.

Shared definitions (same as File Intelligence)
----------------------------------------------
* **null** is ``None`` / Polars null. NaN and +/-inf floats are values, not nulls.
* **empty rows** (every value null and, for Excel, no formula cell) are dropped,
  exactly as File Intelligence excludes them from ``row_count``. Data row
  indices used by downstream engines are therefore 0-based positions in the
  loaded frame *after* empty rows are dropped. An ``empty_rows_dropped``
  diagnostic reports how many were removed.

Typing
------
* CSV/TSV and Parquet: Polars dtypes as parsed (same options as File
  Intelligence). Nested/binary Parquet columns are converted to compact JSON
  text (``complex_type`` diagnostic); Categorical/Enum columns are cast to String.
* Excel and JSON: each column's type comes from the Python types of its values
  (:func:`~app.engines.file_intelligence.profiling.combine_types`). A column with
  a single type gets the matching Polars dtype; ``{integer, float}`` becomes
  Float64. A column with incompatible types (e.g. numbers and text) is **not**
  coerced: it is kept as Polars ``String`` (each value rendered as text),
  ``column_types`` reports ``mixed`` and a ``mixed_types`` warning diagnostic
  lists the per-type counts.
* Excel values are the values **cached by Excel at the last save**. Formulas
  are never recalculated; formula cells without a cached value are null.
  ``value_source`` is ``literal`` / ``excel_cached`` / ``mixed`` with the same
  rule as File Intelligence.

``max_rows`` truncates the loaded table *after* boundary detection and empty
row removal (``rows_truncated`` diagnostic); the file is still read in full.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import polars as pl
from openpyxl.utils import get_column_letter, range_boundaries

from app.core.errors import NotFoundError, ValidationFailed
from app.engines.file_intelligence.delimited import (
    _DECIMAL_COMMA,
    _parse as _parse_delimited,
    _read_sample,
    detect_encoding,
    repair_header,
    sniff_delimiter,
)
from app.engines.file_intelligence.cached_values import empty_text_formula_cells
from app.engines.file_intelligence.engine import DOCUMENT_EXTENSIONS, SUPPORTED_EXTENSIONS
from app.engines.file_intelligence.excel import (
    _header_names,
    _load as _load_workbook,
    _SheetGrid,
    detect_macros,
    find_header_row,
)
from app.engines.file_intelligence.jsonfile import _is_records, flatten_record
from app.engines.file_intelligence.jsonfile import _parse as _parse_json
from app.engines.file_intelligence.jsonsafe import to_json_safe
from app.engines.file_intelligence.profiling import (
    CANCEL_EVERY_ROWS,
    combine_types,
    polars_dtype_type,
    python_value_type,
)
from app.models.files import Diagnostic, DiagnosticLevel, FileFormat, InferredType

CancelCheck = Callable[[], None] | None
ValueSource = Literal["literal", "excel_cached", "mixed"]
EMPTY_TEXT_FORMULA = 2   # formula flag for a cell whose cached result is empty text (truthy, like 1 = formula)


@dataclass
class LoadedTable:
    """One loaded table. ``df`` holds data rows only (header excluded, empty rows dropped)."""

    df: pl.DataFrame
    table_id: str
    source_format: str
    column_types: dict[str, InferredType]
    diagnostics: list[Diagnostic] = field(default_factory=list)
    value_source: ValueSource = "literal"
    header_row: int | None = None
    range: str | None = None
    truncated: bool = False

    @property
    def row_count(self) -> int:
        return self.df.height

    @classmethod
    def from_frame(cls, df: pl.DataFrame, *, table_id: str = "data", source_format: str = "memory",
                   column_types: dict[str, InferredType] | None = None,
                   diagnostics: list[Diagnostic] | None = None,
                   value_source: ValueSource = "literal") -> LoadedTable:
        """Wrap an in-memory DataFrame. Missing column types are derived from dtypes."""
        types = dict(column_types or {})
        for name in df.columns:
            if name not in types:
                types[name] = frame_column_type(df.get_column(name))
        return cls(df=df, table_id=table_id, source_format=source_format,
                   column_types={n: types[n] for n in df.columns},
                   diagnostics=list(diagnostics or []), value_source=value_source)


def frame_column_type(s: pl.Series) -> InferredType:
    """Inferred type of a Polars column (``empty`` when it holds no non-null value)."""
    if s.len() == s.null_count():
        return InferredType.empty
    return polars_dtype_type(s.dtype)[0]


# ---------------------------------------------------------------- python values -> polars
_DTYPES: dict[InferredType, pl.DataType] = {
    InferredType.integer: pl.Int64(),
    InferredType.float: pl.Float64(),
    InferredType.boolean: pl.Boolean(),
    InferredType.datetime: pl.Datetime("us"),
    InferredType.date: pl.Date(),
    InferredType.time: pl.Time(),
    InferredType.duration: pl.Duration("us"),
    InferredType.string: pl.String(),
}


def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    safe = to_json_safe(value)
    if isinstance(safe, (dict, list)):
        return json.dumps(safe, ensure_ascii=False, separators=(",", ":"))
    return str(safe) if safe is not None else str(value)


def series_from_python(name: str, values: Sequence[Any], location: dict[str, Any],
                       diagnostics: list[Diagnostic]) -> tuple[pl.Series, InferredType]:
    """Build a typed Series from Python values without silent coercion (see module docstring)."""
    counts: dict[str, int] = {}
    for v in values:
        if v is not None:
            t = python_value_type(v).value
            counts[t] = counts.get(t, 0) + 1
    inferred = combine_types(counts)
    loc = {**location, "column": name}
    if inferred is InferredType.empty:
        return pl.Series(name, [None] * len(values), dtype=pl.String), inferred
    if inferred is not InferredType.mixed:
        data: Sequence[Any] = values
        if inferred is InferredType.float:
            data = [None if v is None else float(v) for v in values]
        try:
            return pl.Series(name, data, dtype=_DTYPES[inferred], strict=True), inferred
        except Exception as exc:  # e.g. integers beyond Int64, tz-mixed datetimes
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.warning, code="type_conversion_failed", location=loc,
                message=(f"Column '{name}': values could not be stored as {inferred.value} "
                         f"({str(exc).splitlines()[0][:200]}); they were kept as text.")))
            return pl.Series(name, [None if v is None else _as_text(v) for v in values],
                             dtype=pl.String), InferredType.mixed
    diagnostics.append(Diagnostic(
        level=DiagnosticLevel.warning, code="mixed_types", location={**loc, "type_counts": counts},
        message=(f"Column '{name}' mixes value types {dict(sorted(counts.items()))}; it was kept as "
                 "text without conversion (values rendered as strings).")))
    return pl.Series(name, [None if v is None else _as_text(v) for v in values],
                     dtype=pl.String), InferredType.mixed


def frame_from_python_rows(names: Sequence[str], rows: Sequence[Sequence[Any]],
                           location: dict[str, Any], diagnostics: list[Diagnostic],
                           cancel_check: CancelCheck = None
                           ) -> tuple[pl.DataFrame, dict[str, InferredType]]:
    series: list[pl.Series] = []
    types: dict[str, InferredType] = {}
    for i, name in enumerate(names):
        if cancel_check is not None:
            cancel_check()
        s, t = series_from_python(name, [r[i] for r in rows], location, diagnostics)
        series.append(s)
        types[name] = t
    return pl.DataFrame(series, height=len(rows)) if series else pl.DataFrame(), types


def _empty_rows_diag(count: int, location: dict[str, Any]) -> Diagnostic:
    return Diagnostic(level=DiagnosticLevel.info, code="empty_rows_dropped", location=location,
                      message=(f"{count} completely empty row(s) were dropped; data row indices "
                               "refer to the remaining rows."))


def _drop_empty_frame_rows(df: pl.DataFrame, location: dict[str, Any],
                           diagnostics: list[Diagnostic]) -> pl.DataFrame:
    if df.width == 0:
        return df
    mask = pl.all_horizontal([pl.col(c).is_null() for c in df.columns])
    empty = int(df.select(mask.sum()).item())
    if empty:
        diagnostics.append(_empty_rows_diag(empty, location))
        return df.filter(~mask)
    return df


# ---------------------------------------------------------------- formats
def _check_path(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in DOCUMENT_EXTENSIONS:
        raise ValidationFailed(f"'{suffix}' is a document, not a table; it can be inspected but not analysed as "
                               "a dataset.", code="not_tabular", details={"extension": suffix})
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValidationFailed(f"Unsupported file format '{suffix or '(none)'}'.",
                               code="unsupported_format", details={"extension": suffix})
    if not path.is_file():
        raise ValidationFailed(f"File not found: {path.name}", code="file_not_found")
    return suffix


def _not_found(table_id: str, available: list[str]) -> NotFoundError:
    return NotFoundError(f"Table '{table_id}' does not exist in this file.", code="table_not_found",
                         details={"table_id": table_id, "available": available})


def _load_delimited(path: Path, cancel_check: CancelCheck) -> LoadedTable:
    """Mirrors ``file_intelligence.delimited.inspect_delimited`` parsing exactly."""
    fmt = FileFormat.tsv if path.suffix.lower() == ".tsv" else FileFormat.csv
    diagnostics: list[Diagnostic] = []
    encoding = detect_encoding(path, cancel_check)
    if encoding not in ("utf-8", "utf-8-sig"):
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.warning, code="encoding_fallback",
            message=f"File is not valid UTF-8; decoded as {encoding}."))
    sample = _read_sample(path, encoding)
    if fmt is FileFormat.tsv:
        delimiter = "\t"
    else:
        delimiter = sniff_delimiter(sample) or ","
    if cancel_check is not None:
        cancel_check()
    source: Any = (str(path) if encoding in ("utf-8", "utf-8-sig")
                   else io.BytesIO(path.read_bytes().decode(encoding).encode("utf-8")))
    df = _parse_delimited(source, delimiter, diagnostics)
    raw_header = next(csv.reader(io.StringIO(sample.lstrip("﻿")), delimiter=delimiter), [])
    if df.width and len(raw_header) == df.width:
        df.columns = repair_header(raw_header)
    elif df.width:
        df.columns = repair_header(list(df.columns))
    loc = {"table_id": "data"}
    df = _drop_empty_frame_rows(df, loc, diagnostics)
    for name in df.columns:
        s = df.get_column(name)
        if s.dtype != pl.String:
            continue
        values = s.drop_nulls()
        if values.len() and int(values.str.contains(_DECIMAL_COMMA.pattern).sum()) * 2 > values.len():
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.warning, code="decimal_comma_suspected",
                location={**loc, "column": name},
                message=(f"Column '{name}': most values look like decimal-comma numbers; "
                         "they were kept as text, not converted.")))
    return LoadedTable(df=df, table_id="data", source_format=fmt.value,
                       column_types={c: frame_column_type(df.get_column(c)) for c in df.columns},
                       diagnostics=diagnostics, header_row=1 if df.width else None)


def _complex_cell_text(value: Any) -> str:
    if isinstance(value, pl.Series):  # List/Array cells arrive as Series
        value = value.to_list()
    return json.dumps(to_json_safe(value), sort_keys=True, ensure_ascii=False)


def _complex_to_text(df: pl.DataFrame, diagnostics: list[Diagnostic]) -> pl.DataFrame:
    casts = []
    for name, dtype in df.schema.items():
        if polars_dtype_type(dtype)[1]:
            casts.append(pl.col(name).map_elements(_complex_cell_text, return_dtype=pl.String,
                                                   skip_nulls=True))
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.info, code="complex_type",
                location={"table_id": "data", "column": name},
                message=f"Column '{name}' has type {dtype}; values were converted to JSON text."))
    return df.with_columns(casts) if casts else df


def _load_parquet(path: Path, cancel_check: CancelCheck) -> LoadedTable:
    diagnostics: list[Diagnostic] = []
    try:
        df = pl.read_parquet(path, glob=False)
    except Exception as exc:
        raise ValidationFailed(f"Could not read Parquet data: {exc}", code="parse_error") from exc
    if cancel_check is not None:
        cancel_check()
    df = _drop_empty_frame_rows(df, {"table_id": "data"}, diagnostics)
    types = {c: frame_column_type(df.get_column(c)) for c in df.columns}
    df = _complex_to_text(df, diagnostics)
    cats = [n for n, dt in df.schema.items() if dt.base_type() in (pl.Categorical, pl.Enum)]
    if cats:  # analysed as plain text
        df = df.with_columns([pl.col(n).cast(pl.String) for n in cats])
    return LoadedTable(df=df, table_id="data", source_format=FileFormat.parquet.value,
                       column_types=types, diagnostics=diagnostics)


def _load_json(path: Path, cancel_check: CancelCheck) -> LoadedTable:
    """Mirrors ``file_intelligence.jsonfile.inspect_json`` record extraction exactly."""
    diagnostics: list[Diagnostic] = []
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationFailed(f"JSON file is not valid UTF-8: {exc}", code="parse_error") from exc
    doc, is_ndjson = _parse_json(text, cancel_check)
    del text
    shape_error = "unsupported_json_shape"
    if is_ndjson:
        if any(not isinstance(r, dict) for r in doc):
            raise ValidationFailed("A JSON Lines record is not an object.", code=shape_error)
        records = doc
    elif _is_records(doc):
        records = doc
    elif isinstance(doc, dict):
        candidates = [k for k, v in doc.items() if isinstance(v, list) and v and _is_records(v)]
        if len(candidates) != 1:
            raise ValidationFailed("Top-level JSON object must contain exactly one array of objects.",
                                   code=shape_error)
        records = doc[candidates[0]]
    else:
        raise ValidationFailed("Unsupported JSON shape.", code=shape_error)
    flat_records: list[dict[str, Any]] = []
    columns: dict[str, None] = {}
    for i, record in enumerate(records):
        if cancel_check is not None and i % CANCEL_EVERY_ROWS == 0:
            cancel_check()
        flat, _ = flatten_record(record)
        flat_records.append(flat)
        for key in flat:
            columns.setdefault(key, None)
    names = list(columns)
    rows = [[rec.get(n) for n in names] for rec in flat_records]
    kept = [r for r in rows if any(v is not None for v in r)]
    loc = {"table_id": "data"}
    if len(kept) != len(rows):
        diagnostics.append(_empty_rows_diag(len(rows) - len(kept), loc))
    df, types = frame_from_python_rows(names, kept, loc, diagnostics, cancel_check)
    return LoadedTable(df=df, table_id="data",
                       source_format=(FileFormat.ndjson if is_ndjson else FileFormat.json).value,
                       column_types=types, diagnostics=diagnostics)


# ---------------------------------------------------------------- excel
def _excel_ids(wb_f: Any) -> list[str]:
    ids: list[str] = []
    for ws in wb_f.worksheets:
        ids.append(f"sheet:{ws.title}")
        for tbl in ws.tables.values():
            ids.append(f"table:{ws.title}!{tbl.displayName or tbl.name}")
    return ids


def _load_excel(path: Path, table_id: str, cancel_check: CancelCheck) -> LoadedTable:
    """Mirrors ``file_intelligence.excel._inspect_loaded`` boundaries exactly."""
    fmt = FileFormat.xlsm if path.suffix.lower() == ".xlsm" else FileFormat.xlsx
    diagnostics: list[Diagnostic] = []
    try:
        if detect_macros(path):
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.warning, code="macros_present",
                message="The workbook contains VBA macros. They were NOT executed."))
    except zipfile.BadZipFile as exc:
        raise ValidationFailed(f"Not a readable Excel workbook: {exc}", code="invalid_file") from exc
    wb_f = _load_workbook(path, data_only=False, read_only=False, diagnostics=diagnostics)
    wb_v = None
    try:
        ids = _excel_ids(wb_f)
        if table_id not in ids:
            raise _not_found(table_id, ids)
        target_ws, target_tbl = None, None
        for ws in wb_f.worksheets:
            if table_id == f"sheet:{ws.title}":
                target_ws = ws
                break
            for tbl in ws.tables.values():
                if table_id == f"table:{ws.title}!{tbl.displayName or tbl.name}":
                    target_ws, target_tbl = ws, tbl
                    break
            if target_ws is not None:
                break
        assert target_ws is not None
        ws = target_ws
        loc: dict[str, Any] = {"sheet": ws.title}
        if not ws._cells:
            return LoadedTable(df=pl.DataFrame(), table_id=table_id, source_format=fmt.value,
                               column_types={}, diagnostics=diagnostics)
        formula_coords = {coord for coord, cell in ws._cells.items() if cell.data_type == "f"}
        min_row, max_row, min_col, max_col = ws.min_row, ws.max_row, ws.min_column, ws.max_column
        width = max_col - min_col + 1
        wb_v = _load_workbook(path, data_only=True, read_only=True, diagnostics=diagnostics)
        values: list[tuple[Any, ...]] = []
        flags: list[tuple[int, ...]] = []   # 0 no formula, 1 formula, EMPTY_TEXT_FORMULA formula cached as ""
        empty_text = (empty_text_formula_cells(path, [ws.title], cancel_check) or {}).get(ws.title, set())
        for offset, row in enumerate(wb_v[ws.title].iter_rows(
                min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col,
                values_only=True)):
            if cancel_check is not None and offset % CANCEL_EVERY_ROWS == 0:
                cancel_check()
            r = min_row + offset
            row = tuple(row) + (None,) * (width - len(row)) if len(row) < width else tuple(row[:width])
            values.append(row)
            flags.append(tuple(EMPTY_TEXT_FORMULA if (r, c) in empty_text else int((r, c) in formula_coords)
                               for c in range(min_col, max_col + 1)))
        grid = _SheetGrid(min_row, min_col, values, flags)

        if target_tbl is None:
            header_idx = find_header_row(values, width)
            if header_idx is None:
                header_row = None
                names = [f"Column {get_column_letter(c)}" for c in range(min_col, max_col + 1)]
                data_v, data_f = values, flags
                first_data_row = min_row
            else:
                header_row = min_row + header_idx
                names = _header_names(list(values[header_idx]), min_col)
                data_v, data_f = values[header_idx + 1:], flags[header_idx + 1:]
                first_data_row = header_row
                if any(v is not None for row in values[:header_idx] for v in row):
                    diagnostics.append(Diagnostic(
                        level=DiagnosticLevel.info, code="rows_above_header", location=loc,
                        message=(f"Sheet '{ws.title}': {header_idx} row(s) above the detected header "
                                 f"row {header_row} are excluded from the table.")))
            rng = f"{get_column_letter(min_col)}{first_data_row}:{get_column_letter(max_col)}{max_row}"
        else:
            tbl = target_tbl
            tname = str(tbl.displayName or tbl.name)
            loc = {"sheet": ws.title, "table": tname}
            c1, r1, c2, r2 = range_boundaries(tbl.ref)
            header_count = 1 if tbl.headerRowCount is None else int(tbl.headerRowCount)
            data_start, data_end = r1 + header_count, r2 - int(tbl.totalsRowCount or 0)
            declared = [str(c.name) for c in tbl.tableColumns] if tbl.tableColumns else []
            if len(declared) == c2 - c1 + 1:
                names = _header_names(declared, c1)
            elif header_count:
                names = _header_names(list(grid.block(r1, r1, c1, c2)[0][0]), c1)
            else:
                names = [f"Column {get_column_letter(c)}" for c in range(c1, c2 + 1)]
            data_v, data_f = (grid.block(data_start, data_end, c1, c2)
                              if data_end >= data_start else ([], []))
            header_row = r1 if header_count else None
            rng = tbl.ref

        n = len(names)
        kept: list[Sequence[Any]] = []
        formula_cells = literal_cells = missing_cached = empty_text_cached = empty = 0
        for vals, flg in zip(data_v, data_f, strict=True):
            vals = list(vals[:n]) + [None] * (n - len(vals))
            flg = list(flg[:n]) + [False] * (n - len(flg))
            if not any(flg) and all(v is None for v in vals):
                empty += 1
                continue
            for v, f in zip(vals, flg, strict=True):
                if f:
                    formula_cells += 1
                    if v is None and f == EMPTY_TEXT_FORMULA:
                        empty_text_cached += 1    # a known result (empty text), still null in the table
                    elif v is None:
                        missing_cached += 1
                elif v is not None:
                    literal_cells += 1
            kept.append(vals)
        if empty:
            diagnostics.append(_empty_rows_diag(empty, loc))
        if formula_cells:
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.info, code="formula_values_cached", location=loc,
                message=(f"{formula_cells} formula cell(s) in this table: values are Excel's cached "
                         "results from the last save. Formulas were NOT recalculated.")))
        if missing_cached:
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.warning, code="formula_values_missing", location=loc,
                message=(f"{missing_cached} formula cell(s) have no cached value (their result is unknown) and "
                         "are treated as null.")))
        if empty_text_cached:
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.info, code="formula_values_empty_text", location=loc,
                message=(f"{empty_text_cached} formula cell(s) return empty text; that is a known value, not a "
                         "missing one. Like empty cells they are null in the table.")))
        value_source: ValueSource = ("literal" if formula_cells == 0 else
                                     "excel_cached" if literal_cells == 0 else "mixed")
        df, types = frame_from_python_rows(names, kept, loc, diagnostics, cancel_check)
        return LoadedTable(df=df, table_id=table_id, source_format=fmt.value, column_types=types,
                           diagnostics=diagnostics, value_source=value_source,
                           header_row=header_row, range=rng)
    finally:
        if wb_v is not None:
            wb_v.close()
        wb_f.close()


# ---------------------------------------------------------------- public API
def list_tables(path: Path) -> list[str]:
    """Table ids in the same order as ``inspect_file(path).tables``."""
    path = Path(path)
    suffix = _check_path(path)
    if suffix in (".xlsx", ".xlsm"):
        wb_f = _load_workbook(path, data_only=False, read_only=False, diagnostics=[])
        try:
            return _excel_ids(wb_f)
        finally:
            wb_f.close()
    return ["data"]


def load_table(path: Path, table_id: str, *, max_rows: int | None = None,
               cancel_check: CancelCheck = None) -> LoadedTable:
    """Load one table (see module docstring). Raises ``NotFoundError('table_not_found')``
    for an unknown ``table_id`` and ``ValidationFailed`` for unreadable files."""
    path = Path(path)
    suffix = _check_path(path)
    if max_rows is not None and max_rows < 0:
        raise ValidationFailed("max_rows must be >= 0", code="invalid_argument")
    if cancel_check is not None:
        cancel_check()
    if suffix in (".xlsx", ".xlsm"):
        table = _load_excel(path, table_id, cancel_check)
    else:
        if table_id != "data":
            raise _not_found(table_id, ["data"])
        if suffix in (".csv", ".tsv"):
            table = _load_delimited(path, cancel_check)
        elif suffix == ".json":
            table = _load_json(path, cancel_check)
        else:
            table = _load_parquet(path, cancel_check)
    if max_rows is not None and table.df.height > max_rows:
        total = table.df.height
        table.df = table.df.head(max_rows)
        table.truncated = True
        table.diagnostics.append(Diagnostic(
            level=DiagnosticLevel.warning, code="rows_truncated",
            location={"table_id": table_id, "loaded": max_rows, "total": total},
            message=f"Only the first {max_rows} of {total} data rows were loaded."))
    return table


__all__ = ["LoadedTable", "frame_column_type", "list_tables", "load_table",
           "series_from_python", "frame_from_python_rows"]
