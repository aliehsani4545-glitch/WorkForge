from __future__ import annotations

import pytest

from app.core.errors import ValidationFailed
from app.engines.review_protocol.safe_json import parse_untrusted_json


def _code(raw: bytes, **kw) -> str:
    with pytest.raises(ValidationFailed) as exc:
        parse_untrusted_json(raw, **kw)
    return exc.value.code


def test_valid_and_bom():
    assert parse_untrusted_json(b'{"a": [1, 2.5, "x"]}') == {"a": [1, 2.5, "x"]}
    assert parse_untrusted_json(b'\xef\xbb\xbf{"a": 1}') == {"a": 1}


def test_payload_too_large_checked_before_decoding():
    # Invalid UTF-8 but too large: size wins, so decoding never happened.
    assert _code(b"\xff" * 101, max_bytes=100) == "payload_too_large"


@pytest.mark.parametrize("raw", [b'\xff\xfe{\x00}\x00', b'{"a": "\xc3"}', '{"a":1}'.encode("utf-16")])
def test_invalid_encoding(raw):
    assert _code(raw) == "invalid_encoding"


@pytest.mark.parametrize("raw", [b"{", b"", b"{'a': 1}", b'{"a": 1,}', b"[1] [2]"])
def test_invalid_json(raw):
    assert _code(raw) == "invalid_json"


def test_duplicate_keys():
    assert _code(b'{"a": 1, "b": {"c": 1, "c": 2}}') == "duplicate_keys"


@pytest.mark.parametrize("raw", [b'{"a": NaN}', b'[Infinity]', b'[-Infinity]', b'[1e999]', b'[-1e999]'])
def test_non_finite(raw):
    assert _code(raw) == "non_finite_number"


def test_deep_nesting_10k_levels_does_not_crash():
    assert _code(b"[" * 10_000 + b"]" * 10_000) == "nesting_too_deep"
    assert _code(b'{"a":' * 10_000 + b"1" + b"}" * 10_000) == "nesting_too_deep"


def test_brackets_inside_strings_do_not_count():
    doc = b'{"a": "' + b"[" * 1000 + b'\\"{{"}'
    assert parse_untrusted_json(doc) == {"a": "[" * 1000 + '"{{'}


def test_depth_limit_boundary():
    assert parse_untrusted_json(b"[" * 64 + b"]" * 64, max_depth=64)
    assert _code(b"[" * 65 + b"]" * 65, max_depth=64) == "nesting_too_deep"


def test_details_are_truncated():
    key = "k" * 5000
    with pytest.raises(ValidationFailed) as exc:
        parse_untrusted_json(f'{{"{key}": 1, "{key}": 2}}'.encode())
    assert len(exc.value.details["key"]) <= 200
