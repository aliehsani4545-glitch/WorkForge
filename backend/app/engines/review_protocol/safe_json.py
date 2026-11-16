"""Defensive JSON parsing for untrusted review files.

Imported review content is untrusted data. This parser:

* checks the payload size *before* decoding anything;
* accepts only UTF-8 (an optional BOM is stripped). ``json.loads(bytes)`` would
  silently auto-detect UTF-16/32, so we decode explicitly;
* pre-scans nesting depth iteratively (regex over brackets, skipping strings) so
  deeply nested input is rejected without touching Python's recursion limit;
* rejects duplicate object keys (ambiguous: which value is authoritative?);
* rejects NaN/Infinity/-Infinity and float literals that overflow to infinity
  (e.g. ``1e999``), which are not valid JSON numbers for interchange.

Error details never echo more than 200 characters of input.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

from app.core.errors import ValidationFailed

DEFAULT_MAX_BYTES = 20 * 1024 * 1024
DEFAULT_MAX_DEPTH = 64
_DETAIL_LIMIT = 200

# A JSON string literal (with escapes) or a structural bracket. Strings are matched so
# brackets inside them are not counted.
_TOKEN = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"|[\[\]{}]')


def truncate(text: object, limit: int = _DETAIL_LIMIT) -> str:
    s = text if isinstance(text, str) else str(text)
    return s if len(s) <= limit else s[: limit - 3] + "..."


class _DuplicateKey(Exception):
    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


class _NonFinite(Exception):
    def __init__(self, token: str) -> None:
        super().__init__(token)
        self.token = token


def _pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise _DuplicateKey(key)
        out[key] = value
    return out


def _reject_constant(token: str) -> Any:
    raise _NonFinite(token)


def _parse_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise _NonFinite(token)
    return value


def _max_depth(text: str, limit: int) -> int:
    """Return the maximum bracket depth, stopping early once ``limit`` is exceeded."""
    depth = 0
    deepest = 0
    for match in _TOKEN.finditer(text):
        ch = match.group()
        if ch in "[{":
            depth += 1
            if depth > deepest:
                deepest = depth
                if deepest > limit:
                    return deepest
        elif ch in "]}":
            depth -= 1
    return deepest


def decode_utf8(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as exc:
        raise ValidationFailed(
            "File is not valid UTF-8 text", code="invalid_encoding",
            details={"position": exc.start, "reason": truncate(exc.reason)},
        ) from None


def parse_untrusted_json(raw: bytes, *, max_bytes: int = DEFAULT_MAX_BYTES,
                         max_depth: int = DEFAULT_MAX_DEPTH) -> Any:
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise TypeError("parse_untrusted_json expects bytes")
    size = len(raw)
    if size > max_bytes:
        raise ValidationFailed(
            "File is too large", code="payload_too_large",
            details={"size_bytes": size, "max_bytes": max_bytes},
        )
    text = decode_utf8(bytes(raw))

    depth = _max_depth(text, max_depth)
    if depth > max_depth:
        raise ValidationFailed(
            "JSON nesting is too deep", code="nesting_too_deep",
            details={"max_depth": max_depth},
        )

    try:
        return json.loads(text, object_pairs_hook=_pairs_hook,
                          parse_constant=_reject_constant, parse_float=_parse_float)
    except _DuplicateKey as exc:
        raise ValidationFailed(
            "JSON object contains a duplicate key", code="duplicate_keys",
            details={"key": truncate(exc.key)},
        ) from None
    except _NonFinite as exc:
        raise ValidationFailed(
            "JSON contains a non-finite number (NaN or Infinity)", code="non_finite_number",
            details={"token": truncate(exc.token)},
        ) from None
    except json.JSONDecodeError as exc:
        raise ValidationFailed(
            "File is not valid JSON", code="invalid_json",
            details={"message": truncate(exc.msg), "line": exc.lineno, "column": exc.colno},
        ) from None
    except RecursionError:
        raise ValidationFailed(
            "JSON nesting is too deep", code="nesting_too_deep",
            details={"max_depth": max_depth},
        ) from None
    except ValueError as exc:  # e.g. integer digit limit (sys.set_int_max_str_digits)
        raise ValidationFailed(
            "File is not valid JSON", code="invalid_json",
            details={"message": truncate(exc)},
        ) from None
