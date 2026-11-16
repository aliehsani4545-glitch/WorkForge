"""JSON, JSON Lines and Parquet inspection tests."""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from app.core.errors import ValidationFailed
from app.engines.file_intelligence import inspect_file

from .helpers import assert_invariants, codes, column, diag, table, write_text


# ---------------------------------------------------------------- JSON
def test_json_records_nested(tmp_path: Path) -> None:
    records = [
        {"id": 1, "name": "a", "meta": {"x": 1, "deep": {"k": 1}}, "tags": ["p", "q"]},
        {"id": 2, "name": None, "meta": {"x": 2.5}},
        {"id": 1, "name": "a", "meta": {"x": 1, "deep": {"k": 1}}, "tags": ["p", "q"]},
        {},
        {"id": True, "extra": "only here"},
    ]
    r = inspect_file(write_text(tmp_path / "r.json", json.dumps(records)))
    assert_invariants(r)
    assert r.format.value == "json"
    t = table(r, "data")
    assert t.kind == "dataset" and t.table_id == "data"
    assert [c.name for c in t.columns] == ["id", "name", "meta.x", "meta.deep", "tags", "extra"]
    assert "nested_values" in codes(r)
    assert t.row_count == 4 and t.empty_row_count == 1 and t.duplicate_row_count == 1
    idc = column(t, "id")
    assert idc.inferred_type.value == "mixed" and idc.type_counts == {"integer": 3, "boolean": 1}
    assert idc.distinct_count == 3  # 1, 2, True
    assert column(t, "meta.x").inferred_type.value == "float"
    assert column(t, "meta.deep").sample_values == ['{"k":1}']
    assert column(t, "tags").sample_values == ['["p","q"]']
    assert column(t, "extra").null_count == 3


def test_json_lines(tmp_path: Path) -> None:
    text = '{"a": 1, "b": "x"}\n\n{"a": 2, "b": "y"}\n{"a": 2, "b": "y"}\n'
    r = inspect_file(write_text(tmp_path / "l.json", text))
    assert_invariants(r)
    assert r.format.value == "ndjson"
    t = table(r, "data")
    assert t.row_count == 3 and t.duplicate_row_count == 1


def test_json_wrapped_records(tmp_path: Path) -> None:
    doc = {"version": 3, "rows": [{"a": 1}, {"a": 2}]}
    r = inspect_file(write_text(tmp_path / "w.json", json.dumps(doc)))
    assert diag(r, "records_path").location == {"key": "rows"}
    assert table(r, "data").row_count == 2


@pytest.mark.parametrize("doc", [
    [1, 2, 3],
    {"a": 1},
    {"a": [{"x": 1}], "b": [{"y": 2}]},
    "just a string",
    [{"a": 1}, 5],
])
def test_json_unsupported_shape(tmp_path: Path, doc) -> None:
    with pytest.raises(ValidationFailed) as ei:
        inspect_file(write_text(tmp_path / "u.json", json.dumps(doc)))
    assert ei.value.code == "unsupported_json_shape"


def test_json_lines_with_non_object(tmp_path: Path) -> None:
    with pytest.raises(ValidationFailed) as ei:
        inspect_file(write_text(tmp_path / "u.json", '{"a": 1}\n[1, 2]\n'))
    assert ei.value.code == "unsupported_json_shape"


def test_json_invalid(tmp_path: Path) -> None:
    with pytest.raises(ValidationFailed) as ei:
        inspect_file(write_text(tmp_path / "bad.json", '[{"a": 1},'))
    assert ei.value.code == "parse_error"


def test_json_nan_is_json_safe(tmp_path: Path) -> None:
    r = inspect_file(write_text(tmp_path / "n.json", '[{"v": NaN}, {"v": 1.5}, {"v": Infinity}]'))
    assert_invariants(r)
    c = column(table(r, "data"), "v")
    assert c.type_counts == {"float": 3} and c.null_count == 0
    assert c.sample_values == [1.5]
    assert table(r, "data").preview == [[None], [1.5], [None]]
    assert diag(r, "non_finite_values").location["column"] == "v"


# ---------------------------------------------------------------- Parquet
def test_parquet_types_and_counts(tmp_path: Path) -> None:
    df = pl.DataFrame({
        "i": [1, 2, None, 2],
        "f": [1.5, None, math.nan, 1.5],
        "s": ["a", "b", None, "b"],
        "b": [True, False, None, False],
        "d": [date(2025, 1, 1), None, None, None],
        "dt": [datetime(2025, 1, 1, 8), None, None, None],
        "dur": [timedelta(hours=1), None, None, None],
        "lst": [[1, 2], [3], None, [3]],
        "allnull": pl.Series([None, None, None, None], dtype=pl.String),
    })
    path = tmp_path / "x.parquet"
    df.write_parquet(path)
    r = inspect_file(path)
    assert_invariants(r)
    assert r.format.value == "parquet"
    t = table(r, "data")
    types = {c.name: c.inferred_type.value for c in t.columns}
    assert types == {"i": "integer", "f": "float", "s": "string", "b": "boolean", "d": "date",
                     "dt": "datetime", "dur": "duration", "lst": "string", "allnull": "empty"}
    assert t.row_count == 4 and t.empty_row_count == 0
    assert t.duplicate_row_count == 0  # row 4 differs from row 2 in 'f' and 'i'
    assert column(t, "i").null_count == 1 and column(t, "i").distinct_count == 2
    f = column(t, "f")
    assert f.null_count == 1 and f.non_null_count == 3 and f.distinct_count == 2  # 1.5, NaN
    assert "non_finite_values" in codes(r) and "complex_type" in codes(r)
    assert t.preview[2][1] is None  # NaN rendered as null
    assert t.preview[0][6] == "PT3600S"
    assert t.preview[0][7] == [1, 2]
    assert diag(r, "parquet_metadata").location["num_rows"] == 4


def test_parquet_duplicates_and_empty_rows(tmp_path: Path) -> None:
    df = pl.DataFrame({"a": [1, 1, None, 2, 1], "b": ["x", "x", None, "y", "x"]})
    path = tmp_path / "d.parquet"
    df.write_parquet(path)
    t = table(inspect_file(path), "data")
    assert t.row_count + t.empty_row_count == df.height
    assert t.empty_row_count == 1 and t.duplicate_row_count == 2


def test_parquet_invalid(tmp_path: Path) -> None:
    path = write_text(tmp_path / "bad.parquet", "nope")
    with pytest.raises(ValidationFailed) as ei:
        inspect_file(path)
    assert ei.value.code == "invalid_file"
