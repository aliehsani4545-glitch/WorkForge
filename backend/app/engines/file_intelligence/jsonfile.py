"""JSON and JSON Lines inspection (stdlib :mod:`json`).

Accepted shapes
---------------
* A top-level array of objects -> one ``dataset`` table (``table_id='data'``).
* JSON Lines (one object per non-blank line) -> format ``ndjson``. Detected when
  the document as a whole is not valid JSON because of "Extra data".
* A top-level object with exactly one key whose value is an array of objects
  -> that array is used (``records_path`` diagnostic). Anything else raises
  ``ValidationFailed(code='unsupported_json_shape')``.

Nested values (documented choice)
---------------------------------
Nested objects are flattened **one level** with dotted names
(``{"a": {"b": 1}}`` -> column ``a.b``). Deeper objects and all arrays are kept
as compact JSON strings (typed ``string``). A ``nested_values`` diagnostic is
emitted when this happens. Columns are ordered by first appearance; a key that
is missing in a record is null for that record.

Limits: the whole document is parsed in memory (Python objects are ~5-10x the
file size); use ``max_bytes`` to guard. Text must be UTF-8 (BOM allowed).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core.errors import ValidationFailed
from app.models.files import Diagnostic, DiagnosticLevel, FileFormat, TableInspection

from .profiling import CANCEL_EVERY_ROWS, profile_python_rows
from .result import CancelCheck, FormatResult, Progress


def _shape_error(message: str) -> ValidationFailed:
    return ValidationFailed(message, code="unsupported_json_shape")


def _is_records(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, dict) for v in value)


def _parse(text: str, cancel_check: CancelCheck) -> tuple[Any, bool]:
    """Return ``(document, is_ndjson)``."""
    try:
        return json.loads(text), False
    except json.JSONDecodeError as exc:
        if not exc.msg.startswith("Extra data"):
            raise ValidationFailed(f"Invalid JSON: {exc}", code="parse_error") from exc
    records: list[Any] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if cancel_check is not None and lineno % CANCEL_EVERY_ROWS == 0:
            cancel_check()
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValidationFailed(f"Invalid JSON Lines record on line {lineno}: {exc.msg}",
                                   code="parse_error") from exc
    return records, True


def flatten_record(record: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Flatten one level of nested objects; JSON-encode arrays/deeper objects.

    Returns ``(flat_record, had_nested)``.
    """
    flat: dict[str, Any] = {}
    nested = False
    for key, value in record.items():
        key = str(key)
        if isinstance(value, dict):
            nested = True
            for sub, sub_value in value.items():
                if isinstance(sub_value, (dict, list)):
                    sub_value = json.dumps(sub_value, ensure_ascii=False, separators=(",", ":"))
                flat[f"{key}.{sub}"] = sub_value
        elif isinstance(value, list):
            nested = True
            flat[key] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        else:
            flat[key] = value
    return flat, nested


def inspect_json(path: Path, *, preview_rows: int, cancel_check: CancelCheck,
                 progress: Progress) -> FormatResult:
    """Inspect a ``.json`` file (array of records or JSON Lines)."""
    diagnostics: list[Diagnostic] = []
    if progress:
        progress(0.1, "Parsing JSON")
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationFailed(f"JSON file is not valid UTF-8: {exc}", code="parse_error") from exc
    if cancel_check is not None:
        cancel_check()
    doc, is_ndjson = _parse(text, cancel_check)
    del text

    if is_ndjson:
        bad = next((i for i, r in enumerate(doc) if not isinstance(r, dict)), None)
        if bad is not None:
            raise _shape_error(f"JSON Lines record {bad + 1} is not an object.")
        records = doc
    elif _is_records(doc):
        records = doc
    elif isinstance(doc, dict):
        candidates = [k for k, v in doc.items() if isinstance(v, list) and v and _is_records(v)]
        if len(candidates) != 1:
            raise _shape_error("Top-level JSON object must contain exactly one array of objects "
                               f"(found {len(candidates)}).")
        records = doc[candidates[0]]
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.info, code="records_path", location={"key": candidates[0]},
            message=f"Records were read from the top-level key '{candidates[0]}'."))
    else:
        raise _shape_error("JSON must be an array of objects, JSON Lines, or an object holding one "
                           "array of objects.")

    if progress:
        progress(0.4, "Flattening records")
    flat_records: list[dict[str, Any]] = []
    columns: dict[str, None] = {}
    any_nested = False
    for i, record in enumerate(records):
        if cancel_check is not None and i % CANCEL_EVERY_ROWS == 0:
            cancel_check()
        flat, nested = flatten_record(record)
        any_nested = any_nested or nested
        flat_records.append(flat)
        for key in flat:
            columns.setdefault(key, None)
    if any_nested:
        diagnostics.append(Diagnostic(
            level=DiagnosticLevel.info, code="nested_values",
            message=("Nested objects were flattened one level into dotted column names; arrays and "
                     "deeper objects are kept as JSON text.")))
    names = list(columns)
    rows = ([rec.get(n) for n in names] for rec in flat_records)
    if progress:
        progress(0.6, "Profiling columns")
    result = profile_python_rows(names, rows, preview_rows=preview_rows, cancel_check=cancel_check,
                                 location={"table_id": "data"})
    diagnostics.extend(result.diagnostics)
    table = TableInspection(
        table_id="data", name=path.name, kind="dataset", detection="exact", header_row=None,
        row_count=result.row_count, column_count=len(names), columns=result.columns,
        duplicate_row_count=result.duplicate_row_count, empty_row_count=result.empty_row_count,
        preview=result.preview, preview_truncated=result.preview_truncated, value_source="literal")
    return FormatResult(format=FileFormat.ndjson if is_ndjson else FileFormat.json, tables=[table],
                        diagnostics=diagnostics, encoding="utf-8")
