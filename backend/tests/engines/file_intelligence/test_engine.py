"""Dispatcher-level tests: errors, size guard, cancellation, progress, read-only, smoke."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import openpyxl
import polars as pl
import pytest

from app.core.errors import ValidationFailed
from app.engines.file_intelligence import inspect_file

from .helpers import assert_invariants, sha256, write_bytes, write_text

REPO_ROOT = Path(__file__).resolve().parents[4]
SAMPLE_DIR = REPO_ROOT / "sample_data"


class Cancelled(Exception):
    pass


def _make_all_formats(d: Path) -> list[Path]:
    paths = []
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["a", "b"])
    for i in range(30):
        ws.append([i, f"=A{i + 2}*2"])
    wb.create_sheet("S2").append(["x"])
    wb.save(d / "w.xlsx")
    paths.append(d / "w.xlsx")
    paths.append(write_text(d / "c.csv", "a;b\n1;2,5\n3;4,5\n"))
    paths.append(write_text(d / "t.tsv", "a\tb\n1\tx\n"))
    paths.append(write_text(d / "j.json", json.dumps([{"a": 1, "n": {"b": 2}}])))
    paths.append(write_text(d / "l.json", '{"a": 1}\n{"a": 2}\n'))
    pl.DataFrame({"a": [1, 2, 3]}).write_parquet(d / "p.parquet")
    paths.append(d / "p.parquet")
    return paths


def test_every_format_is_json_serializable_and_read_only(tmp_path: Path) -> None:
    for path in _make_all_formats(tmp_path):
        before = sha256(path)
        mtime = path.stat().st_mtime_ns
        r = inspect_file(path)
        assert_invariants(r)
        assert sha256(path) == before, path.name
        assert path.stat().st_mtime_ns == mtime
        assert r.sha256 == before
        assert r.size_bytes == path.stat().st_size
        assert r.file_name == path.name
        assert r.elapsed_ms >= 0
        json.dumps(r.model_dump(mode="json"), allow_nan=False)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
        ["w.xlsx", "c.csv", "t.tsv", "j.json", "l.json", "p.parquet"])  # no temp files left


@pytest.mark.parametrize("name", ["legacy.xls", "notes.rtf", "noext"])
def test_unsupported_extension(tmp_path: Path, name: str) -> None:
    path = write_bytes(tmp_path / name, b"whatever")
    with pytest.raises(ValidationFailed) as ei:
        inspect_file(path)
    assert ei.value.code == "unsupported_format"
    if name.endswith(".xls"):
        assert "Legacy .xls" in ei.value.message and "planned separately" in ei.value.message


def test_file_too_large(tmp_path: Path) -> None:
    path = write_text(tmp_path / "big.csv", "a\n" + "1\n" * 100)
    with pytest.raises(ValidationFailed) as ei:
        inspect_file(path, max_bytes=50)
    assert ei.value.code == "file_too_large"
    assert inspect_file(path, max_bytes=path.stat().st_size).tables[0].row_count == 100


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ValidationFailed) as ei:
        inspect_file(tmp_path / "gone.csv")
    assert ei.value.code == "file_not_found"


def test_cancel_check_propagates_immediately(tmp_path: Path) -> None:
    calls = []

    def cancel() -> None:
        calls.append(1)
        raise Cancelled()

    for path in _make_all_formats(tmp_path):
        calls.clear()
        with pytest.raises(Cancelled):
            inspect_file(path, cancel_check=cancel)
        assert len(calls) == 1


@pytest.mark.parametrize("fixture_index", range(6))
def test_cancel_check_mid_processing_stops(tmp_path: Path, fixture_index: int) -> None:
    """Count total calls in an uncancelled run, then cancel at each later call."""
    path = _make_all_formats(tmp_path)[fixture_index]
    total = 0

    def counting() -> None:
        nonlocal total
        total += 1

    inspect_file(path, cancel_check=counting)
    assert total >= 3, f"{path.name}: cancel_check called only {total} times"
    for stop_at in range(2, total + 1):
        n = 0

        def cancel_at() -> None:
            nonlocal n
            n += 1
            if n == stop_at:
                raise Cancelled()

        with pytest.raises(Cancelled):
            inspect_file(path, cancel_check=cancel_at)
        assert n == stop_at  # nothing called cancel_check after it raised


def test_progress_reports_fractions(tmp_path: Path) -> None:
    for path in _make_all_formats(tmp_path):
        events: list[tuple[float | None, str | None]] = []
        inspect_file(path, progress=lambda f, m: events.append((f, m)))
        fractions = [f for f, _ in events if f is not None]
        assert fractions and all(0.0 <= f <= 1.0 for f in fractions)
        assert fractions == sorted(fractions)
        assert fractions[-1] == 1.0


def test_sha256_matches_hashlib(tmp_path: Path) -> None:
    data = b"a,b\n" + b"1,2\n" * 300_000  # > 1 MiB, several hash chunks
    path = write_bytes(tmp_path / "h.csv", data)
    r = inspect_file(path, preview_rows=0)
    assert r.sha256 == hashlib.sha256(data).hexdigest()
    assert r.tables[0].preview == [] and r.tables[0].preview_truncated
    assert r.tables[0].row_count == 300_000 and r.tables[0].duplicate_row_count == 299_999


@pytest.mark.parametrize("ext", [".csv", ".parquet", ".json", ".xlsx"])
def test_glob_characters_in_file_name(tmp_path: Path, ext: str) -> None:
    """Brackets/asterisks must be treated literally, not as glob patterns."""
    path = tmp_path / f"data[1]*{ext}"
    try:
        path.touch()
    except OSError:  # '*' is invalid on Windows
        path = tmp_path / f"data[1]{ext}"
    if ext == ".csv":
        write_text(path, "a\n1\n2\n")
    elif ext == ".parquet":
        pl.DataFrame({"a": [1, 2]}).write_parquet(path)
    elif ext == ".json":
        write_text(path, '[{"a": 1}, {"a": 2}]')
    else:
        wb = openpyxl.Workbook()
        wb.active.append(["a"])
        wb.active.append([1])
        wb.active.append([2])
        wb.save(path)
    write_text(tmp_path / f"data1{ext}", "decoy")  # would match the glob 'data[1]...'
    r = inspect_file(path)
    assert r.tables[0].row_count == 2


def test_sample_data_smoke() -> None:
    """The committed sample_data files inspect cleanly (only test that uses them)."""
    names = ["workbook.xlsx", "semicolon_decimal_comma.csv", "swedish_cp1252.csv", "records.json",
             "events_lines.json", "shifts.parquet", "duplicates_missing.csv"]
    for path in (SAMPLE_DIR / n for n in names):
        r = inspect_file(path)
        assert_invariants(r)
    wb = inspect_file(SAMPLE_DIR / "workbook.xlsx")
    assert wb.workbook.hidden_sheets == ["Config"]
    assert wb.workbook.formula_cell_count == 30
    sched = next(t for t in wb.tables if t.table_id == "sheet:Schedule")
    assert sched.header_row == 3 and sched.row_count == 30
    assert any(t.kind == "excel_table" for t in wb.tables)
    assert inspect_file(SAMPLE_DIR / "swedish_cp1252.csv").encoding == "cp1252"
    assert inspect_file(SAMPLE_DIR / "semicolon_decimal_comma.csv").delimiter == ";"
    assert inspect_file(SAMPLE_DIR / "events_lines.json").format.value == "ndjson"
    dup = inspect_file(SAMPLE_DIR / "duplicates_missing.csv").tables[0]
    assert (dup.row_count, dup.duplicate_row_count, dup.empty_row_count) == (7, 2, 1)
    # the deviating formula exists as generated (later used by formula-pattern checks)
    book = openpyxl.load_workbook(SAMPLE_DIR / "workbook.xlsx", read_only=True)
    try:
        assert book["Schedule"]["G24"].value == "=SUM(B24:E24)"
        assert book["Schedule"]["G23"].value == "=SUM(B23:F23)"
    finally:
        book.close()
