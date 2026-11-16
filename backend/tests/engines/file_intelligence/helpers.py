"""Fixture builders and shared assertions for File Intelligence tests."""

from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

from app.models.files import FileInspection


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_bytes(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


def write_text(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path.write_bytes(text.encode(encoding))
    return path


def inject_cached_values(path: Path, sheet_part: str, cached: dict[str, str]) -> None:
    """Rewrite ``<f>FORMULA</f><v />`` into ``<f>FORMULA</f><v>VALUE</v>`` in a sheet part.

    Simulates a workbook last saved by Excel (which stores cached results).
    ``cached`` maps formula text (without '=') to the literal cached value.
    """
    tmp = path.with_suffix(path.suffix + ".tmp")
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == sheet_part:
                text = data.decode("utf-8")
                for formula, value in cached.items():
                    needle = f"<f>{formula}</f><v />"
                    assert needle in text, needle
                    text = text.replace(needle, f"<f>{formula}</f><v>{value}</v>")
                data = text.encode("utf-8")
            dst.writestr(item, data)
    shutil.move(tmp, path)


def add_zip_part(path: Path, name: str, data: bytes) -> None:
    """Append a part to an existing zip container (e.g. a fake vbaProject.bin)."""
    with zipfile.ZipFile(path, "a") as zf:
        zf.writestr(name, data)


def assert_invariants(result: FileInspection, preview_rows: int = 200) -> None:
    """Contract invariants that must hold for every inspection result."""
    # strict JSON: no NaN, no non-JSON objects in Any-typed fields
    json.dumps(result.model_dump(mode="python"), allow_nan=False)
    json.dumps(result.model_dump(mode="json"), allow_nan=False)
    ids = [t.table_id for t in result.tables]
    assert len(ids) == len(set(ids)), ids
    for t in result.tables:
        assert t.column_count == len(t.columns)
        assert len(t.preview) == min(preview_rows, t.row_count)
        assert t.preview_truncated == (t.row_count > preview_rows)
        for row in t.preview:
            assert len(row) == t.column_count
        for i, c in enumerate(t.columns):
            assert c.index == i
            assert c.null_count + c.non_null_count == t.row_count, (t.table_id, c.name)
            assert sum(c.type_counts.values()) == c.non_null_count, (t.table_id, c.name)
            assert c.distinct_count is not None
            assert c.distinct_count <= c.non_null_count
            assert len(c.sample_values) <= 5
            assert set(c.type_counts) <= {
                "integer", "float", "boolean", "date", "datetime", "time", "duration", "string"}
            if c.non_null_count == 0:
                assert c.inferred_type.value == "empty"
        assert t.duplicate_row_count <= max(t.row_count - 1, 0)


def codes(result: FileInspection) -> list[str]:
    return [d.code for d in result.diagnostics]


def diag(result: FileInspection, code: str) -> Any:
    found = [d for d in result.diagnostics if d.code == code]
    assert found, f"diagnostic {code!r} not found in {codes(result)}"
    return found[0]


def table(result: FileInspection, table_id: str):
    for t in result.tables:
        if t.table_id == table_id:
            return t
    raise AssertionError(f"table {table_id!r} not in {[t.table_id for t in result.tables]}")


def column(tbl, name: str):
    for c in tbl.columns:
        if c.name == name:
            return c
    raise AssertionError(f"column {name!r} not in {[c.name for c in tbl.columns]}")
