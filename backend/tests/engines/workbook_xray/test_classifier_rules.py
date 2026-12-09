"""Structural rules that explain a formula deviation (Workbook X-Ray anomaly classifier).

Each rule is checked with a synthetic workbook that has the pattern, and with a near miss in which a real copy error
must keep its class. All workbooks are generated here; none comes from a user.
"""

from __future__ import annotations

from pathlib import Path

import openpyxl

from app.engines.workbook_xray import analyze_workbook


def save(tmp_path: Path, build, name: str = "book.xlsx") -> Path:
    wb = openpyxl.Workbook()
    build(wb)
    path = tmp_path / name
    wb.save(path)
    return path


def findings(x, sheet: str | None = None) -> dict[str, list]:
    out: dict[str, list] = {}
    for f in list(x.inconsistencies) + list(x.run_breaks):
        if sheet is None or f.sheet == sheet:
            out.setdefault(f.cell, []).append(f)
    return out


def classes(x, cell: str, sheet: str | None = None) -> set[str]:
    return {f.anomaly_class for f in findings(x, sheet).get(cell, [])}


def signals(x, cell: str, sheet: str | None = None) -> set[str]:
    return {s for f in findings(x, sheet).get(cell, []) for s in f.signals}


# ---------------------------------------------------------------- A: the run reads the cell through a fixed reference
def test_header_read_by_its_own_column_run_is_intentional(tmp_path):
    def build(wb):
        cfg = wb.active
        cfg.title = "Config"
        for c, name in enumerate(["Ann", "Bo", "Cy", "Di"], start=2):
            cfg.cell(row=3, column=c, value=name)
        src = wb.create_sheet("Src")
        grid = wb.create_sheet("Grid")
        grid["B1"] = "=1"          # a formula above the header makes the header an interior cell
        grid["C1"] = "=1"
        for c, letter in ((2, "B"), (3, "C")):
            grid.cell(row=2, column=c, value=f'=IF(Config!{letter}$3="","",Config!{letter}$3)')
            for r in range(3, 30):
                src.cell(row=r, column=c, value=r)
                grid.cell(row=r, column=c, value=f'=IF({letter}$2="","",Src!{letter}{r})')
    x = analyze_workbook(save(tmp_path, build))
    assert classes(x, "B2", "Grid") == {"likely_intentional"} and "anchor_of_run" in signals(x, "B2", "Grid")


def test_a_cell_not_read_by_its_run_keeps_its_class(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(1, 21):
            ws[f"A{r}"], ws[f"B{r}"] = r, r * 2
            ws[f"C{r}"] = f"=A{r}+B{r}" if r != 10 else "=A11+B10"     # a broken copy, read by nobody
    x = analyze_workbook(save(tmp_path, build))
    assert classes(x, "C10") == {"high"} and "anchor_of_run" not in signals(x, "C10")


# ---------------------------------------------------------------- B: a label formula at the start of a run
def test_label_formula_heading_a_run_is_intentional(tmp_path):
    def build(wb):
        ws = wb.active
        ws["B1"] = "Group"
        ws["D2"] = '=IF($B$1="","Total","Total for "&$B$1)'
        ws["E2"] = '="Average per day"'
        for r in range(3, 15):
            ws[f"A{r}"], ws[f"B{r}"], ws[f"C{r}"] = r, r + 1, r + 2
            ws[f"D{r}"] = f"=IF(B{r}=0,NA(),A{r}/B{r})"
            ws[f"E{r}"] = f"=ROUND(C{r}/2,1)"
    x = analyze_workbook(save(tmp_path, build))
    for cell in ("D2", "E2"):
        assert classes(x, cell) == {"likely_intentional"} and "label_formula" in signals(x, cell), cell


def test_text_formula_inside_a_run_is_not_treated_as_a_label(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(1, 15):
            ws[f"A{r}"] = r
            ws[f"B{r}"] = f"=A{r}*2" if r != 7 else '="n/a"'
    x = analyze_workbook(save(tmp_path, build))
    assert classes(x, "B7") and "likely_intentional" not in classes(x, "B7")
    assert "label_formula" not in signals(x, "B7")


# ---------------------------------------------------------------- C: overall total of what the run splits by category
def test_overall_total_after_category_sums_is_intentional(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(2, 42):
            ws[f"A{r}"], ws[f"B{r}"] = ["x", "y", "z", "w"][r % 4], r
        for i, cat in enumerate(["x", "y", "z", "w"], start=50):
            ws[f"D{i}"] = cat
            ws[f"E{i}"] = f"=SUMIFS($B$2:$B$41,$A$2:$A$41,$D{i})"
        ws["E54"] = "=SUM($B$2:$B$41)"
    x = analyze_workbook(save(tmp_path, build))
    assert classes(x, "E54") == {"likely_intentional"} and "category_total" in signals(x, "E54")


def test_total_over_a_different_range_keeps_its_class(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(2, 42):
            ws[f"A{r}"], ws[f"B{r}"], ws[f"C{r}"] = ["x", "y", "z", "w"][r % 4], r, r * 3
        for i, cat in enumerate(["x", "y", "z", "w"], start=50):
            ws[f"D{i}"] = cat
            ws[f"E{i}"] = f"=SUMIFS($B$2:$B$41,$A$2:$A$41,$D{i})"
        ws["E54"] = "=SUM($C$2:$C$41)"      # totals another column than the categories split
    x = analyze_workbook(save(tmp_path, build))
    assert classes(x, "E54") and "category_total" not in signals(x, "E54")
    assert "likely_intentional" not in classes(x, "E54")


# ---------------------------------------------------------------- D: totals row where a column keeps its own formula
def test_ratio_column_in_a_totals_row_is_intentional(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(2, 6):
            ws[f"A{r}"], ws[f"B{r}"] = r * 10, r
            ws[f"C{r}"] = f'=IF(B{r}=0,"",A{r}/B{r})'
            ws[f"D{r}"] = r * 5
        ws["A6"], ws["B6"] = "=SUM(A2:A5)", "=SUM(B2:B5)"
        ws["C6"] = '=IF(B6=0,"",A6/B6)'     # a ratio of the totals, not a sum of ratios
        ws["D6"], ws["E6"] = "=SUM(D2:D5)", "=SUM(E2:E5)"
    x = analyze_workbook(save(tmp_path, build))
    assert classes(x, "C6") == {"likely_intentional"} and "totals_line_own_formula" in signals(x, "C6")


# ---------------------------------------------------------------- E: transposed layout counts as a consistent run
def test_transposed_reference_column_is_a_consistent_run(tmp_path):
    def build(wb):
        days = wb.active
        days.title = "Days"
        for c in range(2, 30):
            for r in range(2, 40):
                days.cell(row=r, column=c, value="On" if (r + c) % 5 == 0 else "Off")
        extra = wb.create_sheet("Extra")
        out = wb.create_sheet("Out")
        for i, r in enumerate(range(2, 22)):
            for c in range(2, 6):
                extra.cell(row=r, column=c, value=r * c)
            out[f"A{r}"] = f"Person {i}"
            out[f"B{r}"] = f"=Extra!B{r}"
            out[f"C{r}"] = f"=Extra!C{r}"
            out[f"D{r}"] = f"=Extra!D{r}"
            col = openpyxl.utils.get_column_letter(2 + i)       # row i counts the column of person i
            out[f"E{r}"] = f'=COUNTIF(Days!${col}$2:${col}$39,"On")'
            out[f"F{r}"] = f"=Extra!E{r}"
    x = analyze_workbook(save(tmp_path, build))
    f = findings(x, "Out")
    e_cells = [c for c in f if c.startswith("E")]
    assert e_cells, "the row comparison flags column E"
    for cell in e_cells:
        assert classes(x, cell, "Out") == {"likely_intentional"}, cell
        assert any(s.startswith("transposed_run:") for s in signals(x, cell, "Out")), cell


def test_a_broken_step_in_a_transposed_column_is_not_hidden(tmp_path):
    from app.engines.workbook_xray.anomalies import transposed_run

    norm = 'COUNTIF(DAYS!R2C{c}:R39C{c},"On")'
    cells = {(r, 5): (norm.format(c=r), "") for r in range(2, 12)}
    assert transposed_run(cells, 6, 5, "row") == 10
    cells[(7, 5)] = (norm.format(c=99), "")           # one row reads the wrong column
    assert transposed_run(cells, 6, 5, "row") == 5    # rows 2..6 only


# ---------------------------------------------------------------- F: a shift that skips an empty source cell
def test_reference_skipping_an_empty_source_column_is_intentional(tmp_path):
    def build(wb):
        src = wb.active
        src.title = "Src"
        for r in range(2, 8):
            for c in (2, 3, 6, 7):            # columns D and E are empty
                src.cell(row=r, column=c, value=r * c)
        view = wb.create_sheet("View")
        for r in range(10, 16):
            sr = r - 8
            view[f"A{r}"] = f"=Src!A{sr}"
            view[f"B{r}"] = f"=Src!B{sr}"
            view[f"C{r}"] = f"=Src!C{sr}"
            view[f"D{r}"] = f"=Src!F{sr}"      # the pattern would read Src!D (empty)
            view[f"E{r}"] = f"=Src!G{sr}"
    x = analyze_workbook(save(tmp_path, build))
    hits = [fs for cell, fs in findings(x, "View").items() if cell.startswith("D")]
    assert hits
    for fs in hits:
        assert {f.anomaly_class for f in fs} == {"likely_intentional"}
        assert any("skips_empty_cell" in f.signals for f in fs)


def test_shift_onto_a_filled_cell_keeps_its_class(tmp_path):
    def build(wb):
        src = wb.active
        src.title = "Src"
        for r in range(2, 8):
            for c in range(1, 8):              # every column filled: the shift reads the wrong value
                src.cell(row=r, column=c, value=r * c)
        view = wb.create_sheet("View")
        for r in range(10, 16):
            sr = r - 8
            for col, scol in zip("ABCDE", "ABCFG"):
                view[f"{col}{r}"] = f"=Src!{scol}{sr}"
    x = analyze_workbook(save(tmp_path, build))
    hits = [fs for cell, fs in findings(x, "View").items() if cell.startswith("D")]
    assert hits
    for fs in hits:
        assert not any("skips_empty_cell" in f.signals for f in fs)
        assert "likely_intentional" not in {f.anomaly_class for f in fs}


# ---------------------------------------------------------------- G: an empty gap where the inputs are absent
def test_empty_gap_without_typed_inputs_is_intentional(tmp_path):
    def build(wb):
        ws = wb.active
        for r in (15, 16, 18, 19):
            ws[f"L{r}"], ws[f"N{r}"] = 2, 2
            ws[f"O{r}"] = f'=IF(L{r}=N{r},"","Changed")'
        ws["L17"] = "=5-L15-L16"               # computed, no default to compare: no change marker
    x = analyze_workbook(save(tmp_path, build))
    f = [b for b in x.run_breaks if b.cell == "O17"]
    assert f and f[0].anomaly_class == "likely_intentional" and "inputs_absent" in f[0].signals


def test_empty_gap_with_typed_inputs_stays_low(tmp_path):
    def build(wb):
        ws = wb.active
        for r in range(15, 20):
            ws[f"L{r}"], ws[f"N{r}"] = 2, 2
            if r != 17:
                ws[f"O{r}"] = f'=IF(L{r}=N{r},"","Changed")'
    x = analyze_workbook(save(tmp_path, build))
    f = [b for b in x.run_breaks if b.cell == "O17"]
    assert f and f[0].anomaly_class == "low" and "inputs_absent" not in f[0].signals


def test_single_cell_reading_past_an_empty_source_keeps_its_class(tmp_path):
    """One cell whose intended source row is still empty and that reads the next row instead: a broken copy, even
    though the pattern's target is empty."""
    def build(wb):
        src = wb.active
        src.title = "Src"
        for r in range(2, 22):
            if r != 11:                        # row 11 of the source has no data yet
                src[f"A{r}"] = r
        view = wb.create_sheet("View")
        for r in range(2, 22):
            view[f"B{r}"] = f"=Src!A{r}*2" if r != 11 else "=Src!A12*2"
    x = analyze_workbook(save(tmp_path, build))
    assert classes(x, "B11", "View") == {"high"} and "skips_empty_cell" not in signals(x, "B11", "View")
