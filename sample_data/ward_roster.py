"""Synthetic ward roster for the Claude-exchange end-to-end test (fictional people, deterministic).

Run from the repository root to (re)write ``sample_data/ward_roster.xlsx``::

    backend/.venv/Scripts/python.exe sample_data/ward_roster.py

Contents:

* ``Schema``: 14 nurses as rows 4..17 (names in column A, team in column B), 28 dates from 2027-01-04 (a
  Monday) in row 3 from column C. Cell values are shift times as staff write them: ``07-15:30`` (day),
  ``13:30-22`` (evening), ``21:30-07:30`` (night), ``Semester`` (leave) and ``Ledig`` (off).
  A 14-day rotation ``N N L L D D D D D L L K K K`` is offset by one day per person, so every day has
  5 day, 3 evening and 2 night shifts. The rotation keeps 11 h rest and at most 5 consecutive days.
  Two people have a week of leave (``Semester``) and nobody covers for them, which is how the source
  roster really looks: demand derived from it is lower in those weeks.
* ``Summering``: one ``COUNTIF`` line per person (shifts and leave), and totals whose ranges end at the last
  person row, so an added person is not counted unless the formulas are extended.
* ``Bemanning``: daily counts per shift read from ``Schema`` (whole person block).

Names are invented. The file contains formulas without cached values (never opened in Excel).
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import openpyxl
from openpyxl.utils import get_column_letter

START = dt.date(2027, 1, 4)
DAYS = 28
FIRST_ROW, FIRST_COL = 4, 3
NAMES = ["Agnes Holm", "Bertil Sand", "Cecilia Ström", "Dragan Lind", "Ebba Nord", "Farid Ek", "Greta Moberg",
         "Hugo Dahl", "Ines Berg", "Jonas Vik", "Karin Ås", "Leo Falk", "Maja Rydén", "Nils Ohlin"]
TEAMS = ["Avd 1", "Avd 2"]
DAY, EVENING, NIGHT, LEAVE, OFF = "07-15:30", "13:30-22", "21:30-07:30", "Semester", "Ledig"
ROTATION = [NIGHT, NIGHT, OFF, OFF, DAY, DAY, DAY, DAY, DAY, OFF, OFF, EVENING, EVENING, EVENING]
LEAVE_WEEKS = {2: range(7, 14), 9: range(21, 28)}  # person index -> days on leave


def code(person: int, day: int) -> str:
    if day in LEAVE_WEEKS.get(person, ()):
        return LEAVE
    return ROTATION[(day + person) % len(ROTATION)]


def build(path: Path) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Schema"
    ws["A1"] = "Avdelning 7 - schema vecka 1-4 2027"
    ws.cell(3, 1, "Namn")
    ws.cell(3, 2, "Team")
    for d in range(DAYS):
        ws.cell(3, FIRST_COL + d, START + dt.timedelta(days=d))
    for p, name in enumerate(NAMES):
        r = FIRST_ROW + p
        ws.cell(r, 1, name)
        ws.cell(r, 2, TEAMS[p % 2])
        for d in range(DAYS):
            ws.cell(r, FIRST_COL + d, code(p, d))
    last_row = FIRST_ROW + len(NAMES) - 1
    last_col = get_column_letter(FIRST_COL + DAYS - 1)

    s = wb.create_sheet("Summering")
    for c, head in enumerate(["Namn", "Dag", "Kväll", "Natt", "Semester", "Pass totalt"], start=1):
        s.cell(1, c, head)
    for p in range(len(NAMES)):
        r, src = 2 + p, FIRST_ROW + p
        rng = f"Schema!$C{src}:${last_col}{src}"
        s.cell(r, 1, f"=Schema!A{src}")
        s.cell(r, 2, f'=COUNTIF({rng},"{DAY}")')
        s.cell(r, 3, f'=COUNTIF({rng},"{EVENING}")')
        s.cell(r, 4, f'=COUNTIF({rng},"{NIGHT}")')
        s.cell(r, 5, f'=COUNTIF({rng},"{LEAVE}")')
        s.cell(r, 6, f"=SUM(B{r}:D{r})")
    tot = 2 + len(NAMES) + 1
    s.cell(tot, 1, "Totalt")
    s.cell(tot, 2, f'=COUNTIF(Schema!$C${FIRST_ROW}:${last_col}${last_row},"{DAY}")')
    s.cell(tot, 3, f'=COUNTIF(Schema!$C${FIRST_ROW}:${last_col}${last_row},"{EVENING}")')
    s.cell(tot, 4, f'=COUNTIF(Schema!$C${FIRST_ROW}:${last_col}${last_row},"{NIGHT}")')
    s.cell(tot + 1, 1, "Antal anställda")
    s.cell(tot + 1, 2, f"=COUNTA(Schema!$A${FIRST_ROW}:$A${last_row})")

    b = wb.create_sheet("Bemanning")
    b.cell(1, 1, "Datum")
    for c, head in enumerate(["Dag", "Kväll", "Natt"], start=2):
        b.cell(1, c, head)
    for d in range(DAYS):
        col = get_column_letter(FIRST_COL + d)
        rng = f"Schema!{col}${FIRST_ROW}:{col}${last_row}"
        b.cell(2 + d, 1, f"=Schema!{col}3")
        for c, v in enumerate([DAY, EVENING, NIGHT], start=2):
            b.cell(2 + d, c, f'=COUNTIF({rng},"{v}")')
    wb.properties.creator = "WorkForge sample generator"
    wb.properties.created = wb.properties.modified = dt.datetime(2026, 12, 1, 8, 0, 0)
    wb.save(path)
    return path


if __name__ == "__main__":
    out = build(Path(__file__).resolve().parent / "ward_roster.xlsx")
    print(out)
