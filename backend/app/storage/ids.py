"""Identifier generation and validation.

Every filesystem path that contains an identifier is derived from an ID that
has passed :func:`is_project_id`. ``re.fullmatch`` is used deliberately: a
pattern ending in ``$`` with ``re.match`` would accept a trailing newline.
"""

from __future__ import annotations

import re
import secrets

PROJECT_ID_RE = re.compile(r"prj_[0-9a-f]{16}")
GRANT_ID_RE = re.compile(r"grt_[0-9a-f]{32}")


def new_project_id() -> str:
    return "prj_" + secrets.token_hex(8)


def new_grant_id() -> str:
    return "grt_" + secrets.token_hex(16)


def new_job_id() -> str:
    return "job_" + secrets.token_hex(16)


def is_project_id(value: object) -> bool:
    return isinstance(value, str) and PROJECT_ID_RE.fullmatch(value) is not None


def is_grant_id(value: object) -> bool:
    return isinstance(value, str) and GRANT_ID_RE.fullmatch(value) is not None
