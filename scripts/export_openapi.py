"""Export the backend OpenAPI document to shared/contracts/openapi.json.

Usage (from repo root):
    backend/.venv/Scripts/python.exe scripts/export_openapi.py          # write
    backend/.venv/Scripts/python.exe scripts/export_openapi.py --check  # fail on drift

Then regenerate TypeScript types with: npm run gen:api-types
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))

from app.app_factory import create_app  # noqa: E402
from app.core.config import Settings  # noqa: E402

OUT = REPO / "shared" / "contracts" / "openapi.json"


def build_document() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(Settings(data_dir=Path(tmp), token="x" * 32))
        doc = app.openapi()
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    doc = build_document()
    if args.check:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != doc:
            print("shared/contracts/openapi.json is out of date: run scripts/export_openapi.py")
            return 1
        print("OpenAPI contract up to date")
        return 0
    OUT.write_text(doc, encoding="utf-8", newline="\n")
    print(f"Wrote {OUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
