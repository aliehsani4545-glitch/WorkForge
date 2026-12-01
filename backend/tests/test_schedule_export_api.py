"""Schedule export API: standalone export, write-back gated on measured losses, content route, audit."""

from __future__ import annotations

import hashlib
import zipfile

import openpyxl
from openpyxl.chart import BarChart, Reference

from app.models.scheduling import ScheduleRun, ScheduleRunRequest
from app.storage.db import connect
from app.storage.schedule_store import fingerprint
from app.storage.timeutil import to_db, utcnow
from tests.engines.schedule_export.test_schedule_export import result_of
from tests.engines.schedule_import.test_schedule_import import days_rows_book
from tests.engines.workbook_structure.test_preservation import _SHAPE_ANCHOR
from tests.test_schedule_import_api import _body
from tests.test_xray_api import P, _attach_path, _poll, _project, _sha


def _with_chart_and_button(path):
    wb = openpyxl.load_workbook(path)
    ws = wb["Dagschema"]
    chart = BarChart()
    chart.add_data(Reference(ws, min_col=2, min_row=5, max_row=10))
    ws.add_chart(chart, "M2")
    wb.save(path)
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "xl/drawings/drawing1.xml":
                text = data.decode("utf-8")
                text = (text.replace("</xdr:wsDr>", _SHAPE_ANCHOR + "</xdr:wsDr>") if "</xdr:wsDr>" in text
                        else text.replace("</wsDr>", _SHAPE_ANCHOR.replace("xdr:", "") + "</wsDr>"))
                data = text.encode("utf-8")
            dst.writestr(item, data)
    tmp.replace(path)
    return path


def _imported_model(client, pid, path):
    f = _attach_path(client, pid, path)
    job = client.post(f"{P}/{pid}/files/{f['id']}/schedule-import").json()
    assert _poll(client, job["id"])["status"] == "succeeded"
    rec = client.get(f"{P}/{pid}/files/{f['id']}/schedule-import").json()
    res = client.post(f"{P}/{pid}/schedule-imports/{rec['import_id']}/apply", json=_body(rec))
    assert res.status_code == 201, res.text
    return client.get(f"{P}/{pid}/scheduling/models/{res.json()['model_id']}").json()


def _insert_run(services, pid, model) -> str:
    from app.models.scheduling import SchedulingProblem
    problem = SchedulingProblem.model_validate(model["problem"])
    base = list(problem.baseline or [])
    run = ScheduleRun(id="srn_" + "1" * 16, project_id=pid, created_at=utcnow(), problem_name=problem.name,
                      problem_fingerprint=fingerprint(problem), request=ScheduleRunRequest(problem=problem),
                      baseline=result_of(base[1:]), scenarios=[], resilience=None)
    with connect(services.layout.project_db(pid)) as conn:
        conn.execute("INSERT INTO schedule_runs (id, created_at, problem_name, problem_fingerprint, status,"
                     " scenario_count, max_abs_deviation, record) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (run.id, to_db(run.created_at), run.problem_name, run.problem_fingerprint, "feasible", 0, None,
                      run.model_dump_json()))
        conn.commit()
    return run.id


def _export(client, pid, body):
    r = client.post(f"{P}/{pid}/scheduling/exports", json=body)
    assert r.status_code == 202, r.text
    job = _poll(client, r.json()["id"])
    assert job["status"] == "succeeded", job
    return client.get(f"{P}/{pid}/scheduling/exports/{job['result']['export_id']}").json()


def test_standalone_export_and_write_back(client, services, tmp_path):
    path = days_rows_book(tmp_path / "schema.xlsx")
    before = _sha(path)
    pid = _project(client, "Export")["id"]
    model = _imported_model(client, pid, path)
    run_id = _insert_run(services, pid, model)

    rec = _export(client, pid, {"run_id": run_id, "mode": "new_workbook"})
    assert rec["status"] == "written" and rec["file_name"].endswith(".xlsx")
    assert rec["validation"]["ok"] and rec["validation"]["mismatches"] == 0
    stored = services.layout.project_dir(pid) / "exports" / rec["file_name"]
    assert hashlib.sha256(stored.read_bytes()).hexdigest() == rec["sha256"]
    content = client.get(f"{P}/{pid}/scheduling/exports/{rec['export_id']}/content")
    assert content.status_code == 200 and hashlib.sha256(content.content).hexdigest() == rec["sha256"]

    wb_rec = _export(client, pid, {"run_id": run_id, "mode": "write_back", "model_id": model["id"]})
    assert wb_rec["status"] == "written", wb_rec["summary"]
    assert wb_rec["plan"]["cells_to_change"] == 1 and wb_rec["validation"]["ok"]
    assert wb_rec["original_unchanged"] is True and wb_rec["recalculate_on_open"] is True
    assert wb_rec["preservation"]["safe_to_save_with_library"] is True
    assert _sha(path) == before

    listed = client.get(f"{P}/{pid}/scheduling/exports", params={"run_id": run_id}).json()
    assert [x["export_id"] for x in listed] == [wb_rec["export_id"], rec["export_id"]]
    with connect(services.layout.project_db(pid)) as conn:
        actions = [r[0] for r in conn.execute("SELECT action FROM audit_events").fetchall()]
    assert actions.count("schedule.exported") == 2


def test_write_back_is_blocked_by_measured_losses_until_accepted(client, services, tmp_path):
    path = _with_chart_and_button(days_rows_book(tmp_path / "schema.xlsx"))
    before = _sha(path)
    pid = _project(client, "Export losses")["id"]
    model = _imported_model(client, pid, path)
    run_id = _insert_run(services, pid, model)
    body = {"run_id": run_id, "mode": "write_back", "model_id": model["id"]}

    blocked = _export(client, pid, body)
    assert blocked["status"] == "blocked" and blocked["file_name"] is None
    assert not blocked["preservation"]["safe_to_save_with_library"]
    lost = {c["feature"] for c in blocked["preservation"]["checks"] if c["status"] == "lost"}
    assert "Shapes, text boxes and buttons" in lost
    assert client.get(f"{P}/{pid}/scheduling/exports/{blocked['export_id']}/content").status_code == 404
    exports = services.layout.project_dir(pid) / "exports"
    assert not exports.exists() or not list(exports.glob("SCX-*"))  # nothing written while blocked

    # accepting without having been shown the losses is refused
    r = client.post(f"{P}/{pid}/scheduling/exports", json={**body, "accept_losses": True})
    assert r.status_code == 422 and r.json()["error"]["code"] == "losses_not_shown"
    written = _export(client, pid, {**body, "accept_losses": True, "blocked_export_id": blocked["export_id"]})
    assert written["accepted_losses_of"] == blocked["export_id"] and written["model_id"] == model["id"]
    assert written["status"] == "written"
    assert not written["preservation"]["safe_to_save_with_library"]  # the loss stays on the record
    assert "LOST OR CHANGED" in written["summary"]
    assert _sha(path) == before


def test_export_rejects_unknown_result_and_models_without_source(client, services, tmp_path):
    path = days_rows_book(tmp_path / "schema.xlsx")
    pid = _project(client, "Export refusals")["id"]
    model = _imported_model(client, pid, path)
    run_id = _insert_run(services, pid, model)
    r = client.post(f"{P}/{pid}/scheduling/exports", json={"run_id": run_id, "result": "nope", "mode": "new_workbook"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_result"
    plain = client.post(f"{P}/{pid}/scheduling/models", json={"name": "x", "problem": model["problem"]}).json()
    r = client.post(f"{P}/{pid}/scheduling/exports", json={"run_id": run_id, "mode": "write_back",
                                                            "model_id": plain["id"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "writeback_unavailable"
