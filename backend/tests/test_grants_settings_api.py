"""File grants and application settings."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.core.errors import NotFoundError

G = "/api/v1/files/grants"
S = "/api/v1/settings"


@pytest.fixture()
def files_dir(tmp_path: Path) -> Path:
    d = tmp_path / "user files"
    d.mkdir()
    return d


def _write(path: Path, size: int = 10) -> Path:
    path.write_bytes(b"a" * size)
    return path


# ---------------------------------------------------------------- grants
def test_valid_grant_accepted_without_path(client, services, files_dir):
    f = _write(files_dir / "Data.CSV", 123)
    r = client.post(G, json={"path": str(f)})
    assert r.status_code == 201, r.text
    body = r.json()
    assert set(body) == {"grant_id", "name", "extension", "size_bytes", "created_at"}
    assert str(files_dir) not in r.text and "path" not in body
    assert body["grant_id"].startswith("grt_") and len(body["grant_id"]) == 36
    assert body["name"] == "Data.CSV" and body["extension"] == "csv" and body["size_bytes"] == 123

    got = client.get(f"{G}/{body['grant_id']}")
    assert got.status_code == 200 and got.json() == body
    assert services.grants.resolve_grant(body["grant_id"]) == f.resolve()


@pytest.mark.parametrize("name", ["a.xlsx", "a.xlsm", "a.tsv", "a.json", "a.parquet", "a.zip", "a.md"])
def test_allowed_extensions(client, files_dir, name):
    assert client.post(G, json={"path": str(_write(files_dir / name))}).status_code == 201


def _assert_rejected(r, code: str) -> None:
    assert 400 <= r.status_code < 500, r.text
    assert r.json()["error"]["code"] == code


def test_nonexistent_path_rejected(client, files_dir):
    _assert_rejected(client.post(G, json={"path": str(files_dir / "missing.csv")}), "file_not_found")


def test_directory_rejected(client, files_dir):
    d = files_dir / "folder.csv"
    d.mkdir()
    _assert_rejected(client.post(G, json={"path": str(d)}), "not_a_regular_file")


@pytest.mark.parametrize("rel", ["data.csv", "./data.csv", "..\\data.csv", "\\data.csv"])
def test_relative_path_rejected(client, rel):
    _assert_rejected(client.post(G, json={"path": rel}), "path_not_absolute")


@pytest.mark.parametrize("name", ["evil.exe", "macro.xls", "noext", "script.ps1", "a.csv.bat"])
def test_disallowed_extension_rejected(client, files_dir, name):
    _assert_rejected(client.post(G, json={"path": str(_write(files_dir / name))}),
                     "extension_not_allowed")


def test_too_large_rejected(client, files_dir):
    assert client.patch(S, json={"max_import_mb": 1}).status_code == 200
    big = _write(files_dir / "big.csv", 1024 * 1024 + 1)
    _assert_rejected(client.post(G, json={"path": str(big)}), "file_too_large")
    ok = _write(files_dir / "ok.csv", 1024 * 1024)
    assert client.post(G, json={"path": str(ok)}).status_code == 201


def test_nul_byte_rejected(client, files_dir):
    r = client.post(G, json={"path": str(files_dir / "a\x00.csv")})
    assert 400 <= r.status_code < 500


def test_symlink_resolves_to_target(client, files_dir):
    target = _write(files_dir / "real.txt")
    link = files_dir / "link.csv"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this machine")
    # The extension check applies to the resolved target (.txt), not the link name.
    _assert_rejected(client.post(G, json={"path": str(link)}), "extension_not_allowed")


def test_unknown_or_malformed_grant_404(client):
    assert client.get(f"{G}/grt_{'0' * 32}").status_code == 404
    assert client.get(f"{G}/not-a-grant").status_code == 404


def test_resolve_grant_rechecks_existence(client, services, files_dir):
    f = _write(files_dir / "gone.csv")
    gid = client.post(G, json={"path": str(f)}).json()["grant_id"]
    f.unlink()
    with pytest.raises(NotFoundError) as exc:
        services.grants.resolve_grant(gid)
    assert exc.value.code == "grant_file_missing"


# ---------------------------------------------------------------- settings
def test_settings_defaults(client):
    assert client.get(S).json() == {"theme": "system", "default_preview_rows": 200,
                                    "max_import_mb": 500, "random_seed_default": 42}


def test_settings_partial_update_persists(client, app):
    r = client.patch(S, json={"theme": "dark", "default_preview_rows": 50})
    assert r.status_code == 200
    assert r.json() == {"theme": "dark", "default_preview_rows": 50, "max_import_mb": 500,
                        "random_seed_default": 42}
    client.patch(S, json={"random_seed_default": 7})
    got = client.get(S).json()
    assert got["theme"] == "dark" and got["random_seed_default"] == 7
    # A fresh service on the same catalog reads the persisted document.
    from app.storage.settings_store import SettingsService
    assert SettingsService(app.state.services.catalog).get().theme == "dark"


@pytest.mark.parametrize("patch", [
    {"default_preview_rows": 9}, {"default_preview_rows": 10_001}, {"max_import_mb": 0},
    {"max_import_mb": 10_001}, {"random_seed_default": -1}, {"theme": "neon"}, {"unknown": 1},
])
def test_settings_validation_bounds(client, patch):
    r = client.patch(S, json=patch)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_failed"
    assert client.get(S).json()["default_preview_rows"] == 200


def test_settings_null_means_unchanged(client):
    client.patch(S, json={"theme": "light"})
    assert client.patch(S, json={"theme": None}).json()["theme"] == "light"
