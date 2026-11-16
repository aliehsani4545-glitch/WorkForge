"""CSV / TSV inspection.

Heuristics and their limits
---------------------------
* **Encoding**: the whole file is streamed through a strict UTF-8 decoder
  (``utf-8-sig`` if it starts with a BOM). If that fails, strict ``cp1252`` is
  tried, then ``latin-1`` (which accepts any byte sequence, so it can be wrong
  for other legacy code pages). Non-UTF-8 files are decoded and re-encoded to
  UTF-8 *in memory* before parsing (memory ~3x file size).
* **Delimiter**: ``.tsv`` is always tab. For ``.csv``, :class:`csv.Sniffer`
  chooses among ``, ; TAB |`` on the first 64 KiB; when it cannot decide,
  ``,`` is used and a ``delimiter_fallback`` diagnostic is emitted.
* **Header**: the first row is assumed to be the header (``detection =
  'heuristic'``). Header names are whitespace-trimmed, empty header cells become ``Column N`` and duplicates get a
  `` (2)``, `` (3)``... suffix (``header_repaired`` diagnostic).
* **Nulls**: an empty field (quoted ``""`` or not) is null (also during type
  inference, via ``null_values=""``). A blank line
  becomes an all-null row and is counted in ``empty_row_count``. Rows with
  *fewer* fields than the header are padded with nulls by the parser (not
  detectable here); rows with *more* fields trigger a re-parse with truncation
  and a ``ragged_lines`` warning.
* **Types**: Polars infers types from the first 10,000 rows (dates/datetimes
  included). If a later value contradicts the inferred type, the file is
  re-parsed with every column as string and ``schema_inference_failed`` is
  emitted.
* **Decimal commas** (``1,5``) are *not* converted. A string column whose
  non-null values are mostly decimal-comma numbers gets a
  ``decimal_comma_suspected`` diagnostic.
* Cancellation is checked while streaming for encoding detection and between
  columns while profiling; the Polars parse itself is one uninterruptible call.
"""

from __future__ import annotations

import codecs
import csv
import io
import re
from pathlib import Path
from typing import Any

import polars as pl

from app.core.errors import ValidationFailed
from app.models.files import Diagnostic, DiagnosticLevel, FileFormat, TableInspection

from .hashing import CHUNK_SIZE
from .profiling import profile_frame
from .result import CancelCheck, FormatResult, Progress

SNIFF_BYTES = 64 * 1024
INFER_SCHEMA_LENGTH = 10_000
CANDIDATE_DELIMITERS = ",;\t|"
_DECIMAL_COMMA = re.compile(r"^\s*[+-]?(\d{1,3}([ . ]\d{3})+|\d+),\d+\s*$")


def detect_encoding(path: Path, cancel_check: CancelCheck = None) -> str:
    """Return ``'utf-8-sig'``, ``'utf-8'``, ``'cp1252'`` or ``'latin-1'``."""
    decoder = codecs.getincrementaldecoder("utf-8")(errors="strict")
    first = b""
    try:
        with path.open("rb") as fh:
            while True:
                if cancel_check is not None:
                    cancel_check()
                chunk = fh.read(CHUNK_SIZE)
                if not first:
                    first = chunk[:3]
                if not chunk:
                    decoder.decode(b"", final=True)
                    break
                decoder.decode(chunk)
        return "utf-8-sig" if first.startswith(codecs.BOM_UTF8) else "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        path.read_bytes().decode("cp1252")
        return "cp1252"
    except UnicodeDecodeError:
        return "latin-1"


def _read_sample(path: Path, encoding: str) -> str:
    with path.open("rb") as fh:
        raw = fh.read(SNIFF_BYTES)
    text = codecs.getincrementaldecoder(encoding)(errors="replace").decode(raw, final=False)
    if len(raw) == SNIFF_BYTES and "\n" in text:
        text = text[: text.rfind("\n") + 1]
    return text


def sniff_delimiter(sample: str) -> str | None:
    """Return the sniffed delimiter among ``, ; TAB |`` or ``None`` if undecidable."""
    if not sample.strip():
        return None
    try:
        return csv.Sniffer().sniff(sample, delimiters=CANDIDATE_DELIMITERS).delimiter
    except csv.Error:
        return None


def repair_header(raw: list[str]) -> list[str]:
    """Replace empty names with ``Column N`` (1-based) and suffix duplicates."""
    out: list[str] = []
    used: set[str] = set()
    for i, name in enumerate(raw):
        base = name.strip() or f"Column {i + 1}"
        candidate, k = base, 2
        while candidate in used:
            candidate = f"{base} ({k})"
            k += 1
        used.add(candidate)
        out.append(candidate)
    return out


def _parse(source: Any, delimiter: str, diagnostics: list[Diagnostic]) -> pl.DataFrame:
    base: dict[str, Any] = dict(separator=delimiter, has_header=True, null_values="", glob=False,
                                raise_if_empty=False)
    ragged = False
    strings = False
    last_error: Exception | None = None
    for _ in range(3):
        opts = dict(base, truncate_ragged_lines=ragged)
        if strings:
            opts["infer_schema"] = False
        else:
            opts.update(infer_schema_length=INFER_SCHEMA_LENGTH, try_parse_dates=True)
        if isinstance(source, io.BytesIO):
            source.seek(0)
        try:
            df = pl.read_csv(source, **opts)
        except Exception as exc:  # polars raises several error types
            last_error = exc
            if "more fields" in str(exc) and not ragged:
                ragged = True
            elif not strings:
                strings = True
            else:
                break
            continue
        if ragged:
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.warning, code="ragged_lines",
                message="Some rows have more fields than the header; extra fields were dropped."))
        if strings:
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.warning, code="schema_inference_failed",
                message=("Type inference failed (" + str(last_error).splitlines()[0] + "); "
                         "all columns were read as text.")))
        return df
    raise ValidationFailed(f"Could not parse delimited file: {str(last_error).splitlines()[0]}",
                           code="parse_error")


def inspect_delimited(path: Path, *, preview_rows: int, cancel_check: CancelCheck,
                      progress: Progress) -> FormatResult:
    """Inspect a ``.csv`` or ``.tsv`` file (see module docstring)."""
    fmt = FileFormat.tsv if path.suffix.lower() == ".tsv" else FileFormat.csv
    diagnostics: list[Diagnostic] = []
    if progress:
        progress(0.1, "Detecting encoding")
    encoding = detect_encoding(path, cancel_check)
    if encoding not in ("utf-8", "utf-8-sig"):
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.warning, code="encoding_fallback",
            message=f"File is not valid UTF-8; decoded as {encoding}. Check special characters."))
    sample = _read_sample(path, encoding)
    if fmt is FileFormat.tsv:
        delimiter = "\t"
    else:
        sniffed = sniff_delimiter(sample)
        delimiter = sniffed or ","
        if sniffed is None and sample.strip():
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.info, code="delimiter_fallback",
                message="Delimiter could not be detected; assuming ','."))

    if cancel_check is not None:
        cancel_check()
    if progress:
        progress(0.3, "Parsing")
    if encoding in ("utf-8", "utf-8-sig"):
        source: Any = str(path)
    else:
        source = io.BytesIO(path.read_bytes().decode(encoding).encode("utf-8"))
    df = _parse(source, delimiter, diagnostics)

    raw_header = next(csv.reader(io.StringIO(sample.lstrip("﻿")), delimiter=delimiter), [])
    if df.width and len(raw_header) == df.width:
        repaired = repair_header(raw_header)
        if repaired != raw_header:
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.warning, code="header_repaired",
                message="Header names were normalised (whitespace trimmed, empty or duplicate names renamed).",
                location={"original": raw_header, "renamed": repaired}))
        df.columns = repaired
    elif df.width:
        # header spans a quoted newline beyond the sample, or parser disagreement
        repaired = repair_header(list(df.columns))
        if repaired != list(df.columns):
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.warning, code="header_repaired",
                message="Header names were normalised (whitespace trimmed, empty or duplicate names renamed).",
                location={"original": list(df.columns), "renamed": repaired}))
        df.columns = repaired

    if cancel_check is not None:
        cancel_check()
    if progress:
        progress(0.6, "Profiling columns")
    result = profile_frame(df, preview_rows=preview_rows, cancel_check=cancel_check,
                           location={"table_id": "data"})
    diagnostics.extend(result.diagnostics)
    for name in df.columns:
        s = df.get_column(name)
        if s.dtype != pl.String:
            continue
        values = s.drop_nulls()
        if values.len() == 0:
            continue
        hits = int(values.str.contains(_DECIMAL_COMMA.pattern).sum())
        if hits * 2 > values.len():
            diagnostics.append(Diagnostic(
                level=DiagnosticLevel.warning, code="decimal_comma_suspected",
                location={"table_id": "data", "column": name},
                message=(f"Column '{name}': {hits} of {values.len()} values look like numbers with a "
                         "decimal comma (e.g. '1,5'). They were kept as text, not converted.")))

    table = TableInspection(
        table_id="data", name=path.name, kind="dataset", detection="heuristic",
        header_row=1 if df.width else None, row_count=result.row_count,
        column_count=len(result.columns), columns=result.columns,
        duplicate_row_count=result.duplicate_row_count, empty_row_count=result.empty_row_count,
        preview=result.preview, preview_truncated=result.preview_truncated, value_source="literal")
    return FormatResult(format=fmt, tables=[table], diagnostics=diagnostics,
                        encoding=encoding, delimiter=delimiter)
