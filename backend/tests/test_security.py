from __future__ import annotations

import pytest

from app.core.config import Settings

URL = "/api/v1/system/health"


def test_missing_token_rejected(raw_client):
    r = raw_client.get(URL)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_wrong_token_rejected(raw_client):
    r = raw_client.get(URL, headers={"Authorization": "Bearer " + "x" * 43})
    assert r.status_code == 401


def test_wrong_scheme_rejected(raw_client, token):
    r = raw_client.get(URL, headers={"Authorization": f"Basic {token}"})
    assert r.status_code == 401


def test_origin_header_rejected_even_with_token(client):
    r = client.get(URL, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "origin_rejected"


@pytest.mark.parametrize("host", ["evil.example", "evil.example:1234", "127.0.0.1.evil.example"])
def test_non_loopback_host_rejected(client, host):
    r = client.get(URL, headers={"Host": host})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "host_rejected"


@pytest.mark.parametrize("host", ["127.0.0.1:5000", "localhost:5000", "127.0.0.1"])
def test_loopback_host_accepted(client, host):
    assert client.get(URL, headers={"Host": host}).status_code == 200


def test_short_token_refused(tmp_path):
    with pytest.raises(ValueError):
        Settings(data_dir=tmp_path, token="short")


def test_unauthenticated_unknown_route_does_not_leak_404(raw_client):
    # Auth runs before routing: unauthenticated callers learn nothing about routes.
    assert raw_client.get("/api/v1/nope").status_code == 401
