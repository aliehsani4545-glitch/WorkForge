"""Generate small, deterministic sample files for Engine 01 (File Intelligence).

Run from the repository root with the backend interpreter::

    backend/.venv/Scripts/python.exe sample_data/generate_samples.py

Contents are deterministic (fixed data, fixed document properties). The .xlsx
container is not byte-identical across runs because zip entries carry the
write time. Files written by openpyxl contain formulas but NO cached values
(they were never opened in Excel) - File Intelligence reports exactly that.

Fixtures:
* ``workbook.xlsx``: visible "Schedule" (title row + merged title, header on
  row 3, weekly ``=SUM(Bn:Fn)`` totals in column G with ONE deviating formula in
  G24 = ``SUM(B24:E24)``), visible "Staff" (declared Excel table "StaffTable",
  data validation), hidden "Config" (referenced by defined name "OvertimeRate").
* ``semicolon_decimal_comma.csv``: ';'-delimited, decimal commas (UTF-8).
* ``swedish_cp1252.csv``: ','-delimited, Windows-1252 encoded, å ä ö.
* ``records.json``: array of records with a nested object and an array.
* ``events_lines.json``: JSON Lines (one object per line).
* ``shifts.parquet``: typed columns (int, float, date, datetime, bool, string).
* ``duplicates_missing.csv``: 2 exact duplicate rows, known missing values.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import openpyxl
import polars as pl
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo

OUT = Path(__file__).resolve().parent
FIXED_TIME = datetime(2026, 1, 5, 8, 0, 0)

EMPLOYEES = ["Anna Berg", "Björn Ek", "Cecilia Lind", "David Holm", "Elin Sjö", "Fredrik Ås",
             "Greta Nyström", "Hassan Ali", "Ida Ström", "Johan Kvist"]


def build_workbook(path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Schedule"
    ws["A1"] = "Weekly schedule - week 2, 2026"
    ws.merge_cells("A1:G1")
    headers = ["Employee", "Mon", "Tue", "Wed", "Thu", "Fri", "Total"]
    for c, h in enumerate(headers, start=1):
        ws.cell(row=3, column=c, value=h)
    for i, row in enumerate(range(4, 34)):
        ws.cell(row=row, column=1, value=EMPLOYEES[i % len(EMPLOYEES)])
        for c in range(2, 7):
            ws.cell(row=row, column=c, value=[8, 8, 6, 4, 0][(i + c + i // 10) % 5])
        formula = "=SUM(B24:E24)" if row == 24 else f"=SUM(B{row}:F{row})"
        ws.cell(row=row, column=7, value=formula)

    staff = wb.create_sheet("Staff")
    staff.append(["ID", "Name", "Department", "Start date", "Hourly rate"])
    departments = ["Lager", "Kassa", "Lager", "Kontor", "Kassa"]
    for i, name in enumerate(EMPLOYEES):
        staff.append([1001 + i, name, departments[i % 5], date(2020 + i % 5, 1 + i, 1),
                      165.0 + 7.5 * i])
    table = Table(displayName="StaffTable", ref=f"A1:E{len(EMPLOYEES) + 1}")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium9", showRowStripes=True)
    staff.add_table(table)
    dv = DataValidation(type="list", formula1='"Lager,Kassa,Kontor"', allow_blank=True)
    dv.add(f"C2:C{len(EMPLOYEES) + 1}")
    staff.add_data_validation(dv)

    config = wb.create_sheet("Config")
    config.append(["Key", "Value"])
    config.append(["OvertimeRate", 1.5])
    config.append(["WeekHours", 40])
    config.sheet_state = "hidden"
    wb.defined_names["OvertimeRate"] = DefinedName("OvertimeRate", attr_text="Config!$B$2")

    wb.properties.creator = "WorkForge sample generator"
    wb.properties.title = "Sample schedule workbook"
    wb.properties.created = FIXED_TIME
    wb.properties.modified = FIXED_TIME
    # Note: openpyxl overwrites 'modified' with the save time, so that one
    # property reflects the generation time.
    wb.save(path)


def build_semicolon_csv(path: Path) -> None:
    lines = ["Namn;Timmar;Timlön;Datum"]
    for i, name in enumerate(EMPLOYEES):
        hours = f"{7 + (i % 3) * 0.5:.1f}".replace(".", ",")
        wage = f"{165 + 7.25 * i:.2f}".replace(".", ",")
        lines.append(f"{name};{hours};{wage};2026-01-{5 + i % 5:02d}")
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))


def build_cp1252_csv(path: Path) -> None:
    rows = ["Namn,Avdelning,Ort", "Åsa Öberg,Lager,Göteborg", "Björn Ärlig,Kassa,Malmö",
            "Märta Ståhl,Kontor,Västerås", "Örjan Åkesson,Lager,Umeå"]
    path.write_bytes(("\r\n".join(rows) + "\r\n").encode("cp1252"))


def build_records_json(path: Path) -> None:
    records = [
        {"id": i + 1, "name": name, "active": i % 3 != 0,
         "contact": {"email": f"user{i + 1}@example.com", "phone": None if i % 4 == 0 else f"070-{i:03d}"},
         "skills": ["kassa", "lager"][: 1 + i % 2]}
        for i, name in enumerate(EMPLOYEES)
    ]
    path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")


def build_ndjson(path: Path) -> None:
    lines = []
    for i in range(12):
        lines.append(json.dumps({"event_id": i + 1, "employee": EMPLOYEES[i % len(EMPLOYEES)],
                                 "type": ["clock_in", "clock_out"][i % 2],
                                 "at": (FIXED_TIME + timedelta(hours=4 * i)).isoformat()},
                                ensure_ascii=False))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_parquet(path: Path) -> None:
    n = 40
    df = pl.DataFrame({
        "shift_id": list(range(1, n + 1)),
        "employee": [EMPLOYEES[i % len(EMPLOYEES)] for i in range(n)],
        "day": [date(2026, 1, 5) + timedelta(days=i % 7) for i in range(n)],
        "start": [FIXED_TIME + timedelta(days=i % 7, hours=i % 3) for i in range(n)],
        "hours": [None if i % 9 == 0 else 4.0 + (i % 5) for i in range(n)],
        "overtime": [i % 6 == 0 for i in range(n)],
    })
    df.write_parquet(path, statistics=False)


def build_duplicates_csv(path: Path) -> None:
    rows = [
        "id,name,department,hours",
        "1,Anna,Lager,8",
        "2,Björn,,6",
        "3,Cecilia,Kassa,",
        "1,Anna,Lager,8",      # duplicate of row 1
        "4,,Kontor,7",
        ",,,",                 # empty row
        "3,Cecilia,Kassa,",    # duplicate of row 3
        "5,David,Lager,8",
    ]
    path.write_bytes(("\n".join(rows) + "\n").encode("utf-8"))


def main() -> None:
    build_workbook(OUT / "workbook.xlsx")
    build_semicolon_csv(OUT / "semicolon_decimal_comma.csv")
    build_cp1252_csv(OUT / "swedish_cp1252.csv")
    build_records_json(OUT / "records.json")
    build_ndjson(OUT / "events_lines.json")
    build_parquet(OUT / "shifts.parquet")
    build_duplicates_csv(OUT / "duplicates_missing.csv")
    total = sum(p.stat().st_size for p in OUT.iterdir() if p.is_file())
    print(f"Wrote samples to {OUT} ({total} bytes total)")


if __name__ == "__main__":
    main()
