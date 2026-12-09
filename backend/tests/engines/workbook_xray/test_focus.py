"""Focused cell-level analysis from the stored index: closures, unknown values, inputs, coverage, cancel and resume.
All workbooks are generated synthetic fixtures."""

from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from app.core.errors import ValidationFailed
from app.engines.workbook_xray import focus as F
from app.engines.workbook_xray.engine import analyze_workbook_with_index
from app.engines.workbook_xray.index import XRayIndex
from app.models.xray import XRayFocusRequest


class Stop(Exception):
    pass


def build(tmp_path: Path) -> XRayIndex:
    wb = openpyxl.Workbook()
    inp = wb.active
    inp.title = "Input"
    for r in range(1, 11):
        inp[f"A{r}"] = r                       # 10 constants
    inp["B1"] = "label"                        # 1 text constant
    calc = wb.create_sheet("Calc")
    for r in range(1, 11):
        calc[f"A{r}"] = f"=Input!A{r}*2"       # reads a single constant each
    calc["B1"] = "=SUM(A1:A10)"                # reads a range of 10 formulas
    calc["B2"] = "=SUM(Input!A1:A20)"          # range: 10 constants and 10 empty cells
    out = wb.create_sheet("Out")
    out["A1"] = "=Calc!B1+Calc!B2"
    out["A2"] = "=A1*2"
    side = wb.create_sheet("Side")
    side["A1"] = '=INDIRECT("Input!A1")'       # dynamic: its dependencies are unknown to the index
    side["A2"] = "=A1+1"
    path = tmp_path / "focus.xlsx"
    wb.save(path)                              # openpyxl writes no cached values: every formula is unknown
    _x, idx_bytes = analyze_workbook_with_index(path)
    assert idx_bytes is not None
    return XRayIndex(idx_bytes)


def run(idx, request, done=None, stop_after=None):
    g = F.build_graph(idx)
    resolved, units, mask = F.plan_units(idx, request)
    done = set() if done is None else done
    got = []

    def on_unit(u):
        got.append(u)
        done.add(u.unit_id)
        if stop_after is not None and len(got) >= stop_after:
            raise Stop

    try:
        F.run_units(idx, g, units, request, done, on_unit)
    except Stop:
        pass
    return g, units, mask, done, got


def test_upstream_downstream_unknown_and_inputs_are_exact(tmp_path):
    idx = build(tmp_path)
    g, units, mask, done, got = run(idx, XRayFocusRequest(targets=["Calc"]))
    assert len(units) == 1 and len(got) == 1
    u = got[0]
    assert u.formula_cells == 12 and u.missing_cache_cells == 12
    assert u.upstream_formulas == 0 and u.upstream_by_sheet == {}        # Calc reads only constants upstream
    assert u.downstream_formulas == 2 and u.downstream_by_sheet == {"Out": 2}
    # every Calc cell reads an unknown except the ten A-cells, which read constants only
    assert u.depends_on_unknown_cells == 1 and u.depends_on_unknown_examples == ["Calc!B1"]
    assert u.depends_on_unknown_with_cache == 0       # no formula here has a cached value (openpyxl writes none)
    # direct inputs: Input!A1:A10 (10 constants, read by A1:A10 and by B2's range), Input!A11:A20 (10 empty),
    # Calc!A1:A10 (10 formulas, read by B1)
    assert (u.inputs.constant_cells, u.inputs.empty_cells, u.inputs.formula_cells) == (10, 10, 10)
    assert u.inputs.ranges_read == 2
    out = run(idx, XRayFocusRequest(targets=["Out!A2"]))[4][0]
    assert out.upstream_formulas == 13 and out.upstream_by_sheet == {"Calc": 12, "Out": 1}
    assert out.upstream_missing_cache == 13 and out.downstream_formulas == 0


def test_dynamic_reference_makes_downstream_cells_approximate(tmp_path):
    idx = build(tmp_path)
    g, units, mask, done, got = run(idx, XRayFocusRequest(targets=["Side", "Calc"]))
    cov = F.coverage(idx, g, units, done, mask)
    assert cov.target_formula_cells == 14 and cov.approximate == 2 and cov.analysed == 12 and cov.not_analysed == 0
    side = next(u for u in got if u.sheet == "Side")
    assert side.approximate_cells == 2 and side.upstream_dynamic_examples == ["Side!A1"]
    assert "approximate" in cov.explanation and cov.outside_targets == 2


def test_cancel_keeps_finished_units_and_resume_runs_only_the_rest(tmp_path):
    idx = build(tmp_path)
    req = XRayFocusRequest(targets=["Calc", "Out", "Side"], unit_size=100)
    g, units, mask, done, got = run(idx, req, stop_after=1)
    assert len(units) == 3 and len(got) == 1
    cov = F.coverage(idx, g, units, done, mask)
    assert cov.units_done == 1 and cov.not_analysed == 4 and cov.analysed + cov.approximate == 12
    assert cov.analysed + cov.approximate + cov.not_analysed == cov.target_formula_cells
    first_ids = set(done)
    g2, units2, mask2, done2, got2 = run(idx, req, done=set(done))
    assert {u.unit_id for u in got2} == {u.unit_id for u in units} - first_ids     # nothing recomputed
    cov2 = F.coverage(idx, g2, units2, done2, mask2)
    assert cov2.not_analysed == 0 and cov2.units_done == 3 and cov2.fraction_analysed == 1.0


def test_overlapping_targets_count_each_cell_once_and_units_split(tmp_path):
    idx = build(tmp_path)
    req = XRayFocusRequest(targets=["Calc", "Calc!A1:A10"], unit_size=100)
    g, units, mask, done, got = run(idx, req)
    cov = F.coverage(idx, g, units, done, mask)
    assert cov.target_formula_cells == 12 and sum(u.formula_cells for u in got) == 22
    resolved, units, _m = F.plan_units(idx, XRayFocusRequest(targets=["Calc"], unit_size=100))
    assert resolved == ["Calc!A1:XFC1048576"] and [len(u.positions) for u in units] == [12]
    small = F.plan_units(idx, XRayFocusRequest(targets=["Calc!A1:A10"], unit_size=100))[1]
    assert [u.unit_id for u in small] == ["0:0"]


def test_invalid_target_is_refused(tmp_path):
    idx = build(tmp_path)
    with pytest.raises(ValidationFailed) as e:
        F.resolve_targets(idx, ["Nope"])
    assert e.value.code == "invalid_target"
    with pytest.raises(ValidationFailed):
        F.resolve_targets(idx, ["Calc!ZZZZ1"])
    assert F.resolve_targets(idx, ["'Calc'"])[0][0].startswith("Calc!A1:")


def test_workbook_unknown_summary_counts_cells_with_and_without_cache(tmp_path):
    idx = build(tmp_path)
    g = F.build_graph(idx)
    # every formula lacks a cached value; the ones that read another formula depend on an unknown
    total, cached = F.unknown_summary(idx, g)
    assert cached == 0 and total == 4          # Calc!B1, Out!A1, Out!A2, Side!A2 (INDIRECT reads nothing static)


def test_with_cache_count_is_the_records_possibly_stale_measure(tmp_path):
    """Two measures, two labels: cells that read an unknown value at all, and of those the ones with a cached value
    (possibly stale). Summed over every sheet, the second equals the X-Ray record's value_states.depends_on_unknown."""
    from app.engines.workbook_xray.engine import analyze_workbook_with_index as analyze

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Calc"
    ws["A1"] = "=1+1"                              # will lose its cached value below
    ws["A2"] = "=A1*2"
    ws["A3"] = "=A2+1"
    ws["B1"] = "=5"
    path = tmp_path / "cache.xlsx"
    wb.save(path)
    _set_cached(path, {"A2": "4", "A3": "5", "B1": "5"})   # A1 has no cached value; A2 and A3 have stale-risk ones
    x, idx_bytes = analyze(path)
    idx = XRayIndex(idx_bytes)
    assert x.value_states.missing_cache_total == 1 and x.value_states.depends_on_unknown == 2
    g, units, mask, done, got = run(idx, XRayFocusRequest(targets=["Calc"]))
    u = got[0]
    assert (u.missing_cache_cells, u.depends_on_unknown_cells, u.depends_on_unknown_with_cache) == (1, 2, 2)
    assert F.unknown_summary(idx, g) == (2, 2)


def _set_cached(path: Path, values: dict[str, str]) -> None:
    """Write cached results into the sheet XML (openpyxl stores none), so the fixture has known cached values."""
    import re
    import shutil
    import zipfile

    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                text = data.decode("utf-8")
                for cell, v in values.items():
                    text, n = re.subn(rf'(<c r="{cell}"[^>]*>)(<f>[^<]*</f>)(<v>[^<]*</v>|<v />)?',
                                      rf"\1\2<v>{v}</v>", text)
                    assert n == 1, cell
                data = text.encode("utf-8")
            dst.writestr(item, data)
    shutil.move(tmp, path)
