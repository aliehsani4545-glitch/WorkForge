"""Deep workbook structure API: analysis job, stored record, format check, cascade on detach."""

from __future__ import annotations

import openpyxl

from app.storage.db import connect
from tests.test_xray_api import P, _attach_path, _poll, _project, _sha


def _book(path):
    wb = openpyxl.Workbook()
    data = wb.active
    data.title = "Inputs"
    data.append(["Name", "Hours"])
    for i in range(20):
        data.append([f"P{i}", 10 + i])
    calc = wb.create_sheet("Engine")
    calc.sheet_state = "hidden"
    for r in range(2, 22):
        calc[f"A{r}"] = f"=Inputs!B{r}*1.1"
    out = wb.create_sheet("Report")
    out["A1"], out["B1"] = "Total", "=SUM(Engine!A2:A21)"
    wb.save(path)
    return path


def _rows(services, project_id):
    with connect(services.layout.project_db(project_id)) as conn:
        return conn.execute("SELECT COUNT(*) FROM workbook_structures").fetchone()[0]


def test_structure_job_stores_record_and_never_changes_the_file(client, services, tmp_path):
    path = _book(tmp_path / "book.xlsx")
    before = _sha(path)
    project = _project(client, "Structure")
    f = _attach_path(client, project["id"], path)
    assert client.get(f"{P}/{project['id']}/files/{f['id']}/structure").status_code == 404
    r = client.post(f"{P}/{project['id']}/files/{f['id']}/structure")
    assert r.status_code == 202, r.text
    assert r.json()["kind"] == "workbook.structure"
    job = _poll(client, r.json()["id"])
    assert job["status"] == "succeeded", job
    rec = client.get(f"{P}/{project['id']}/files/{f['id']}/structure").json()
    assert rec["structure_id"].startswith("wst_") and rec["sha256"] == before
    s = rec["structure"]
    assert {x["name"] for x in s["sheets"]} == {"Inputs", "Engine", "Report"}
    assert s["features"]["excel_tables"] == 0
    assert any(e["precedent_sheet"] == "Inputs" and e["dependent_sheet"] == "Engine" for e in s["dependency_edges"])
    assert any(k["title"].startswith("Formulas without cached results") for k in s["risks"])
    pres = rec["preservation"]
    assert pres is not None and rec["preservation_error"] is None
    assert pres["formulas_compared"] == 21 and pres["formulas_changed"] == 0
    assert _sha(path) == before
    # cascade with the project file
    assert _rows(services, project["id"]) == 1
    assert client.delete(f"{P}/{project['id']}/files/{f['id']}").status_code in (200, 204)
    assert _rows(services, project["id"]) == 0


def test_structure_rejects_non_workbooks(client, tmp_path):
    csv = tmp_path / "a.csv"
    csv.write_text("a,b\n1,2\n", encoding="utf-8")
    project = _project(client, "Structure csv")
    f = _attach_path(client, project["id"], csv)
    r = client.post(f"{P}/{project['id']}/files/{f['id']}/structure")
    assert r.status_code == 422 and r.json()["error"]["code"] == "unsupported_format"
