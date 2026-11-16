"""The exported OpenAPI contract must match the live application (ADR-006)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def test_openapi_contract_is_up_to_date():
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "export_openapi.py"), "--check"],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
