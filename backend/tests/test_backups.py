"""Project backups: ZIP contents, SQLite snapshot consistency and checksums."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

P = "/api/v1/projects"


def test_backup_zip_contains_consistent_project_db(client, settings, tmp_path):
    p = client.post(P, json={"name": "Alpha"}).json()
    client.patch(f"{P}/{p['id']}", json={"description": "x"})
    (settings.data_dir / "projects" / p["id"] / "assets" / "note.md").write_text("hello")

    r = client.post(f"{P}/{p['id']}/backups")
    assert r.status_code == 201, r.text
    info = r.json()
    assert info["project_id"] == p["id"] and info["backup_id"].startswith(p["id"] + "-")
    archive = settings.data_dir / "backups" / f"{info['backup_id']}.zip"
    assert archive.is_file()
    assert info["size_bytes"] == archive.stat().st_size
    assert info["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()

    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
        assert "project.sqlite" in names and "assets/note.md" in names
        assert {"exports/", "reports/", "reviews/"} <= names
        assert not any(n.endswith(("-wal", "-shm")) for n in names)
        manifest = json.loads(zf.read("workforge-backup.json"))
        assert manifest["project"]["name"] == "Alpha"
        out = tmp_path / "extract"
        zf.extract("project.sqlite", out)

    with closing(sqlite3.connect(out / "project.sqlite")) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        actions = [r[0] for r in conn.execute("SELECT action FROM audit_events ORDER BY id")]
    assert actions == ["project.created", "project.updated"]


def test_backup_list_and_audit(client):
    p = client.post(P, json={"name": "Alpha"}).json()
    first = client.post(f"{P}/{p['id']}/backups").json()
    second = client.post(f"{P}/{p['id']}/backups").json()
    assert first["backup_id"] != second["backup_id"]
    listed = client.get(f"{P}/{p['id']}/backups").json()
    assert [b["backup_id"] for b in listed] == [second["backup_id"], first["backup_id"]]
    events = client.get(f"{P}/{p['id']}/activity").json()
    assert [e["action"] for e in events[:2]] == ["backup.created", "backup.created"]
    assert events[0]["target"] == second["backup_id"]


def test_backups_are_per_project(client):
    a = client.post(P, json={"name": "A"}).json()
    b = client.post(P, json={"name": "B"}).json()
    client.post(f"{P}/{a['id']}/backups")
    assert client.get(f"{P}/{b['id']}/backups").json() == []


def test_backup_unknown_project_404(client, settings):
    assert client.post(f"{P}/prj_0000000000000000/backups").status_code == 404
    assert client.get(f"{P}/prj_0000000000000000/backups").status_code == 404
    assert list(Path(settings.data_dir / "backups").glob("*.zip")) == []
