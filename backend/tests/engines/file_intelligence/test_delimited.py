"""CSV / TSV inspection tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.engines.file_intelligence import inspect_file
from app.engines.file_intelligence.delimited import repair_header, sniff_delimiter

from .helpers import assert_invariants, codes, column, diag, table, write_bytes, write_text


def test_semicolon_and_decimal_comma(tmp_path: Path) -> None:
    text = "Namn;Timmar;Antal\r\nAnna;7,5;3\r\nBo;8,0;4\r\nCia;1 234,25;5\r\n"
    r = inspect_file(write_text(tmp_path / "se.csv", text))
    assert_invariants(r)
    assert r.format.value == "csv" and r.delimiter == ";" and r.encoding == "utf-8"
    t = table(r, "data")
    assert t.header_row == 1 and t.detection == "heuristic" and t.kind == "dataset"
    timmar = column(t, "Timmar")
    assert timmar.inferred_type.value == "string"  # not silently converted
    assert column(t, "Antal").inferred_type.value == "integer"
    d = diag(r, "decimal_comma_suspected")
    assert d.location["column"] == "Timmar" and d.level.value == "warning"
    assert [x.location["column"] for x in r.diagnostics if x.code == "decimal_comma_suspected"] == ["Timmar"]
    assert t.preview[0] == ["Anna", "7,5", 3]


def test_cp1252_encoding_fallback(tmp_path: Path) -> None:
    text = "Namn,Ort\r\nÅsa Öberg,Göteborg\r\nMärta,Västerås\r\n"
    r = inspect_file(write_text(tmp_path / "w.csv", text, encoding="cp1252"))
    assert_invariants(r)
    assert r.encoding == "cp1252"
    assert diag(r, "encoding_fallback").level.value == "warning"
    t = table(r, "data")
    assert t.preview == [["Åsa Öberg", "Göteborg"], ["Märta", "Västerås"]]


def test_latin1_last_resort(tmp_path: Path) -> None:
    # 0x81 is undefined in cp1252, so only latin-1 can decode it
    path = write_bytes(tmp_path / "l.csv", b"a,b\nx\x81,1\n")
    r = inspect_file(path)
    assert r.encoding == "latin-1" and "encoding_fallback" in codes(r)


def test_utf8_bom(tmp_path: Path) -> None:
    path = write_bytes(tmp_path / "bom.csv", b"\xef\xbb\xbfid,name\n1,x\n")
    r = inspect_file(path)
    assert r.encoding == "utf-8-sig" and "encoding_fallback" not in codes(r)
    assert [c.name for c in table(r, "data").columns] == ["id", "name"]


def test_tsv(tmp_path: Path) -> None:
    r = inspect_file(write_text(tmp_path / "t.tsv", "a\tb\n1\t2.5\n3\t\n"))
    assert_invariants(r)
    assert r.format.value == "tsv" and r.delimiter == "\t"
    t = table(r, "data")
    assert column(t, "b").inferred_type.value == "float" and column(t, "b").null_count == 1


def test_duplicates_and_missing_exact(tmp_path: Path) -> None:
    rows = [
        ["1", "Anna", "Lager", "8"],
        ["2", "Bo", "", "6"],
        ["3", "Cia", "Kassa", ""],
        ["1", "Anna", "Lager", "8"],
        ["4", "", "Kontor", "7"],
        ["", "", "", ""],
        ["3", "Cia", "Kassa", ""],
        ["5", "Dan", "Lager", "8"],
    ]
    text = "id,name,dept,hours\n" + "\n".join(",".join(r) for r in rows) + "\n"
    r = inspect_file(write_text(tmp_path / "d.csv", text))
    assert_invariants(r)
    t = table(r, "data")
    body = [tuple(r) for r in rows if any(r)]
    assert t.empty_row_count == len(rows) - len(body) == 1
    assert t.row_count == len(body) == 7
    assert t.duplicate_row_count == len(body) - len(set(body)) == 2
    for i, name in enumerate(["id", "name", "dept", "hours"]):
        assert column(t, name).null_count == sum(1 for b in body if b[i] == "")
        assert column(t, name).distinct_count == len({b[i] for b in body if b[i] != ""})


def test_quoted_empty_and_blank_lines_are_null(tmp_path: Path) -> None:
    r = inspect_file(write_text(tmp_path / "q.csv", 'a\n1\n""\n\n3\n'))
    t = table(r, "data")
    assert t.row_count == 2 and t.empty_row_count == 2


def test_header_repaired(tmp_path: Path) -> None:
    r = inspect_file(write_text(tmp_path / "h.csv", "a,a,,b\n1,2,3,4\n"))
    assert_invariants(r)
    assert [c.name for c in table(r, "data").columns] == ["a", "a (2)", "Column 3", "b"]
    d = diag(r, "header_repaired")
    assert d.location["original"] == ["a", "a", "", "b"]


def test_schema_inference_fallback(tmp_path: Path) -> None:
    lines = ["n"] + [str(i) for i in range(10_050)] + ["not-a-number"]
    r = inspect_file(write_text(tmp_path / "s.csv", "\n".join(lines) + "\n"), preview_rows=5)
    assert_invariants(r, preview_rows=5)
    assert diag(r, "schema_inference_failed").level.value == "warning"
    c = column(table(r, "data"), "n")
    assert c.inferred_type.value == "string" and c.non_null_count == 10_051
    assert c.distinct_count == 10_051


def test_ragged_lines(tmp_path: Path) -> None:
    r = inspect_file(write_text(tmp_path / "r.csv", "a,b\n1,2\n3,4,5\n"))
    assert "ragged_lines" in codes(r)
    assert table(r, "data").row_count == 2


def test_dates_inferred(tmp_path: Path) -> None:
    r = inspect_file(write_text(tmp_path / "dt.csv", "d,ts\n2025-01-02,2025-01-02 10:00:00\n"))
    t = table(r, "data")
    assert column(t, "d").inferred_type.value == "date"
    assert column(t, "ts").inferred_type.value == "datetime"
    assert t.preview == [["2025-01-02", "2025-01-02T10:00:00"]]


def test_empty_csv(tmp_path: Path) -> None:
    r = inspect_file(write_bytes(tmp_path / "e.csv", b""))
    assert_invariants(r)
    t = table(r, "data")
    assert t.row_count == 0 and t.columns == []


@pytest.mark.parametrize("sample,expected", [
    ("a;b\n1;2\n3;4\n", ";"),
    ("a|b\n1|2\n3|4\n", "|"),
    ("a\tb\n1\t2\n", "\t"),
    ("a,b\n1,2\n", ","),
    ("", None),
])
def test_sniff_delimiter(sample: str, expected: str | None) -> None:
    assert sniff_delimiter(sample) == expected


def test_single_column_falls_back_to_comma(tmp_path: Path) -> None:
    r = inspect_file(write_text(tmp_path / "one.csv", "name\nanna\nbo\n"))
    assert r.delimiter == ","
    assert table(r, "data").row_count == 2


def test_repair_header() -> None:
    assert repair_header(["x", " ", "x", "x"]) == ["x", "Column 2", "x (2)", "x (3)"]
