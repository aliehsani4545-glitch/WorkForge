"""Schedule import: detection on varied synthetic layouts, and refusal of unconfirmed or stale imports.

All fixtures are synthetic. The original file's hash must never change.
"""

from __future__ import annotations

import datetime as dt
import zipfile
from pathlib import Path

import openpyxl
import pytest

from app.engines.file_intelligence.hashing import sha256_file
from app.engines.schedule_import import ImportRefused, build_problem, propose
from app.engines.schedule_import.values import parse_time_range, suggest
from app.models.schedule_import import (GridCandidate, PersonDecision, ScheduleImportProposal,
                                        ScheduleImportRequest, ValueDecision)
from app.models.scheduling import ShiftType

START = dt.date(2026, 1, 5)  # a Monday
PEOPLE = ["Alva", "Bror", "Cilla", "Dino"]
CODES = ["07-15:30", "13:30-22", "Semester", "Ledig"]


def _code(p: int, d: int) -> str | None:
    if p == 3 and d % 5 == 4:
        return None  # empty cells
    return CODES[(p + d) % len(CODES)]


def _weekdays(n: int) -> list[dt.date]:
    out, d = [], START
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def days_rows_book(path: Path) -> Path:
    """Days as rows (weekdays only), title rows, a weekday-name column, a notes column, people as columns."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Dagschema"
    ws["A1"] = "Schema vår"
    ws.cell(4, 2, "Datum")
    ws.cell(4, 3, "Dag")
    for k, name in enumerate(PEOPLE):
        ws.cell(4, 4 + k, name)
    ws.cell(4, 9, "Anteckning")
    names = ["Måndag", "Tisdag", "Onsdag", "Torsdag", "Fredag"]
    for i, day in enumerate(_weekdays(40)):
        r = 5 + i
        ws.cell(r, 2, day)
        ws.cell(r, 3, names[day.weekday()])
        for k in range(len(PEOPLE)):
            v = _code(k, i)
            if v is not None:
                ws.cell(r, 4 + k, v)
        if i % 9 == 0:
            ws.cell(r, 9, f"Möte om rutiner nummer {i} i konferensrummet")
    ws2 = wb.create_sheet("Inställningar")
    ws2["A1"] = "Namn"
    for k, name in enumerate(PEOPLE):
        ws2.cell(2 + k, 1, name)
    wb.save(path)
    return path


def people_rows_book(path: Path, day_numbers: bool = False) -> Path:
    """People as rows, days as columns; dates, or day numbers 1..N under a merged month heading."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Januari"
    ws["C1"] = "Januari 2026"
    ws.merge_cells("C1:J1")
    ws.cell(3, 1, "Namn")
    for d in range(28):
        ws.cell(3, 3 + d, d + 1 if day_numbers else dt.date(2026, 1, 1) + dt.timedelta(days=d))
    for k, name in enumerate(PEOPLE + ["Summa"]):
        r = 4 + k
        ws.cell(r, 1, name)
        for d in range(28):
            if name == "Summa":
                ws.cell(r, 3 + d, 3)
            else:
                v = _code(k, d)
                if v is not None:
                    ws.cell(r, 3 + d, v)
    wb.save(path)
    return path


def long_list_book(path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Pass"
    ws.append(["Datum", "Medarbetare", "Pass", "Kommentar"])
    for d in range(21):
        for k, name in enumerate(PEOPLE):
            v = _code(k, d)
            ws.append([dt.date(2026, 2, 2) + dt.timedelta(days=d), name, v, None])
    wb.save(path)
    return path


def _only(proposal: ScheduleImportProposal, layout: str) -> GridCandidate:
    cands = [c for c in proposal.candidates if c.layout == layout]
    assert cands, [c.layout for c in proposal.candidates]
    return cands[0]


def _shifts() -> list[ShiftType]:
    return [ShiftType(id="early", name="07-15:30", start="07:00", end="15:30"),
            ShiftType(id="late", name="13:30-22", start="13:30", end="22:00")]


def _request(proposal: ScheduleImportProposal, cand: GridCandidate, **over) -> ScheduleImportRequest:
    kind = {"07-15:30": ("shift", "early"), "13:30-22": ("shift", "late"), "Semester": ("absence", None),
            "Ledig": ("off", None)}
    body = dict(
        sha256=proposal.sha256, candidate_id=cand.candidate_id, model_name="Imported",
        empty_means="off", empty_confirmed=True,
        people=[PersonDecision(index=p.index, include=p.suggested_include) for p in cand.people],
        values=[ValueDecision(value=v.value, kind=kind[v.value][0], shift_id=kind[v.value][1], confirmed=True)
                for v in cand.values],
        shifts=_shifts(), shift_times_confirmed=True)
    body.update(over)
    return ScheduleImportRequest(**body)


# ------------------------------------------------------------------ value suggestions
def test_time_ranges_parse_in_common_notations():
    assert parse_time_range("07-15:30") == ("", "07:00", "15:30")
    assert parse_time_range("D 07:00-15:30") == ("D", "07:00", "15:30")
    assert parse_time_range("0700-1530") == ("", "07:00", "15:30")
    assert parse_time_range("21.30–07") == ("", "21:30", "07:00")
    assert parse_time_range("22-24") == ("", "22:00", "00:00")
    assert parse_time_range("25-30") is None
    assert parse_time_range("Semester") is None


def test_suggestions_are_honest_about_uncertainty():
    assert suggest("07-15:30", set()).kind == "shift"
    assert not suggest("07-15:30", set()).needs_confirmation
    sem = suggest("Semester", set())
    assert sem.kind == "absence" and sem.needs_confirmation  # 0.85 < 0.9
    assert suggest("N", set()).needs_confirmation
    unk = suggest("XQ7", set())
    assert unk.kind == "unknown" and unk.confidence == 0 and unk.needs_confirmation
    assert suggest("8", set()).kind == "unknown"
    assert suggest("Alva", {"alva"}).kind == "unknown"  # a name, not a code


# ------------------------------------------------------------------ detection
def test_days_as_rows_weekday_only(tmp_path):
    path = days_rows_book(tmp_path / "s.xlsx")
    sha = sha256_file(path)
    p = propose(path, "f1", "s.xlsx")
    c = p.candidates[0]
    assert c.layout == "days_rows" and c.sheet == "Dagschema"
    assert [x.label for x in c.people] == PEOPLE
    assert c.axis.kind == "dates" and c.axis.index == 2 and c.axis.source_days == 40
    assert c.axis.weekdays_present == [0, 1, 2, 3, 4] and c.axis.gaps == c.axis.span_days - 40
    assert c.label_index == 4
    assert {v.value for v in c.values} == set(CODES)
    assert c.empty_cells == 8 and c.unknown_cells == 0
    text = " ".join(c.uncertainties)
    assert "weekday names" in text and "values differ" in text  # day-name and notes columns excluded
    assert sha256_file(path) == sha


def test_people_as_rows_with_dates_excludes_total_row(tmp_path):
    p = propose(people_rows_book(tmp_path / "p.xlsx"), "f", "p.xlsx")
    c = _only(p, "people_rows")
    assert [x.label for x in c.people] == PEOPLE
    assert c.axis.kind == "dates" and c.axis.source_days == 28 and c.axis.gaps == 0
    assert c.label_index == 1
    assert "numbers" in " ".join(c.uncertainties)


def test_day_number_header_needs_a_confirmed_start_date(tmp_path):
    path = people_rows_book(tmp_path / "n.xlsx", day_numbers=True)
    p = propose(path, "f", "n.xlsx")
    c = _only(p, "people_rows")
    assert c.axis.kind == "day_numbers" and c.axis.start_date is None
    assert c.axis.suggested_start == dt.date(2026, 1, 1)  # from the merged month heading, a hint only
    with pytest.raises(ImportRefused, match="start date"):
        build_problem(path, "f", "n.xlsx", c, _request(p, c))
    with pytest.raises(ImportRefused, match="start date"):
        build_problem(path, "f", "n.xlsx", c, _request(p, c, start_date=dt.date(2026, 1, 1)))
    problem, report, _ = build_problem(path, "f", "n.xlsx", c,
                                       _request(p, c, start_date=dt.date(2026, 1, 1), start_date_confirmed=True))
    assert problem.start_date == dt.date(2026, 1, 1) and problem.days == 28


def test_long_list(tmp_path):
    p = propose(long_list_book(tmp_path / "l.xlsx"), "f", "l.xlsx")
    c = _only(p, "long_list")
    assert [x.label for x in c.people] == PEOPLE
    assert c.axis.source_days == 21 and c.value_column == 3 and c.label_index == 2


def test_formula_without_cached_value_is_unknown_never_off(tmp_path):
    path = days_rows_book(tmp_path / "f.xlsx")
    wb = openpyxl.load_workbook(path)
    ws = wb["Dagschema"]
    ws.cell(5, 4, '=IF(1=1,"07-15:30","")')  # openpyxl writes no cached value
    ws.cell(6, 4, '=Inställningar!A2')
    wb.save(path)
    p = propose(path, "f", "f.xlsx")
    c = p.candidates[0]
    assert c.unknown_cells == 2
    assert c.people[0].unknown_cells == 2
    assert "no cached value" in " ".join(c.uncertainties)
    problem, report, _ = build_problem(path, "f", "f.xlsx", c, _request(p, c))
    assert report.unknown_cells == 2
    e1 = problem.employees[0].id
    assert not any(a.employee_id == e1 and a.day in (0, 1) for a in problem.baseline or [])


def test_no_grid_gives_an_empty_proposal_with_a_reason(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.append(["a", "b"])
    wb.active.append([1, 2])
    path = tmp_path / "e.xlsx"
    wb.save(path)
    p = propose(path, "f", "e.xlsx")
    assert p.candidates == [] and "No schedule grid" in p.warnings[0]


# ------------------------------------------------------------------ apply
def test_apply_builds_baseline_absences_and_reports_counts(tmp_path):
    path = days_rows_book(tmp_path / "s.xlsx")
    sha = sha256_file(path)
    p = propose(path, "f", "s.xlsx")
    c = p.candidates[0]
    problem, report, prov = build_problem(path, "f", "s.xlsx", c, _request(p, c, derive_demand=True))
    days = _weekdays(40)
    assert problem.start_date == START and problem.days == (days[-1] - START).days + 1
    assert [e.name for e in problem.employees] == PEOPLE
    expected = sum(1 for k in range(4) for i in range(40) if _code(k, i) in ("07-15:30", "13:30-22"))
    assert report.assignments == expected == len(problem.baseline or [])
    a = next(x for x in problem.baseline or [] if x.employee_id == "e001")
    day0 = days.index(START + dt.timedelta(days=a.day))
    assert _code(0, day0) == {"early": "07-15:30", "late": "13:30-22"}[a.shift_id]
    assert report.absence_days == sum(1 for k in range(4) for i in range(40) if _code(k, i) == "Semester")
    assert report.days_not_in_source == report.days - 40
    assert report.demand_rows > 0 and all(d.weekdays and d.weekdays[0] < 5 for d in problem.demand)
    source = {(d - START).days for d in days}
    assert all(d.days and set(d.days) <= source for d in problem.demand)
    assert report.original_unchanged and sha256_file(path) == sha
    assert prov.sha256 == sha and prov.sheet == "Dagschema" and prov.demand_derived
    assert any("derived" in w for w in report.warnings)


def test_apply_refuses_unmapped_values(tmp_path):
    path = days_rows_book(tmp_path / "s.xlsx")
    p = propose(path, "f", "s.xlsx")
    c = p.candidates[0]
    req = _request(p, c)
    req = req.model_copy(update={"values": req.values[:-1]})
    with pytest.raises(ImportRefused, match="no decision"):
        build_problem(path, "f", "s.xlsx", c, req)


def test_apply_refuses_unconfirmed_uncertain_values_and_assumptions(tmp_path):
    path = days_rows_book(tmp_path / "s.xlsx")
    p = propose(path, "f", "s.xlsx")
    c = p.candidates[0]
    req = _request(p, c)
    vals = [v.model_copy(update={"confirmed": False}) for v in req.values]
    with pytest.raises(ImportRefused, match="not confirmed"):
        build_problem(path, "f", "s.xlsx", c, req.model_copy(update={"values": vals}))
    with pytest.raises(ImportRefused, match="empty cell"):
        build_problem(path, "f", "s.xlsx", c, req.model_copy(update={"empty_confirmed": False}))
    with pytest.raises(ImportRefused, match="times must be confirmed"):
        build_problem(path, "f", "s.xlsx", c, req.model_copy(update={"shift_times_confirmed": False}))


def test_apply_refuses_a_changed_file(tmp_path):
    path = days_rows_book(tmp_path / "s.xlsx")
    p = propose(path, "f", "s.xlsx")
    c = p.candidates[0]
    wb = openpyxl.load_workbook(path)
    wb["Dagschema"].cell(5, 4, "13:30-22")
    wb.save(path)
    with pytest.raises(ImportRefused, match="changed"):
        build_problem(path, "f", "s.xlsx", c, _request(p, c))


def test_xlsm_macros_are_not_loaded_and_file_is_untouched(tmp_path):
    src = days_rows_book(tmp_path / "s.xlsx")
    path = tmp_path / "s.xlsm"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(path, "w") as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.writestr("xl/vbaProject.bin", b"not a real vba project")
    sha = sha256_file(path)
    p = propose(path, "f", "s.xlsm")
    assert p.candidates and p.candidates[0].layout == "days_rows"
    assert sha256_file(path) == sha


def test_derived_demand_never_reaches_days_missing_from_the_source(tmp_path):
    path = days_rows_book(tmp_path / "s.xlsx")
    wb = openpyxl.load_workbook(path)
    wb["Dagschema"].delete_rows(10, 5)  # remove the second week: the axis now skips a whole week
    wb.save(path)
    p = propose(path, "f", "s.xlsx")
    c = p.candidates[0]
    assert c.axis.source_days == 35
    problem, report, _ = build_problem(path, "f", "s.xlsx", c, _request(p, c, derive_demand=True))
    missing_week = set(range(7, 12))  # Mon 12 Jan .. Fri 16 Jan
    covered = {day for d in problem.demand for day in (d.days or [])}
    assert covered and not covered & missing_week
    assert not any(a.day in missing_week for a in problem.baseline or [])


def test_empty_cells_of_excluded_people_need_no_confirmation(tmp_path):
    path = days_rows_book(tmp_path / "s.xlsx")
    p = propose(path, "f", "s.xlsx")
    c = p.candidates[0]
    assert c.people[3].empty_cells == 8 and c.empty_cells == 8
    req = _request(p, c, empty_confirmed=False)
    people = [x.model_copy(update={"include": x.index != c.people[3].index}) for x in req.people]
    problem, report, _ = build_problem(path, "f", "s.xlsx", c, req.model_copy(update={"people": people}))
    assert report.employees == 3


def test_a_formula_copy_ranks_below_its_source_grid(tmp_path):
    """A sheet whose grid is formulas copying another sheet (with cached results, as Excel saves it)
    must rank below the literal source and say that it cannot be written back."""
    import re
    import shutil

    path = days_rows_book(tmp_path / "c.xlsx")
    wb = openpyxl.load_workbook(path)
    src = wb["Dagschema"]
    cp = wb.create_sheet("Kopia")
    cached: dict[str, str] = {}
    for r in range(1, src.max_row + 1):
        for c in range(1, src.max_column + 1):
            v = src.cell(r, c).value
            if v is None:
                continue
            if r >= 5 and 4 <= c <= 7:
                ref = f"Dagschema!{openpyxl.utils.get_column_letter(c)}{r}"
                cp.cell(r, c, f"={ref}")
                cached[ref] = str(v)
            else:
                cp.cell(r, c, v)
    wb.save(path)
    part = "xl/worksheets/sheet3.xml"
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == part:
                text = data.decode("utf-8")
                text = re.sub(r'<c r="([A-Z]+\d+)"([^>]*)><f>(Dagschema![A-Z]+\d+)</f><v\s*/>',
                              lambda m: f'<c r="{m.group(1)}"{m.group(2)} t="str"><f>{m.group(3)}</f>'
                                        f'<v>{cached[m.group(3)]}</v>', text)
                data = text.encode("utf-8")
            zout.writestr(item, data)
    shutil.move(tmp, path)
    p = propose(path, "f", "c.xlsx")
    sheets = [c.sheet for c in p.candidates if c.layout == "days_rows"]
    assert sheets.index("Dagschema") < sheets.index("Kopia")
    copy = next(c for c in p.candidates if c.sheet == "Kopia")
    assert copy.formula_cells >= 0.5 * len(copy.people) * copy.axis.source_days
    assert "computed from another sheet" in " ".join(copy.uncertainties)
    assert copy.confidence < p.candidates[0].confidence


# ------------------------------------------------------------------ separate absence register
def _with_register(path: Path) -> Path:
    days_rows_book(path)
    wb = openpyxl.load_workbook(path)
    ws = wb.create_sheet("Frånvaro")
    ws["A1"] = "Frånvaroregister 2026"
    ws.append([])
    ws["A2"], ws["B2"], ws["C2"], ws["D2"] = "Namn", "Från", "Till", "Typ"
    rows = [
        ("Alva", dt.date(2026, 1, 20), dt.date(2026, 1, 22), "Semester"),     # days 15-17
        ("  bror ", dt.date(2026, 2, 2), dt.date(2026, 2, 2), "Sjuk"),        # case/space-insensitive, day 28
        ("Okänd", dt.date(2026, 1, 10), dt.date(2026, 1, 12), "Semester"),    # not an imported person
        ("Cilla", "inte ett datum", dt.date(2026, 1, 12), "Semester"),        # invalid date
        ("Dino", dt.date(2026, 1, 15), dt.date(2026, 1, 14), "Semester"),     # from after to
        ("Alva", dt.date(2025, 12, 20), dt.date(2026, 1, 6), "Semester"),     # clipped: days 0-1
        ("Bror", dt.date(2027, 5, 1), dt.date(2027, 5, 3), "Semester"),       # outside the period
        ("Cilla", dt.date(2026, 1, 26), dt.date(2026, 1, 26), "Utbildning"),  # day 21
    ]
    for r in rows:
        ws.append(list(r))
    ws.append(["Dino", "=B3+1", dt.date(2026, 1, 9), "Semester"])            # formula without cached value
    wb.save(path)
    return path


def _register(**over):
    from app.models.schedule_import import AbsenceRegister
    body = dict(sheet="Frånvaro", header_row=2, person_column="namn", from_column="Från", to_column="Till",
                kind_column="Typ", confirmed=True)
    body.update(over)
    return AbsenceRegister(**body)


def test_separate_absence_register_is_imported_and_every_skip_is_reported(tmp_path):
    path = _with_register(tmp_path / "r.xlsx")
    sha = sha256_file(path)
    p = propose(path, "f", "r.xlsx")
    c = _only(p, "days_rows")
    base, base_report, _ = build_problem(path, "f", "r.xlsx", c, _request(p, c))
    problem, report, _ = build_problem(path, "f", "r.xlsx", c, _request(p, c, absence_register=_register()))

    def days_of(prob, eid):
        e = next(x for x in prob.employees if x.id == eid)
        return {d for r in e.absences for d in range(r.from_day, r.to_day + 1)}

    assert days_of(problem, "e001") - days_of(base, "e001") <= {0, 1, 15, 16, 17}
    assert {0, 1, 15, 16, 17} <= days_of(problem, "e001")
    assert 28 in days_of(problem, "e002") and 21 in days_of(problem, "e003")
    reg = report.absence_register
    assert reg["rows"] == 9 and reg["rows_used"] == 4
    assert reg["unmatched_people"] == {"Okänd": 1} and reg["outside_period"] == 1 and reg["clipped_to_period"] == 1
    assert len(reg["invalid_date_rows"]) == 1 and len(reg["from_after_to_rows"]) == 1
    assert len(reg["unknown_date_rows"]) == 1  # a formula date without a cached value is unknown, never guessed
    assert report.absence_days >= base_report.absence_days + 4
    assert any("Absence register: 4 of 9 row(s) used" in w for w in report.warnings)
    assert sha256_file(path) == sha

    only_leave = build_problem(path, "f", "r.xlsx", c, _request(p, c, absence_register=_register(kinds=["semester"])))[1]
    assert only_leave.absence_register["kind_filtered"] == 2 and only_leave.absence_register["rows_used"] == 2


def test_absence_register_needs_confirmation_and_known_columns(tmp_path):
    path = _with_register(tmp_path / "r.xlsx")
    p = propose(path, "f", "r.xlsx")
    c = _only(p, "days_rows")
    with pytest.raises(ImportRefused):
        build_problem(path, "f", "r.xlsx", c, _request(p, c, absence_register=_register(confirmed=False)))
    from app.core.errors import ValidationFailed
    with pytest.raises(ValidationFailed, match="not in row 2"):
        build_problem(path, "f", "r.xlsx", c, _request(p, c, absence_register=_register(person_column="Person")))
    with pytest.raises(ValidationFailed, match="not in the workbook"):
        build_problem(path, "f", "r.xlsx", c, _request(p, c, absence_register=_register(sheet="Saknas")))
