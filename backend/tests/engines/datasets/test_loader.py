"""Dataset loader: agreement with File Intelligence, Excel cached values, typing."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import openpyxl
import polars as pl
import pytest

from app.core.errors import NotFoundError, ValidationFailed
from app.engines.datasets import LoadedTable, list_tables, load_table
from app.engines.file_intelligence import inspect_file
from app.models.files import InferredType
from tests.engines.file_intelligence.helpers import inject_cached_values

SAMPLE_DIR = Path(__file__).resolve().parents[4] / "sample_data"
SAMPLES = sorted(p for p in SAMPLE_DIR.iterdir() if p.suffix.lower() in
                 (".csv", ".tsv", ".json", ".parquet", ".xlsx", ".xlsm"))


def codes(t: LoadedTable) -> list[str]:
    return [d.code for d in t.diagnostics]


def test_samples_present() -> None:
    assert len(SAMPLES) >= 7


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: p.name)
def test_loader_agrees_with_inspect_file(path: Path) -> None:
    inspection = inspect_file(path)
    assert list_tables(path) == [t.table_id for t in inspection.tables]
    for t in inspection.tables:
        loaded = load_table(path, t.table_id)
        assert loaded.table_id == t.table_id
        assert loaded.source_format == inspection.format.value
        assert loaded.df.height == t.row_count, t.table_id
        assert loaded.df.columns == [c.name for c in t.columns], t.table_id
        assert [loaded.column_types[c.name] for c in t.columns] == [c.inferred_type for c in t.columns]
        assert loaded.value_source == t.value_source
        assert loaded.header_row == t.header_row
        if inspection.format.value in ("xlsx", "xlsm"):
            assert loaded.range == t.range
        # null counts agree too (same null definition)
        for c in t.columns:
            assert loaded.df.get_column(c.name).null_count() == c.null_count, (t.table_id, c.name)


def test_sample_workbook_schedule_uses_header_row_and_formula_cells() -> None:
    t = load_table(SAMPLE_DIR / "workbook.xlsx", "sheet:Schedule")
    assert t.header_row == 3
    assert t.df.columns == ["Employee", "Mon", "Tue", "Wed", "Thu", "Fri", "Total"]
    assert t.df.height == 30
    # openpyxl-written formulas have no cached values -> null, never recalculated
    assert t.df.get_column("Total").null_count() == 30
    assert t.value_source == "mixed"
    assert {"formula_values_cached", "formula_values_missing", "rows_above_header"} <= set(codes(t))


def test_csv_empty_row_dropped_and_typed() -> None:
    t = load_table(SAMPLE_DIR / "duplicates_missing.csv", "data")
    assert t.df.height == 7
    assert "empty_rows_dropped" in codes(t)
    assert t.column_types["id"] is InferredType.integer
    assert t.df.get_column("id").to_list() == [1, 2, 3, 1, 4, 3, 5]


def test_unknown_table_id() -> None:
    with pytest.raises(NotFoundError) as exc:
        load_table(SAMPLE_DIR / "workbook.xlsx", "sheet:Nope")
    assert exc.value.code == "table_not_found"
    with pytest.raises(NotFoundError) as exc:
        load_table(SAMPLE_DIR / "records.json", "sheet:Data")
    assert exc.value.code == "table_not_found"


def test_unsupported_and_missing_files(tmp_path: Path) -> None:
    with pytest.raises(ValidationFailed) as exc:
        load_table(tmp_path / "x.rtf", "data")
    assert exc.value.code == "unsupported_format"
    with pytest.raises(ValidationFailed) as exc:
        load_table(tmp_path / "missing.csv", "data")
    assert exc.value.code == "file_not_found"


def _save(wb: openpyxl.Workbook, path: Path) -> Path:
    wb.save(path)
    return path


def test_excel_cached_values_are_used_not_recalculated(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet"
    ws.append(["n", "double"])
    ws.append([2, "=A2*2"])
    ws.append([3, "=A3*2"])
    ws.append([5, "=A4*2"])
    path = _save(wb, tmp_path / "cached.xlsx")
    # deliberately WRONG cached value for A3*2 (99): the loader must report what Excel stored
    inject_cached_values(path, "xl/worksheets/sheet1.xml", {"A2*2": "4", "A3*2": "99"})
    t = load_table(path, "sheet:Sheet")
    assert t.df.get_column("double").to_list() == [4, 99, None]
    assert t.column_types["double"] is InferredType.integer
    assert t.value_source == "mixed"
    assert "formula_values_missing" in codes(t)


def test_excel_value_source_cached_only(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet"
    ws["A1"] = "=1"
    ws["A2"] = "=2"
    path = _save(wb, tmp_path / "f.xlsx")
    inject_cached_values(path, "xl/worksheets/sheet1.xml", {"1": "1", "2": "2"})
    t = load_table(path, "sheet:Sheet")
    assert t.value_source == "excel_cached"
    assert t.df.columns == ["Column A"]
    assert t.df.get_column("Column A").to_list() == [1, 2]


def test_excel_mixed_column_kept_as_text(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws.append(["id", "val", "flag", "when"])
    ws.append([1, 10, True, date(2026, 1, 1)])
    ws.append([2, "n/a", 1, date(2026, 1, 2)])
    ws.append([3, 12.5, False, None])
    path = _save(wb, tmp_path / "m.xlsx")
    t = load_table(path, "sheet:S")
    assert t.column_types == {"id": InferredType.integer, "val": InferredType.mixed,
                              "flag": InferredType.mixed, "when": InferredType.datetime}  # openpyxl reads dates as datetimes
    assert t.df.schema["val"] == pl.String
    assert t.df.get_column("val").to_list() == ["10", "n/a", "12.5"]  # nothing silently nulled
    assert t.df.get_column("flag").to_list() == ["True", "1", "False"]  # bool and int not merged
    assert t.df.schema["when"] == pl.Datetime("us")
    mixed = [d for d in t.diagnostics if d.code == "mixed_types"]
    assert {d.location["column"] for d in mixed} == {"val", "flag"}
    assert mixed[0].location["type_counts"] == {"integer": 1, "string": 1, "float": 1}


def test_excel_declared_table(tmp_path: Path) -> None:
    t = load_table(SAMPLE_DIR / "workbook.xlsx", "table:Staff!StaffTable")
    assert t.df.columns == ["ID", "Name", "Department", "Start date", "Hourly rate"]
    assert t.df.height == 10
    assert t.column_types["Hourly rate"] is InferredType.float
    assert t.range == "A1:E11"


def test_json_mixed_types_and_flattening(tmp_path: Path) -> None:
    path = tmp_path / "r.json"
    path.write_text(json.dumps([{"a": 1, "b": {"c": "x"}}, {"a": "two", "b": {"c": None}}, {}]),
                    encoding="utf-8")
    t = load_table(path, "data")
    assert t.df.columns == ["a", "b.c"]
    assert t.df.height == 2  # the empty record is an empty row, dropped like File Intelligence
    assert t.column_types["a"] is InferredType.mixed
    assert t.df.get_column("a").to_list() == ["1", "two"]
    assert "empty_rows_dropped" in codes(t)


def test_max_rows_truncates_after_boundaries() -> None:
    t = load_table(SAMPLE_DIR / "shifts.parquet", "data", max_rows=5)
    assert t.df.height == 5
    assert t.truncated
    assert "rows_truncated" in codes(t)
    with pytest.raises(ValidationFailed):
        load_table(SAMPLE_DIR / "shifts.parquet", "data", max_rows=-1)


def test_cancel_check_propagates() -> None:
    class Stop(Exception):
        pass

    def cancel() -> None:
        raise Stop

    with pytest.raises(Stop):
        load_table(SAMPLE_DIR / "records.json", "data", cancel_check=cancel)


def test_from_frame_derives_types() -> None:
    t = LoadedTable.from_frame(pl.DataFrame({"a": [1, 2], "b": [None, None], "c": ["x", None]}))
    assert t.column_types == {"a": InferredType.integer, "b": InferredType.empty,
                              "c": InferredType.string}


def test_empty_sheet(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    wb.active.title = "Blank"
    path = _save(wb, tmp_path / "blank.xlsx")
    t = load_table(path, "sheet:Blank")
    assert t.df.height == 0 and t.df.width == 0


def test_parquet_complex_and_categorical_columns(tmp_path: Path) -> None:
    from app.engines.data_intelligence import analyze_quality
    from app.models.data_quality import DataQualityRequest

    path = tmp_path / "c.parquet"
    pl.DataFrame({
        "l": [[1, 2], None, [3]],
        "st": [{"a": 1, "b": "x"}, {"a": 2, "b": None}, None],
        "bin": [b"ab", None, b"c"],
        "cat": pl.Series(["Oslo", "oslo ", "Bergen"], dtype=pl.Categorical),
    }).write_parquet(path)
    t = load_table(path, "data")
    ins = inspect_file(path).tables[0]
    assert t.df.columns == [c.name for c in ins.columns] and t.df.height == ins.row_count
    assert [t.column_types[c.name] for c in ins.columns] == [c.inferred_type for c in ins.columns]
    assert t.df.get_column("l").to_list() == ["[1, 2]", None, "[3]"]
    assert t.df.get_column("st").to_list()[0] == '{"a": 1, "b": "x"}'
    assert t.df.schema["cat"] == pl.String
    r = analyze_quality(t, DataQualityRequest(table_id="data"))
    assert [g.normalized for g in r.category_variants if g.column == "cat"] == ["oslo"]
    json.dumps(r.model_dump(mode="json"), allow_nan=False)
