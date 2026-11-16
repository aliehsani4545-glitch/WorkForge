"""In-memory, defensive reader for review ZIP archives.

Nothing is ever extracted to disk. Only ``*.json`` and ``*.md`` members at
depth <= 2 are read; everything else is listed as ignored and never
decompressed.

Rejections (``ValidationFailed`` codes):

* ``invalid_zip``: not a ZIP, corrupt, or a member's data does not match its
  header (CRC/size mismatch, which is also how a lying size header surfaces);
* ``too_many_members``;
* ``zip_bomb``: the sum of declared uncompressed sizes exceeds the cap, a member's
  declared compression ratio exceeds ``max_ratio``, or the bytes actually read
  exceed the declared size or the cap (capped read loop);
* ``unsafe_member_path``: absolute paths, drive letters / ``:``, ``..`` segments,
  backslashes, NUL bytes, or empty names;
* ``duplicate_member_name``: the same name appears twice (ambiguous);
* ``encrypted_member``;
* ``invalid_encoding``: a Markdown member is not UTF-8.

Notes: ``zipfile`` rewrites ``\\`` to ``/`` (on Windows) and truncates names at
NUL in ``ZipInfo.filename``, so path checks run on ``orig_filename``. The ratio
check only applies to members whose declared size exceeds ``RATIO_FLOOR_BYTES``,
so tiny, highly repetitive files are not flagged.
"""

from __future__ import annotations

import io
import zipfile
import zlib
from dataclasses import dataclass, field

from app.core.errors import ValidationFailed
from app.engines.review_protocol.safe_json import decode_utf8, truncate

DEFAULT_MAX_MEMBERS = 50
DEFAULT_MAX_TOTAL_UNCOMPRESSED = 50 * 1024 * 1024
DEFAULT_MAX_RATIO = 100
RATIO_FLOOR_BYTES = 64 * 1024
MAX_MEMBER_DEPTH = 2
_CHUNK = 64 * 1024


@dataclass
class ZipContents:
    json_documents: dict[str, bytes] = field(default_factory=dict)
    markdown: dict[str, str] = field(default_factory=dict)
    ignored: list[str] = field(default_factory=list)


def _unsafe_reason(name: str) -> str | None:
    if not name:
        return "empty name"
    if "\x00" in name:
        return "NUL byte"
    if "\\" in name:
        return "backslash"
    if ":" in name:
        return "drive letter or colon"
    if name.startswith("/"):
        return "absolute path"
    if any(seg == ".." for seg in name.split("/")):
        return "parent directory segment"
    return None


def _member_kind(name: str) -> str | None:
    lower = name.lower()
    if lower.endswith(".json"):
        return "json"
    if lower.endswith(".md"):
        return "md"
    return None


def _read_capped(zf: zipfile.ZipFile, info: zipfile.ZipInfo, remaining_budget: int) -> bytes:
    """Read one member, never accepting more than its declared size or the remaining budget."""
    limit = min(info.file_size, remaining_budget)
    buf = bytearray()
    try:
        with zf.open(info, "r") as fh:
            while True:
                chunk = fh.read(min(_CHUNK, limit - len(buf) + 1))
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > limit:
                    raise ValidationFailed(
                        "Archive member is larger than allowed", code="zip_bomb",
                        details={"member": truncate(info.filename), "limit_bytes": limit},
                    )
    except ValidationFailed:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, NotImplementedError, ValueError) as exc:
        raise ValidationFailed(
            "Archive member data is corrupt or does not match its header", code="invalid_zip",
            details={"member": truncate(info.filename), "reason": truncate(exc)},
        ) from None
    return bytes(buf)


def read_review_zip(raw: bytes, *, max_members: int = DEFAULT_MAX_MEMBERS,
                    max_total_uncompressed: int = DEFAULT_MAX_TOTAL_UNCOMPRESSED,
                    max_ratio: int = DEFAULT_MAX_RATIO) -> ZipContents:
    try:
        zf = zipfile.ZipFile(io.BytesIO(bytes(raw)), "r")
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, ValueError, NotImplementedError) as exc:
        raise ValidationFailed("File is not a valid ZIP archive", code="invalid_zip",
                               details={"reason": truncate(exc)}) from None

    with zf:
        infos = zf.infolist()
        if len(infos) > max_members:
            raise ValidationFailed("Archive has too many members", code="too_many_members",
                                   details={"members": len(infos), "max_members": max_members})

        seen: set[str] = set()
        declared_total = 0
        for info in infos:
            reason = _unsafe_reason(info.orig_filename)
            if reason is None and info.filename != info.orig_filename:
                reason = "name altered by normalisation"
            if reason:
                raise ValidationFailed("Archive contains an unsafe member path", code="unsafe_member_path",
                                       details={"member": truncate(repr(info.orig_filename)), "reason": reason})
            if info.filename in seen:
                raise ValidationFailed("Archive contains duplicate member names", code="duplicate_member_name",
                                       details={"member": truncate(info.filename)})
            seen.add(info.filename)
            if info.flag_bits & 0x1:
                raise ValidationFailed("Archive contains an encrypted member", code="encrypted_member",
                                       details={"member": truncate(info.filename)})
            if info.is_dir():
                continue
            declared_total += info.file_size
            if info.file_size > RATIO_FLOOR_BYTES and info.file_size > max_ratio * max(info.compress_size, 1):
                raise ValidationFailed(
                    "Archive member has a suspicious compression ratio", code="zip_bomb",
                    details={"member": truncate(info.filename), "file_size": info.file_size,
                             "compress_size": info.compress_size, "max_ratio": max_ratio},
                )
        if declared_total > max_total_uncompressed:
            raise ValidationFailed("Archive uncompressed size exceeds the limit", code="zip_bomb",
                                   details={"declared_bytes": declared_total,
                                            "max_total_uncompressed": max_total_uncompressed})

        out = ZipContents()
        budget = max_total_uncompressed
        for info in infos:
            if info.is_dir():
                continue
            name = info.filename
            kind = _member_kind(name)
            if kind is None or len(name.split("/")) > MAX_MEMBER_DEPTH:
                out.ignored.append(name)
                continue
            data = _read_capped(zf, info, budget)
            budget -= len(data)
            if kind == "json":
                out.json_documents[name] = data
            else:
                try:
                    out.markdown[name] = decode_utf8(data)
                except ValidationFailed as exc:
                    raise ValidationFailed(exc.message, code=exc.code,
                                           details={"member": truncate(name), **(exc.details or {})}) from None
        return out
