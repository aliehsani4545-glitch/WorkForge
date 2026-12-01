"""Backup restore: never overwrites, verifies the archive, refuses unsafe or newer backups."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

from tests.test_results_api import _create

P = "/api/v1/projects"


def _project_with_data(client, services, name: str = "Ward plan") -> str:
    pid = client.post(P, json={"name": name, "description": "Restore test"}).json()["id"]
    services.results.record(pid, _create(), {"rows": [1, 2]})
    return pid


def _backup(client, pid: str) -> dict:
    r = client.post(f"{P}/{pid}/backups")
    assert r.status_code == 201, r.text
    return r.json()


def _results(client, pid: str) -> list[dict]:
    return client.get(f"{P}/{pid}/results").json()


def _rewrite(settings, backup_id: str, mutate) -> None:
    """Rebuild a backup archive through ``mutate(src_zip, dst_zip)`` and re-sign its sidecar (simulates an
    archive that is internally unsafe but whose manifest checksum matches)."""
    folder = settings.data_dir / "backups"
    archive, sidecar = folder / f"{backup_id}.zip", folder / f"{backup_id}.json"
    tmp = folder / "rewrite.zip"
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(tmp, "w") as dst:
        mutate(src, dst)
    tmp.replace(archive)
    info = json.loads(sidecar.read_text(encoding="utf-8"))
    info["sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
    sidecar.write_text(json.dumps(info), encoding="utf-8")


def test_restore_as_copy_when_the_project_exists(client, services):
    pid = _project_with_data(client, services)
    b = _backup(client, pid)
    r = client.post(f"/api/v1/backups/{b['backup_id']}/restore")
    assert r.status_code == 201, r.text
    restored = r.json()
    assert restored["id"] != pid and restored["name"].startswith("Ward plan (restored ")
    assert restored["description"] == "Restore test"
    assert [x["id"] for x in _results(client, restored["id"])] == [x["id"] for x in _results(client, pid)]
    actions = [e["action"] for e in client.get(f"{P}/{restored['id']}/activity").json()]
    assert "project.restored" in actions
    assert "backup.restored_as_copy" in [e["action"] for e in client.get(f"{P}/{pid}/activity").json()]
    # Restoring the same backup twice gives a numbered name, never an overwrite.
    again = client.post(f"/api/v1/backups/{b['backup_id']}/restore").json()
    assert again["id"] not in (pid, restored["id"]) and again["name"].endswith("(2)")


def test_restore_under_the_original_id_after_deletion(client, services):
    pid = _project_with_data(client, services, "Deleted later")
    b = _backup(client, pid)
    before = _results(client, pid)
    assert client.delete(f"{P}/{pid}", params={"confirm": "Deleted later"}).status_code == 200
    assert client.get(f"{P}/{pid}").status_code == 404
    listed = client.get("/api/v1/backups").json()
    assert b["backup_id"] in [x["backup_id"] for x in listed]  # still listed without its project
    restored = client.post(f"/api/v1/backups/{b['backup_id']}/restore", json={"name": "Back again"}).json()
    assert restored["id"] == pid and restored["name"] == "Back again"
    assert _results(client, pid) == before


def test_tampered_archive_is_refused(client, services, settings):
    pid = _project_with_data(client, services)
    b = _backup(client, pid)
    archive = settings.data_dir / "backups" / f"{b['backup_id']}.zip"
    archive.write_bytes(archive.read_bytes() + b"tampered")
    r = client.post(f"/api/v1/backups/{b['backup_id']}/restore")
    assert r.status_code == 422 and r.json()["error"]["code"] == "backup_corrupt"
    assert len(client.get(P).json()) == 1  # nothing was created


def test_path_traversal_member_is_refused(client, services, settings):
    pid = _project_with_data(client, services)
    b = _backup(client, pid)

    def add_traversal(src, dst):
        for m in src.infolist():
            dst.writestr(m, src.read(m))
        dst.writestr("../escaped.txt", "x")

    _rewrite(settings, b["backup_id"], add_traversal)
    r = client.post(f"/api/v1/backups/{b['backup_id']}/restore")
    assert r.status_code == 422 and r.json()["error"]["code"] == "backup_unsafe"
    assert not (settings.data_dir / "projects" / "escaped.txt").exists()
    assert not (settings.data_dir / "escaped.txt").exists()


def test_backup_from_a_newer_schema_is_refused(client, services, settings, tmp_path):
    pid = _project_with_data(client, services)
    b = _backup(client, pid)

    def newer_schema(src, dst):
        for m in src.infolist():
            data = src.read(m)
            if m.filename == "project.sqlite":
                db = Path(tmp_path) / "p.sqlite"
                db.write_bytes(data)
                with closing(sqlite3.connect(db)) as conn:
                    conn.execute("PRAGMA user_version = 999")
                data = db.read_bytes()
            dst.writestr(m, data)

    _rewrite(settings, b["backup_id"], newer_schema)
    r = client.post(f"/api/v1/backups/{b['backup_id']}/restore")
    assert r.status_code == 422 and r.json()["error"]["code"] == "backup_too_new"
    leftovers = [p.name for p in (settings.data_dir / "projects").iterdir() if p.name.startswith(".restore-")]
    assert leftovers == []


def test_unknown_backup(client):
    assert client.post("/api/v1/backups/prj_0000000000000000-20260101T000000000000Z/restore").status_code == 404
    assert client.post("/api/v1/backups/..%2F..%2Fetc/restore").status_code == 404
