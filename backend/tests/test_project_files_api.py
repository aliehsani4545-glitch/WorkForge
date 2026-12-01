"""Project files API: attach / list / get / detach and File Intelligence inspection jobs."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

import openpyxl
import pytest

from app.storage.db import connect

P = "/api/v1/projects"
TERMINAL = {"succeeded", "failed", "cancelled"}

CSV_TEXT = "id,name,amount\n1,Alice,10.5\n2,Bob,20\n3,Carol,30.25\n"


# ---------------------------------------------------------------- helpers
def _project(client, name: str = "Files") -> dict:
    r = client.post(P, json={"name": name})
    assert r.status_code == 201
    return r.json()


def _grant(client, path: Path) -> dict:
    r = client.post("/api/v1/files/grants", json={"path": str(path)})
    assert r.status_code == 201, r.text
    return r.json()


def _attach(client, project_id: str, grant_id: str):
    return client.post(f"{P}/{project_id}/files", json={"grant_id": grant_id})


def _write_csv(path: Path, text: str = CSV_TEXT) -> Path:
    path.write_text(text, encoding="utf-8", newline="")
    return path


def _write_xlsx(path: Path, rows: int = 5) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["id", "label", "value"])
    for i in range(1, rows + 1):
        ws.append([i, f"row {i}", i * 1.5])
    wb.save(path)
    return path


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _poll(client, job_id: str, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in TERMINAL:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish")


def _inspect(client, project_id: str, file_id: str, body: dict | None = None) -> dict:
    r = client.post(f"{P}/{project_id}/files/{file_id}/inspect", json={} if body is None else body)
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["kind"] == "file.inspect" and job["project_id"] == project_id
    return _poll(client, job["id"])


def _setup_file(client, tmp_path: Path, name: str = "data.csv") -> tuple[dict, dict, Path]:
    project = _project(client)
    path = _write_csv(tmp_path / name)
    grant = _grant(client, path)
    r = _attach(client, project["id"], grant["grant_id"])
    assert r.status_code == 201, r.text
    return project, r.json(), path


def _actions(client, project_id: str) -> list[str]:
    return [e["action"] for e in client.get(f"{P}/{project_id}/activity").json()]


# ---------------------------------------------------------------- attach / list / get / detach
def test_attach_list_get_detach(client, tmp_path):
    project, f, path = _setup_file(client, tmp_path)
    assert f["id"].startswith("pfl_") and len(f["id"]) == 20
    assert f["project_id"] == project["id"]
    assert f["name"] == "data.csv" and f["extension"] == "csv"
    assert f["size_bytes"] == path.stat().st_size
    assert f["status"] == "attached" and f["sha256"] is None
    assert f["last_inspected_at"] is None and f["latest_inspection_id"] is None

    listed = client.get(f"{P}/{project['id']}/files").json()
    assert [x["id"] for x in listed] == [f["id"]]
    assert client.get(f"{P}/{project['id']}/files/{f['id']}").json() == f
    assert client.get(f"{P}/{project['id']}").json()["file_count"] == 1

    before = path.read_bytes()
    r = client.delete(f"{P}/{project['id']}/files/{f['id']}")
    assert r.status_code == 200 and r.json() == {"status": "detached"}
    assert path.exists() and path.read_bytes() == before  # the original is never touched
    assert client.get(f"{P}/{project['id']}/files").json() == []
    assert client.get(f"{P}/{project['id']}/files/{f['id']}").status_code == 404
    assert client.delete(f"{P}/{project['id']}/files/{f['id']}").status_code == 404
    assert client.get(f"{P}/{project['id']}").json()["file_count"] == 0

    actions = _actions(client, project["id"])
    assert actions[:2] == ["file.detached", "file.attached"]
    attached = [e for e in client.get(f"{P}/{project['id']}/activity").json()
                if e["action"] == "file.attached"][0]
    assert attached["target"] == f["id"]
    assert attached["details"] == {"name": "data.csv", "extension": "csv",
                                   "size_bytes": path.stat().st_size}


def test_list_order_newest_first_and_file_count(client, tmp_path):
    project = _project(client)
    ids = []
    for i in range(3):
        grant = _grant(client, _write_csv(tmp_path / f"f{i}.csv"))
        ids.append(_attach(client, project["id"], grant["grant_id"]).json()["id"])
    listed = client.get(f"{P}/{project['id']}/files").json()
    assert [x["id"] for x in listed] == list(reversed(ids))
    assert client.get(f"{P}/{project['id']}").json()["file_count"] == 3
    in_list = [p for p in client.get(P).json() if p["id"] == project["id"]][0]
    assert in_list["file_count"] == 3


def test_attach_to_archived_project_is_409(client, tmp_path):
    project = _project(client)
    client.patch(f"{P}/{project['id']}", json={"archived": True})
    grant = _grant(client, _write_csv(tmp_path / "a.csv"))
    r = _attach(client, project["id"], grant["grant_id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "project_archived"


def test_duplicate_attach_is_409_and_reattach_after_detach_works(client, tmp_path):
    project, f, path = _setup_file(client, tmp_path)
    r = _attach(client, project["id"], f["grant_id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_attached"
    client.delete(f"{P}/{project['id']}/files/{f['id']}")
    assert _attach(client, project["id"], f["grant_id"]).status_code == 201


def test_same_grant_can_attach_to_two_projects(client, tmp_path):
    a, f, _ = _setup_file(client, tmp_path)
    b = _project(client, "Other")
    assert _attach(client, b["id"], f["grant_id"]).status_code == 201


def test_unknown_grant_project_and_file_404(client, tmp_path):
    project = _project(client)
    r = _attach(client, project["id"], "grt_" + "0" * 32)
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    assert _attach(client, project["id"], "nonsense").status_code == 404
    grant = _grant(client, _write_csv(tmp_path / "x.csv"))
    assert _attach(client, "prj_" + "0" * 16, grant["grant_id"]).status_code == 404
    assert client.get(f"{P}/prj_{'0' * 16}/files").status_code == 404
    for fid in ("pfl_" + "0" * 16, "pfl_bad", "..%5C..%5Cx"):
        assert client.get(f"{P}/{project['id']}/files/{fid}").status_code == 404
    assert client.post(f"{P}/{project['id']}/files/pfl_{'0' * 16}/inspect", json={}).status_code == 404
    assert _attach(client, project["id"], "").status_code == 422


def test_file_from_another_project_is_404(client, tmp_path):
    _, f, _ = _setup_file(client, tmp_path)
    other = _project(client, "Other")
    assert client.get(f"{P}/{other['id']}/files/{f['id']}").status_code == 404
    assert client.delete(f"{P}/{other['id']}/files/{f['id']}").status_code == 404


# ---------------------------------------------------------------- inspection
def test_inspect_csv(client, tmp_path):
    project, f, path = _setup_file(client, tmp_path)
    before = path.read_bytes()
    r = client.get(f"{P}/{project['id']}/files/{f['id']}/inspection")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_inspected"

    job = _inspect(client, project["id"], f["id"])
    assert job["status"] == "succeeded", job
    assert job["result"]["file_id"] == f["id"]
    ins_id = job["result"]["inspection_id"]
    assert ins_id.startswith("ins_") and len(ins_id) == 20

    rec = client.get(f"{P}/{project['id']}/files/{f['id']}/inspection").json()
    assert rec["inspection_id"] == ins_id and rec["file_id"] == f["id"]
    assert rec["project_id"] == project["id"]
    assert rec["changed_since_previous"] is None
    assert rec["sha256"] == _sha(path) == rec["inspection"]["sha256"]
    assert rec["engine_version"] == rec["inspection"]["engine_version"]
    tables = rec["inspection"]["tables"]
    assert len(tables) == 1
    assert tables[0]["row_count"] == 3 and tables[0]["column_count"] == 3
    assert [c["name"] for c in tables[0]["columns"]] == ["id", "name", "amount"]

    pf = client.get(f"{P}/{project['id']}/files/{f['id']}").json()
    assert pf["status"] == "inspected" and pf["sha256"] == rec["sha256"]
    assert pf["latest_inspection_id"] == ins_id and pf["last_inspected_at"] is not None

    assert path.read_bytes() == before  # inspection is read-only
    events = client.get(f"{P}/{project['id']}/activity").json()
    inspected = [e for e in events if e["action"] == "file.inspected"][0]
    assert inspected["target"] == f["id"]
    assert inspected["details"]["sha256"] == rec["sha256"]
    assert inspected["details"]["table_count"] == 1
    assert set(inspected["details"]["diagnostics"]) == {"info", "warning", "error"}


def test_inspect_xlsx_and_preview_rows(client, tmp_path):
    project = _project(client)
    path = _write_xlsx(tmp_path / "book.xlsx", rows=8)
    before = path.read_bytes()
    grant = _grant(client, path)
    f = _attach(client, project["id"], grant["grant_id"]).json()
    job = _inspect(client, project["id"], f["id"], {"preview_rows": 2})
    assert job["status"] == "succeeded", job
    rec = client.get(f"{P}/{project['id']}/files/{f['id']}/inspection").json()
    assert rec["inspection"]["format"] == "xlsx"
    data = [t for t in rec["inspection"]["tables"] if t["sheet"] == "Data"]
    assert data and data[0]["row_count"] == 8 and data[0]["column_count"] == 3
    assert len(data[0]["preview"]) == 2 and data[0]["preview_truncated"] is True
    assert rec["inspection"]["workbook"]["sheet_names"] == ["Data"]
    assert path.read_bytes() == before


def test_inspect_request_validation_and_empty_body(client, tmp_path):
    project, f, _ = _setup_file(client, tmp_path)
    url = f"{P}/{project['id']}/files/{f['id']}/inspect"
    assert client.post(url, json={"preview_rows": -1}).status_code == 422
    assert client.post(url, json={"preview_rows": 10_001}).status_code == 422
    assert client.post(url, json={"extra": 1}).status_code == 422
    r = client.post(url)  # no body at all
    assert r.status_code == 202
    assert _poll(client, r.json()["id"])["status"] == "succeeded"


def test_changed_since_previous(client, tmp_path):
    project, f, path = _setup_file(client, tmp_path)
    first = _inspect(client, project["id"], f["id"])
    second = _inspect(client, project["id"], f["id"])
    assert first["status"] == second["status"] == "succeeded"
    url = f"{P}/{project['id']}/files/{f['id']}/inspection"
    rec2 = client.get(url).json()
    assert rec2["inspection_id"] == second["result"]["inspection_id"]
    assert rec2["inspection_id"] != first["result"]["inspection_id"]
    assert rec2["changed_since_previous"] is False

    _write_csv(path, CSV_TEXT + "4,Dave,40\n")
    third = _inspect(client, project["id"], f["id"])
    assert third["status"] == "succeeded"
    rec3 = client.get(url).json()
    assert rec3["changed_since_previous"] is True
    assert rec3["sha256"] == _sha(path) != rec2["sha256"]
    assert rec3["inspection"]["tables"][0]["row_count"] == 4
    pf = client.get(f"{P}/{project['id']}/files/{f['id']}").json()
    assert pf["sha256"] == rec3["sha256"] and pf["latest_inspection_id"] == rec3["inspection_id"]


def test_missing_original_is_reported_live(client, tmp_path):
    project, f, path = _setup_file(client, tmp_path)
    assert _inspect(client, project["id"], f["id"])["status"] == "succeeded"
    moved = tmp_path / "moved.csv"
    path.rename(moved)
    assert client.get(f"{P}/{project['id']}/files/{f['id']}").json()["status"] == "missing"
    assert client.get(f"{P}/{project['id']}/files").json()[0]["status"] == "missing"

    job = _inspect(client, project["id"], f["id"])
    assert job["status"] == "failed" and job["error"]["code"] == "grant_file_missing"
    assert client.get(f"{P}/{project['id']}/files/{f['id']}").json()["status"] == "missing"

    moved.rename(path)  # missing is not persisted: the stored status shows again
    assert client.get(f"{P}/{project['id']}/files/{f['id']}").json()["status"] == "failed"


def test_deleted_original_shows_missing(client, tmp_path):
    project, f, path = _setup_file(client, tmp_path)
    path.unlink()
    assert client.get(f"{P}/{project['id']}/files/{f['id']}").json()["status"] == "missing"
    # Detach still works for a missing file.
    assert client.delete(f"{P}/{project['id']}/files/{f['id']}").status_code == 200


def test_inspect_failure_marks_failed_and_keeps_previous_result(client, tmp_path):
    project = _project(client)
    path = _write_xlsx(tmp_path / "book.xlsx")
    grant = _grant(client, path)
    f = _attach(client, project["id"], grant["grant_id"]).json()
    ok = _inspect(client, project["id"], f["id"])
    assert ok["status"] == "succeeded"
    good = client.get(f"{P}/{project['id']}/files/{f['id']}").json()

    path.write_bytes(b"this is not a zip file")
    job = _inspect(client, project["id"], f["id"])
    assert job["status"] == "failed" and job["error"]["code"] == "invalid_file"
    pf = client.get(f"{P}/{project['id']}/files/{f['id']}").json()
    assert pf["status"] == "failed"
    assert pf["sha256"] == good["sha256"]
    assert pf["latest_inspection_id"] == good["latest_inspection_id"]
    rec = client.get(f"{P}/{project['id']}/files/{f['id']}/inspection").json()
    assert rec["inspection_id"] == ok["result"]["inspection_id"]
    assert path.read_bytes() == b"this is not a zip file"


def test_unsupported_format_fails_job(client, tmp_path):
    project = _project(client)
    path = tmp_path / "bundle.zip"  # allowed as a grant (review packages), but not an inspectable format
    path.write_bytes(b"PK\x05\x06" + b"\x00" * 18)
    f = _attach(client, project["id"], _grant(client, path)["grant_id"]).json()
    job = _inspect(client, project["id"], f["id"])
    assert job["status"] == "failed" and job["error"]["code"] == "unsupported_format"
    assert client.get(f"{P}/{project['id']}/files/{f['id']}").json()["status"] == "failed"
    r = client.get(f"{P}/{project['id']}/files/{f['id']}/inspection")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_inspected"


def test_document_file_is_inspected_as_a_document(client, tmp_path):
    project = _project(client)
    path = tmp_path / "notes.md"
    path.write_text("# Notes\n\nSome text here.\n", encoding="utf-8")
    f = _attach(client, project["id"], _grant(client, path)["grant_id"]).json()
    job = _inspect(client, project["id"], f["id"])
    assert job["status"] == "succeeded", job
    insp = client.get(f"{P}/{project['id']}/files/{f['id']}/inspection").json()["inspection"]
    assert insp["format"] == "md" and insp["tables"] == []
    assert insp["document"]["headings"] == [{"level": 1, "text": "Notes"}]
    assert insp["document"]["word_count"] == 4


def test_max_import_size_applies(client, tmp_path):
    project, f, path = _setup_file(client, tmp_path)
    assert client.patch("/api/v1/settings", json={"max_import_mb": 1}).status_code == 200
    path.write_text("a,b\n" + "1,2\n" * 300_000, encoding="utf-8")  # > 1 MiB
    job = _inspect(client, project["id"], f["id"])
    assert job["status"] == "failed" and job["error"]["code"] == "file_too_large"


def test_detach_removes_inspections_but_not_original(client, tmp_path):
    project, f, path = _setup_file(client, tmp_path)
    assert _inspect(client, project["id"], f["id"])["status"] == "succeeded"
    before = path.read_bytes()
    assert client.delete(f"{P}/{project['id']}/files/{f['id']}").status_code == 200
    assert path.read_bytes() == before
    db = Path(client.app.state.settings.data_dir) / "projects" / project["id"] / "project.sqlite"
    with connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM file_inspections").fetchone()[0] == 0
    f2 = _attach(client, project["id"], f["grant_id"]).json()
    r = client.get(f"{P}/{project['id']}/files/{f2['id']}/inspection")
    assert r.status_code == 404


def test_cancelled_inspection_leaves_status_unchanged(services, tmp_path):
    from app.jobs.context import JobCancelled
    from app.models.core import FileGrantCreate, ProjectCreate

    project = services.projects.create(ProjectCreate(name="Cancel"))
    grant = services.grants.create(FileGrantCreate(path=str(_write_csv(tmp_path / "c.csv"))))
    f = services.project_files.attach(project.id, grant.grant_id)

    class _Ctx:
        def check_cancelled(self) -> None:
            raise JobCancelled()

        def report(self, *_a) -> None:
            pass

    with pytest.raises(JobCancelled):
        services.project_files._run_inspection(_Ctx(), project.id, f.id, grant.grant_id, 10, 10**9)
    after = services.project_files.get(project.id, f.id)
    assert after.status == "attached" and after.latest_inspection_id is None


def test_file_intelligence_engine_is_available(client):
    engines = {e["id"]: e for e in client.get("/api/v1/engines").json()}
    fi = engines["file_intelligence"]
    assert fi["status"] == "available" and "inspect_csv" in fi["capabilities"]
