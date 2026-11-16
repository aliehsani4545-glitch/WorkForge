"""Integration tests for the real backend process handshake and lifecycle."""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _spawn(tmp_path: Path, token: str) -> subprocess.Popen:
    env = {**os.environ, "WORKFORGE_TOKEN": token, "PYTHONUNBUFFERED": "1"}
    return subprocess.Popen(
        [sys.executable, "-m", "app", "--data-dir", str(tmp_path / "data")],
        cwd=BACKEND_DIR, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _read_ready(proc: subprocess.Popen, timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    assert proc.stdout is not None
    while time.monotonic() < deadline:
        line = proc.stdout.readline()
        if not line:
            if proc.poll() is not None:
                raise AssertionError(f"backend exited early: {proc.stderr.read().decode()}")
            continue
        msg = json.loads(line)
        if msg.get("event") == "ready":
            return msg
    raise AssertionError("no ready line")


def _wait_exit(proc: subprocess.Popen, timeout: float = 15.0) -> int:
    try:
        return proc.wait(timeout=timeout)
    finally:
        if proc.poll() is None:
            proc.kill()


@pytest.fixture()
def token() -> str:
    return secrets.token_urlsafe(32)


def test_ready_line_health_and_api_shutdown(tmp_path, token):
    proc = _spawn(tmp_path, token)
    try:
        ready = _read_ready(proc)
        assert isinstance(ready["port"], int) and ready["port"] > 0
        base = f"http://127.0.0.1:{ready['port']}/api/v1"
        h = {"Authorization": f"Bearer {token}"}
        r = httpx.get(f"{base}/system/health", headers=h, timeout=5)
        assert r.status_code == 200 and r.json()["pid"] == ready["pid"]
        assert httpx.get(f"{base}/system/health", timeout=5).status_code == 401
        assert httpx.post(f"{base}/system/shutdown", headers=h, timeout=5).status_code == 202
        assert _wait_exit(proc) == 0
    finally:
        if proc.poll() is None:
            proc.kill()


def test_exits_when_stdin_closes(tmp_path, token):
    """Parent crash simulation: closing stdin must terminate the backend."""
    proc = _spawn(tmp_path, token)
    try:
        _read_ready(proc)
        assert proc.stdin is not None
        proc.stdin.close()
        assert _wait_exit(proc) == 0
    finally:
        if proc.poll() is None:
            proc.kill()


def test_refuses_to_start_without_token(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "WORKFORGE_TOKEN"}
    r = subprocess.run([sys.executable, "-m", "app", "--data-dir", str(tmp_path)], cwd=BACKEND_DIR,
                       env=env, capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
    assert r.returncode == 2
