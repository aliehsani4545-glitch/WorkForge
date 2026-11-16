"""Project API: CRUD, archive filter, deletion to trash, path traversal and audit trail."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.errors import NotFoundError
from app.models.core import ProjectCreate

P = "/api/v1/projects"


def _create(client, name: str = "Alpha", description: str = "") -> dict:
    r = client.post(P, json={"name": name, "description": description})
    assert r.status_code == 201, r.text
    return r.json()


def _all_paths(root: Path) -> set[Path]:
    return set(root.rglob("*"))


def test_create_get_list_update(client, settings):
    p = _create(client, "Alpha", "first")
    assert p["id"].startswith("prj_") and len(p["id"]) == 20
    assert p["archived"] is False and p["file_count"] == 0
    folder = settings.data_dir / "projects" / p["id"]
    assert (folder / "project.sqlite").is_file()
    for sub in ("assets", "exports", "reports", "reviews"):
        assert (folder / sub).is_dir()

    assert client.get(f"{P}/{p['id']}").json() == p
    r = client.patch(f"{P}/{p['id']}", json={"description": "changed"})
    assert r.status_code == 200
    assert r.json()["description"] == "changed"
    assert r.json()["updated_at"] >= p["updated_at"]


def test_list_ordered_by_updated_at_desc(client):
    a = _create(client, "A")
    b = _create(client, "B")
    c = _create(client, "C")
    assert [p["id"] for p in client.get(P).json()] == [c["id"], b["id"], a["id"]]
    client.patch(f"{P}/{a['id']}", json={"description": "touch"})
    assert [p["id"] for p in client.get(P).json()] == [a["id"], c["id"], b["id"]]


@pytest.mark.parametrize("dup", ["Alpha", "ALPHA", "alpha", "  Alpha  "])
def test_duplicate_active_name_conflict(client, dup):
    _create(client, "Alpha")
    r = client.post(P, json={"name": dup})
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "conflict" and err["details"]["reason"] == "duplicate_project_name"


def test_duplicate_name_casefold_unicode(client):
    _create(client, "Straße")
    assert client.post(P, json={"name": "STRASSE"}).status_code == 409


def test_failed_duplicate_creates_no_folder(client, settings):
    _create(client, "Alpha")
    before = set((settings.data_dir / "projects").iterdir())
    client.post(P, json={"name": "alpha"})
    assert set((settings.data_dir / "projects").iterdir()) == before


def test_blank_name_rejected(client):
    assert client.post(P, json={"name": "   "}).status_code == 422
    assert client.post(P, json={"name": ""}).status_code == 422


def test_archive_filter_and_name_reuse(client):
    p = _create(client, "Alpha")
    r = client.patch(f"{P}/{p['id']}", json={"archived": True})
    assert r.json()["archived"] is True
    assert client.get(P).json() == []
    assert [x["id"] for x in client.get(P, params={"include_archived": "true"}).json()] == [p["id"]]
    # An archived name may be reused by a new active project...
    q = _create(client, "alpha")
    # ...but the archived one can then no longer be unarchived under the same name.
    r = client.patch(f"{P}/{p['id']}", json={"archived": False})
    assert r.status_code == 409
    assert client.patch(f"{P}/{p['id']}", json={"name": "Alpha 2", "archived": False}).status_code == 200
    assert {x["id"] for x in client.get(P).json()} == {p["id"], q["id"]}


def test_rename_onto_existing_name_conflicts(client):
    _create(client, "Alpha")
    b = _create(client, "Beta")
    assert client.patch(f"{P}/{b['id']}", json={"name": "ALPHA"}).status_code == 409


def test_get_unknown_project_404(client):
    r = client.get(f"{P}/prj_0000000000000000")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_delete_requires_exact_confirmation(client, settings):
    p = _create(client, "Alpha")
    for params in ({}, {"confirm": "alpha"}, {"confirm": "Alpha "}, {"confirm": "Beta"}):
        r = client.delete(f"{P}/{p['id']}", params=params)
        assert r.status_code == 422
        err = r.json()["error"]
        assert err["code"] == "confirmation_required"
    assert (settings.data_dir / "projects" / p["id"]).is_dir()
    assert client.get(f"{P}/{p['id']}").status_code == 200


def test_delete_moves_folder_to_trash(client, settings):
    p = _create(client, "Alpha")
    folder = settings.data_dir / "projects" / p["id"]
    r = client.delete(f"{P}/{p['id']}", params={"confirm": "Alpha"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "moved_to_trash"
    trashed = settings.data_dir / "trash" / body["trash_path_name"]
    assert body["trash_path_name"].startswith(p["id"] + "-")
    assert trashed.is_dir() and (trashed / "project.sqlite").is_file()
    assert not folder.exists()
    assert client.get(f"{P}/{p['id']}").status_code == 404
    # The name is free again.
    _create(client, "Alpha")


@pytest.mark.parametrize("bad", [
    "..%2Fx", "%2E%2E%2Fx", "prj_..%2F..%2F", "PRJ_0123456789ABCDEF", "prj_0123456789abcdef%0A",
    "prj_%2E%2E", "%2E%2E", "prj_0123456789abcde%5C..",
])
def test_path_traversal_ids_rejected(client, settings, bad):
    _create(client, "Alpha")
    outside_before = _all_paths(settings.data_dir.parent)
    for method, suffix, kw in [
        ("GET", "", {}), ("PATCH", "", {"json": {"description": "x"}}),
        ("DELETE", "", {"params": {"confirm": "Alpha"}}), ("GET", "/activity", {}),
        ("POST", "/backups", {}), ("GET", "/backups", {}),
    ]:
        r = client.request(method, f"{P}/{bad}{suffix}", **kw)
        assert r.status_code in (404, 405, 422), (method, bad, r.status_code)
    assert _all_paths(settings.data_dir.parent) == outside_before


@pytest.mark.parametrize("bad", ["../x", "prj_../../", "PRJ_0123456789ABCDEF", "..\\..\\x"])
def test_services_reject_traversal_ids_without_fs_access(services, settings, tmp_path, bad):
    before = _all_paths(tmp_path)
    for call in (lambda: services.projects.get(bad),
                 lambda: services.audit.record_audit(bad, "system", "x"),
                 lambda: services.audit.list_events(bad),
                 lambda: services.backups.create(bad),
                 lambda: services.backups.list(bad),
                 lambda: services.projects.move_to_trash(bad, "x")):
        with pytest.raises(NotFoundError):
            call()
    assert _all_paths(tmp_path) == before


def test_audit_events_recorded(client):
    p = _create(client, "Alpha")
    client.patch(f"{P}/{p['id']}", json={"name": "Alpha Two"})
    client.patch(f"{P}/{p['id']}", json={"archived": True})
    client.patch(f"{P}/{p['id']}", json={"archived": False})
    client.patch(f"{P}/{p['id']}", json={"description": ""})  # no change -> no event
    client.post(f"{P}/{p['id']}/backups")
    events = client.get(f"{P}/{p['id']}/activity").json()
    assert [e["action"] for e in events] == [
        "backup.created", "project.unarchived", "project.archived", "project.updated",
        "project.created"]
    assert events[3]["details"] == {"changed": ["name"], "previous_name": "Alpha"}
    assert all(e["project_id"] == p["id"] and e["actor"] == "user" for e in events)
    assert [e["action"] for e in client.get(f"{P}/{p['id']}/activity",
                                            params={"limit": 2}).json()] == [
        "backup.created", "project.unarchived"]


def test_record_audit_service(services):
    project = services.projects.create(ProjectCreate(name="Engine host"))
    ev = services.audit.record_audit(project.id, "system", "file.attached", target="grt_x",
                                     details={"rows": 3})
    assert ev.id > 0 and ev.details == {"rows": 3}
    latest = services.audit.list_events(project.id, limit=1)[0]
    assert latest == ev


def test_delete_with_missing_folder_removes_catalog_row(client, settings, tmp_path):
    p = _create(client, "Alpha")
    (settings.data_dir / "projects" / p["id"]).rename(tmp_path / "elsewhere")
    r = client.delete(f"{P}/{p['id']}", params={"confirm": "Alpha"})
    assert r.status_code == 200
    assert r.json() == {"status": "folder_missing", "trash_path_name": ""}
    assert client.get(f"{P}/{p['id']}").status_code == 404
