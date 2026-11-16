from __future__ import annotations

import io
import struct
import zipfile

import pytest

from app.core.errors import ValidationFailed
from app.engines.review_protocol.zip_reader import read_review_zip


def make_zip(members: dict[str, bytes], compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def patch_name(raw: bytes, placeholder: str, real: bytes) -> bytes:
    p = placeholder.encode()
    assert len(p) == len(real) and raw.count(p) == 2
    return raw.replace(p, real)


def _patch_u32(raw: bytes, signature: bytes, offset: int, value: int) -> bytes:
    data = bytearray(raw)
    pos = 0
    while (pos := data.find(signature, pos)) != -1:
        struct.pack_into("<I", data, pos + offset, value)
        pos += 4
    return bytes(data)


def _code(raw: bytes, **kw) -> str:
    with pytest.raises(ValidationFailed) as exc:
        read_review_zip(raw, **kw)
    return exc.value.code


def test_valid_zip_reads_json_and_md_only():
    raw = make_zip({"response.json": b'{"a":1}', "REPORT.MD": "# R\u00e9sum\u00e9".encode(), "dir/b.JSON": b"[]",
                    "image.png": b"\x89PNG", "script.py": b"import os", "dir/": b""})
    c = read_review_zip(raw)
    assert c.json_documents == {"response.json": b'{"a":1}', "dir/b.JSON": b"[]"}
    assert c.markdown == {"REPORT.MD": "# R\u00e9sum\u00e9"}
    assert sorted(c.ignored) == ["image.png", "script.py"]


def test_nested_depth_three_is_ignored():
    c = read_review_zip(make_zip({"a/b/c.json": b"{}", "a/b.json": b"{}"}))
    assert c.ignored == ["a/b/c.json"]
    assert list(c.json_documents) == ["a/b.json"]


def test_invalid_zip():
    assert _code(b"not a zip at all") == "invalid_zip"


def test_too_many_members():
    assert _code(make_zip({f"f{i}.json": b"{}" for i in range(51)})) == "too_many_members"


def test_high_ratio_member_is_a_bomb():
    assert _code(make_zip({"bomb.json": b"0" * (2 * 1024 * 1024)})) == "zip_bomb"


def test_declared_total_over_cap_is_a_bomb():
    raw = make_zip({"a.json": b"x" * 1000, "b.txt": b"y" * 1000}, zipfile.ZIP_STORED)
    assert _code(raw, max_total_uncompressed=1500) == "zip_bomb"


def test_lying_header_is_capped_and_rejected():
    content = b'{"a": "' + b"z" * 5000 + b'"}'
    raw = make_zip({"a.json": content}, zipfile.ZIP_STORED)
    # Declare 10 bytes uncompressed in both the local header (offset 22) and central directory (offset 24).
    raw = _patch_u32(raw, b"PK\x03\x04", 22, 10)
    raw = _patch_u32(raw, b"PK\x01\x02", 24, 10)
    assert _code(raw) in {"invalid_zip", "zip_bomb"}


def test_lying_header_deflated():
    raw = make_zip({"a.json": bytes(range(256)) * 200})
    raw = _patch_u32(raw, b"PK\x03\x04", 22, 100)
    raw = _patch_u32(raw, b"PK\x01\x02", 24, 100)
    assert _code(raw) in {"invalid_zip", "zip_bomb"}


@pytest.mark.parametrize("placeholder,real", [
    ("xx/x.json", b"../x.json"),
    ("Cx/x.json", b"C:/x.json"),
    ("xabs.json", b"/abs.json"),
    ("axb.json", b"a\\b.json"),
    ("anb.json", b"a\x00b.json"),
    ("a/xx/b.md", b"a/../b.md"),
])
def test_unsafe_member_paths(placeholder, real):
    raw = patch_name(make_zip({placeholder: b"{}"}), placeholder, real)
    assert _code(raw) == "unsafe_member_path"


def test_unsafe_path_in_ignored_member_still_rejects():
    raw = patch_name(make_zip({"ok.json": b"{}", "xx/evil.exe": b"MZ"}), "xx/evil.exe", b"../evil.exe")
    assert _code(raw) == "unsafe_member_path"


def test_encrypted_member():
    raw = bytearray(make_zip({"a.json": b"{}"}))
    pos = raw.find(b"PK\x01\x02")
    flags = struct.unpack_from("<H", raw, pos + 8)[0]
    struct.pack_into("<H", raw, pos + 8, flags | 0x1)
    assert _code(bytes(raw)) == "encrypted_member"


def test_markdown_must_be_utf8():
    assert _code(make_zip({"r.md": b"\xff\xfe"})) == "invalid_encoding"
