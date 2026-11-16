from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import openpyxl
import polars as pl
import pytest

from app.engines.cross_validation import VerificationOutcome
from app.engines.workbook_xray import analyze_workbook
from app.models.reviews import VerificationRecord, VerificationStatus as S
from app.models.rules import Rule

from .fakes import FakeContext

WB_ID = "fil_wb"
DATA_ID = "fil_data"


def check_outcome(out: VerificationOutcome) -> VerificationOutcome:
    """Invariants every outcome must satisfy, and the 1:1 mapping onto VerificationRecord."""
    assert out.status_reason.strip()
    if out.status in (S.CONFIRMED, S.CONTRADICTED):
        assert out.criteria and out.evidence
        assert out.tested_proposition
    if out.status == S.NOT_VERIFIABLE:
        assert out.additional_requirements
    data = out.model_dump(mode="json")
    json.dumps(data, allow_nan=False)
    rec = VerificationRecord(verification_id="ver_1", finding_key="fnd_1", finding_id="F001", decided_by="system",
                             created_at=datetime.now(timezone.utc), **data)
    assert set(VerificationRecord.model_fields) - set(data) == {
        "verification_id", "finding_key", "finding_id", "decided_by", "created_at"}
    assert rec.status == out.status
    return out


def build_schedule_workbook(path: Path) -> Path:
    """Sheet 'Personschema': B..F constants, G4:G33 = SUM(B:F) except G24 = SUM(B24:E24).

    Column H holds A,A,C,B forms in H4:H7 (H7 differs from the majority but is not flagged).
    Column J holds a tie A,A,A,B,B,B in J4:J9. K4:K5 is a run of only two formula cells.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Personschema"
    ws["A1"] = "Weekly hours"
    ws["L2"] = 42
    ws["L3"] = "text value"
    ws["L4"] = True
    ws["L5"] = 7.5
    for r in range(4, 34):
        for c, v in zip("BCDEF", (8, 8, 7, 9, 8)):
            ws[f"{c}{r}"] = v
        ws[f"G{r}"] = f"=SUM(B{r}:F{r})" if r != 24 else "=SUM(B24:E24)"
    ws["H4"], ws["H5"], ws["H6"], ws["H7"] = "=B4*2", "=B5*2", "=C6+1", "=D7-3"
    for i, r in enumerate(range(4, 10)):
        ws[f"J{r}"] = f"=B{r}*3" if i < 3 else f"=C{r}*5"
    ws["K4"], ws["K5"] = "=B4+1", "=B5+1"
    wb.create_sheet("Staff")["A1"] = "Name"
    wb.save(path)
    return path


def make_rule(rule_id: str, name: str, body: dict, *, table_id: str = "Shifts", enabled: bool = True) -> Rule:
    now = datetime(2026, 11, 16, tzinfo=timezone.utc)
    return Rule.model_validate(dict(
        id=rule_id, project_id="prj_1", version=1, created_at=now, updated_at=now, explanation="(test)",
        name=name, binding={"file_id": DATA_ID, "table_id": table_id}, body=body, enabled=enabled))


def dt(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute)


@pytest.fixture(scope="session")
def workbook(tmp_path_factory) -> Path:
    return build_schedule_workbook(tmp_path_factory.mktemp("wb") / "schedule.xlsx")


@pytest.fixture(scope="session")
def xray(workbook):
    return analyze_workbook(workbook)


@pytest.fixture()
def ctx(workbook, xray) -> FakeContext:
    c = FakeContext()
    c.add_file(WB_ID, "schedule.xlsx", path=workbook, sha256=xray.sha256, source_id="SRC-WB")
    c.xrays[WB_ID] = xray
    c.add_file(DATA_ID, "staffing.xlsx", sha256="b" * 64)
    c.add_table(DATA_ID, "Hours", pl.DataFrame({
        "Employee": ["Anna", "Anna", "Bertil", "Cecilia", "David", "David"],
        "Hours": [20.0, 20.0, 38.0, 20.0, 30.0, 12.0],
    }))
    c.add_table(DATA_ID, "Shifts", pl.DataFrame({
        "ShiftId": ["S1", "S2", "S3", "S4", "S5", "S6"],
        "Employee": ["Anna", "Anna", "Anna", "Bertil", "Bertil", "Cecilia"],
        "Start": [dt(16, 8), dt(16, 12), dt(16, 18), dt(16, 8), dt(16, 16), dt(16, 22)],
        "End": [dt(16, 13), dt(16, 16), dt(16, 22), dt(16, 16), dt(16, 20), dt(17, 6)],
        "Hours": [5.0, 4.0, 4.0, 8.0, 4.0, 8.0],
    }))
    return c
