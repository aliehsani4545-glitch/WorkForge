"""Side builders: dataset sides from the Data Intelligence drift engine (temporal columns, keys)."""

from __future__ import annotations

from app.engines.comparison import dataset_sides
from app.engines.data_intelligence import compare_datasets
from app.engines.data_intelligence.drift import TEMPORAL
from app.engines.datasets import load_table


def test_temporal_columns_report_only_counts(tmp_path):
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    a.write_text("Day,Hours\n2026-01-01,10\n2026-01-02,20\n", encoding="utf-8")
    b.write_text("Day,Hours\n2026-02-01,30\n2026-02-02,40\n2026-02-03,50\n", encoding="utf-8")
    ta, tb = load_table(a, "data"), load_table(b, "data")
    assert ta.column_types["Day"] in TEMPORAL
    dc = compare_datasets(ta, tb)
    temporal = {n for t in (ta, tb) for n, typ in t.column_types.items() if typ in TEMPORAL}
    ref = {"file_id": "pfl_a", "table_id": "data", "file_name": "a.csv", "sha256": "1" * 64}
    sides = dataset_sides(dc, "1.0", ref, ref | {"file_id": "pfl_b", "sha256": "2" * 64}, temporal)
    keys = {mm.key: mm.value for mm in sides[1].metrics}
    assert keys["Day.count"] == 3 and "Day.mean" not in keys and "Day.min" not in keys
    assert keys["Hours.mean"] == 40.0 and keys["dataset.rows"] == 3
