"""Load and validate WRP JSON Schemas from the local filesystem only.

Security: the ``referencing`` registry is populated exclusively from local
schema files, and ``retrieve`` refuses every other URI. A malicious document
therefore cannot make the validator fetch remote ``$ref`` targets.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.exceptions import NoSuchResource

SUPPORTED_MAJOR = 1
KNOWN_VERSIONS: tuple[str, ...] = ("1.0",)
LATEST_VERSION = "1.0"

DOCUMENT_SCHEMAS = {
    "review_package": "review_package.schema.json",
    "review_response": "review_response.schema.json",
    "verification_response": "verification_result.schema.json",
}


def schema_root() -> Path:
    override = os.environ.get("WORKFORGE_SCHEMA_DIR")
    if override:
        return Path(override)
    # backend/app/engines/review_protocol/schemas.py -> repo root is parents[4]
    return Path(__file__).resolve().parents[4] / "shared" / "schemas" / "wrp"


def version_dir(version: str) -> Path:
    if version not in KNOWN_VERSIONS:
        raise ValueError(f"Unsupported WRP version {version!r}")
    return schema_root() / version


def _refuse_remote(uri: str) -> Resource:
    raise NoSuchResource(ref=uri)


@lru_cache(maxsize=8)
def _registry(version: str) -> Registry:
    resources = []
    for path in sorted(version_dir(version).glob("*.schema.json")):
        contents = json.loads(path.read_text(encoding="utf-8"))
        resources.append((contents["$id"], Resource.from_contents(contents)))
    return Registry(retrieve=_refuse_remote).with_resources(resources)  # type: ignore[call-arg]


@lru_cache(maxsize=16)
def load_schema(document_type: str, version: str = LATEST_VERSION) -> dict[str, Any]:
    filename = DOCUMENT_SCHEMAS[document_type]
    return json.loads((version_dir(version) / filename).read_text(encoding="utf-8"))


def validator(document_type: str, version: str = LATEST_VERSION) -> Draft202012Validator:
    return Draft202012Validator(load_schema(document_type, version), registry=_registry(version))


def finding_validator(version: str = LATEST_VERSION) -> Draft202012Validator:
    """Validator for a single review-response finding (per-finding partial validation)."""
    schema = {"$ref": f"{load_schema('review_response', version)['$id']}#/$defs/finding"}
    return Draft202012Validator(schema, registry=_registry(version))


def is_supported_version(version: object) -> bool:
    if not isinstance(version, str) or "." not in version:
        return False
    major, _, _minor = version.partition(".")
    return major == str(SUPPORTED_MAJOR) and version in KNOWN_VERSIONS
