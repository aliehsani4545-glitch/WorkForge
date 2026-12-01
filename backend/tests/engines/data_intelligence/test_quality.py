"""Data quality report: missingness, duplicates, variants, findings, edge cases."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import openpyxl
import polars as pl
import pytest

from app.core.errors import ValidationFailed
from app.engines.data_intelligence import analyze_quality, normalize_category
from app.engines.datasets import load_table
from app.models.data_quality import DataQualityRequest
from app.models.files import InferredType

from .helpers import analyze, column, finding_ids, table

SAMPLE_DIR = Path(__file__).resolve().parents[4] / "sample_data"


def test_missing_patterns_exact() -> None:
    r = analyze({
        "a": [1, None, None, 4, None, 6],
        "b": ["x", None, "y", None, None, "z"],
        "c": [1.0, 2.0, None, 4.0, None, 6.0],
    })
    assert r.complete_row_count == 2
    patterns = [(p.columns_missing, p.row_count) for p in r.missing_patterns]
    # ties broken by the column list ascending
    assert patterns == [(["a", "b"], 1), (["a", "b", "c"], 1), (["a", "c"], 1), (["b"], 1)]
    assert sum(p.row_count for p in r.missing_patterns) + r.complete_row_count == 6


def test_missing_pattern_ordering_by_count() -> None:
    r = analyze({"a": [None, None, None, 1, 1], "b": [1, 1, None, None, 1]})
    assert [(p.columns_missing, p.row_count) for p in r.missing_patterns] == [
        (["a"], 2), (["a", "b"], 1), (["b"], 1)]


def test_missing_findings_severity() -> None:
    r = analyze({"low": [1] * 99 + [None], "warn": [1] * 90 + [None] * 10,
                 "high": [1] * 50 + [None] * 50}, missing_warn_fraction=0.05, missing_high_fraction=0.3)
    sev = {f.columns[0]: f.severity for f in r.findings if f.category == "missing_values"}
    assert sev == {"warn": "medium", "high": "high"}
    f = next(f for f in r.findings if f.finding_id == "DQ-missing-high")
    assert "50 missing (null) values out of 100 rows (50.0%)" in f.claim
    assert r.thresholds["missing_warn_fraction"] == 0.05
    with pytest.raises(ValidationFailed):
        analyze({"a": [1]}, missing_warn_fraction=0.5, missing_high_fraction=0.2)


def test_duplicates_whole_row_exact() -> None:
    t = load_table(SAMPLE_DIR / "duplicates_missing.csv", "data")
    r = analyze(t)
    d = r.duplicates
    assert d.key_columns == []
    assert d.duplicate_row_count == 2
    assert d.group_count == 2
    assert [(g.row_indices, g.count) for g in d.groups] == [([0, 3], 2), ([2, 5], 2)]
    assert d.groups[1].key == {"id": 3, "name": "Cecilia", "department": "Kassa", "hours": None}
    assert "DQ-duplicates" in finding_ids(r)


def test_duplicates_null_equals_null_and_key_columns() -> None:
    data = {"k": [1, 1, 2, None, None, 1], "v": ["a", "b", "c", None, None, "a"]}
    whole = analyze(data).duplicates
    assert whole.duplicate_row_count == 2  # (1,'a') twice, (None,None) twice
    assert [(g.row_indices, g.count) for g in whole.groups] == [([0, 5], 2), ([3, 4], 2)]
    keyed = analyze(data, duplicate_key_columns=["k"]).duplicates
    assert keyed.key_columns == ["k"]
    assert keyed.duplicate_row_count == 3
    assert [(g.key, g.row_indices, g.count) for g in keyed.groups] == [
        ({"k": 1}, [0, 1, 5], 3), ({"k": None}, [3, 4], 2)]
    r = analyze(data, duplicate_key_columns=["k"])
    assert "DQ-duplicates-key" in finding_ids(r)


def test_unknown_duplicate_key_column() -> None:
    with pytest.raises(ValidationFailed) as exc:
        analyze({"a": [1]}, duplicate_key_columns=["nope"])
    assert exc.value.code == "unknown_column"


def test_category_variants_stockholm() -> None:
    r = analyze({"city": ["Stockholm", "stockholm ", "STOCKHOLM", "Stockholm", "Malmö", "Göteborg",
                          "  göteborg", "Lund", None]})
    groups = {g.normalized: [(v.value, v.count) for v in g.variants] for g in r.category_variants}
    assert groups == {"stockholm": [("Stockholm", 2), ("STOCKHOLM", 1), ("stockholm ", 1)],
                      "göteborg": [("  göteborg", 1), ("Göteborg", 1)]}
    f = next(f for f in r.findings if f.category == "category_inconsistency")
    assert f.finding_id == "DQ-category-city" and f.finding_class == "potential_problem"
    assert normalize_category("  New   York\t") == "new york"
    assert normalize_category("Straße") == normalize_category("STRASSE")


def test_constant_and_all_null_columns() -> None:
    r = analyze({"const": ["A"] * 5, "nulls": [None] * 5, "x": [1, 2, 3, 4, 5]})
    ids = finding_ids(r)
    assert "DQ-constant-const" in ids
    f = next(f for f in r.findings if f.finding_id == "DQ-constant-const")
    assert f.finding_class == "confirmed" and f.severity == "low"
    nulls = column(r, "nulls")
    assert nulls.inferred_type is InferredType.empty
    assert nulls.null_fraction == 1.0 and nulls.distinct_count == 0 and nulls.unique_fraction == 0.0
    assert next(f for f in r.findings if f.finding_id == "DQ-missing-nulls").severity == "high"
    assert "DQ-constant-nulls" not in ids


def test_empty_table() -> None:
    for t in (table(pl.DataFrame()), table(pl.DataFrame({"a": pl.Series([], dtype=pl.Int64)}))):
        r = analyze(t)
        assert r.row_count == 0
        assert r.duplicates.duplicate_row_count == 0
        assert r.missing_patterns == [] and r.complete_row_count == 0
        assert r.findings == []
    r = analyze(table(pl.DataFrame({"a": pl.Series([], dtype=pl.Int64)})))
    # no values -> inferred type 'empty' (File Intelligence rule): no numeric profile/outliers
    assert r.columns[0].inferred_type is InferredType.empty
    assert r.columns[0].numeric is None and r.columns[0].histogram is None
    assert r.outliers == []


def test_top_values_lengths_dates() -> None:
    r = analyze({"s": ["bb", "a", "bb", "ccc", None], "b": [True, False, True, True, None],
                 "d": [date(2026, 1, 3), date(2025, 12, 31), None, date(2026, 2, 1), None]})
    s = column(r, "s")
    assert [(v.value, v.count) for v in s.top_values] == [("bb", 2), ("a", 1), ("ccc", 1)]
    assert (s.min_length, s.max_length) == (1, 3)
    assert [(v.value, v.count) for v in column(r, "b").top_values] == [("true", 3), ("false", 1)]
    d = column(r, "d")
    assert (d.date_min, d.date_max) == ("2025-12-31", "2026-02-01")


def test_high_cardinality_text() -> None:
    r = analyze({"id": [f"emp-{i}" for i in range(30)], "dept": ["A", "B"] * 15})
    assert "DQ-high-cardinality-id" in finding_ids(r)
    assert "DQ-high-cardinality-dept" not in finding_ids(r)


def test_type_mixture_finding_from_loader(tmp_path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws.append(["val"])
    for v in (1, "x", 2.5, "y"):
        ws.append([v])
    path = tmp_path / "m.xlsx"
    wb.save(path)
    r = analyze(load_table(path, "sheet:S"))
    f = next(f for f in r.findings if f.category == "type_mixture")
    assert f.finding_id == "DQ-type-mixture-val"
    assert f.evidence["type_counts"] == {"integer": 1, "string": 2, "float": 1}
    assert column(r, "val").inferred_type is InferredType.mixed


def test_findings_deterministic_and_json_safe() -> None:
    data = {"x": [1.0, 2.0, float("nan"), float("inf"), -float("inf"), 1000.0, None, 3.0],
            "s": ["a", "A", "a", None, "b", "b ", "c", "c"]}
    r1, r2 = analyze(data), analyze(data)
    assert finding_ids(r1) == finding_ids(r2)
    assert [f.model_dump() for f in r1.findings] == [f.model_dump() for f in r2.findings]
    assert column(r1, "x").numeric.non_finite_count == 3


def test_sample_files_analyse_and_serialise() -> None:
    for path in sorted(SAMPLE_DIR.iterdir()):
        if not path.is_file() or path.suffix == ".py":
            continue
        from app.engines.datasets import list_tables
        for tid in list_tables(path):
            analyze(load_table(path, tid))


def test_table_mismatch_and_progress_and_cancel() -> None:
    t = table({"a": [1, 2, 3]})
    with pytest.raises(ValidationFailed) as exc:
        analyze_quality(t, DataQualityRequest(table_id="other"))
    assert exc.value.code == "table_mismatch"
    calls: list[tuple] = []
    analyze_quality(t, DataQualityRequest(table_id="data"), progress=lambda f, m: calls.append((f, m)))
    assert calls[-1] == (1.0, "Done")
    assert all(0 <= f <= 1 for f, _ in calls)

    class Stop(Exception):
        pass

    def cancel() -> None:
        raise Stop

    with pytest.raises(Stop):
        analyze_quality(t, DataQualityRequest(table_id="data"), cancel_check=cancel)


def test_thresholds_recorded() -> None:
    r = analyze({"a": [1.0, 2.0]}, outlier_method="mad")
    for key in ("outlier_method", "outlier_threshold", "histogram_max_bins", "quantile_method",
                "std_ddof", "correlation_min_pairs", "duplicate_null_equality", "mad_constant"):
        assert key in r.thresholds
    assert r.thresholds["outlier_threshold"] == 3.5
