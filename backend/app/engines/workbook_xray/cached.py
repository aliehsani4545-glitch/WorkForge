"""Cached formula results as stored in the file (read-only XML pass; nothing is evaluated).

Excel stores the last computed result of a formula in the cell's ``<v>`` element. A formula cell *without* that
element has no cached value: its result is **unknown** (never 0 and never empty). This module streams each
worksheet part of the package with ``xml.etree.ElementTree.iterparse`` (no openpyxl objects, constant memory per
row) and classifies every formula cell:

* ``cached_number`` / ``cached_zero``: a numeric result (zero is kept apart from "empty" and "unknown");
* ``cached_text`` / ``cached_empty_text``: a text result; ``""`` is an *empty text*, not an empty cell;
* ``cached_bool`` / ``cached_error``;
* ``missing_cache``: no stored result (for example the file was written by a program that does not calculate).

The workbook is opened as a zip archive for reading only; it is never written. Macros are never loaded.
"""

from __future__ import annotations

import posixpath
import zipfile
from collections.abc import Callable
from pathlib import Path
from xml.etree.ElementTree import iterparse

from openpyxl.utils import coordinate_to_tuple

NS_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
NS_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
NS_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
STATES = ("cached_number", "cached_zero", "cached_text", "cached_empty_text", "cached_bool", "cached_error",
          "missing_cache")
CANCEL_EVERY = 20_000


def _sheet_parts(zf: zipfile.ZipFile) -> dict[str, str]:
    """Sheet title -> part name inside the package."""
    rels: dict[str, str] = {}
    with zf.open("xl/_rels/workbook.xml.rels") as fh:
        for _ev, el in iterparse(fh):
            if el.tag == f"{NS_PKG_REL}Relationship":
                target = el.get("Target") or ""
                if target.startswith("/"):
                    part = target.lstrip("/")
                else:
                    part = posixpath.normpath(posixpath.join("xl", target))
                rels[el.get("Id") or ""] = part
    out: dict[str, str] = {}
    with zf.open("xl/workbook.xml") as fh:
        for _ev, el in iterparse(fh):
            if el.tag == f"{NS_MAIN}sheet":
                rid = el.get(f"{NS_REL}id")
                if rid in rels:
                    out[el.get("name") or ""] = rels[rid]
    return out


def read_cached_states(path: Path, sheets: list[str], cancel_check: Callable[[], None] | None = None
                       ) -> dict[str, dict[tuple[int, int], str]]:
    """Sheet title -> {(row, col): state} for every formula cell. Sheets that cannot be read are left out."""
    out: dict[str, dict[tuple[int, int], str]] = {}
    with zipfile.ZipFile(path) as zf:
        parts = _sheet_parts(zf)
        names = set(zf.namelist())
        count = 0
        for sheet in sheets:
            part = parts.get(sheet)
            if part is None or part not in names:
                continue
            states: dict[tuple[int, int], str] = {}
            c_tag, f_tag, v_tag, row_tag = f"{NS_MAIN}c", f"{NS_MAIN}f", f"{NS_MAIN}v", f"{NS_MAIN}row"
            with zf.open(part) as fh:
                for _ev, el in iterparse(fh):
                    if el.tag == c_tag:
                        count += 1
                        if cancel_check is not None and count % CANCEL_EVERY == 0:
                            cancel_check()
                        f = el.find(f_tag)
                        if f is not None:
                            ref = el.get("r")
                            if ref:
                                try:
                                    rc = coordinate_to_tuple(ref)
                                except (ValueError, TypeError):
                                    rc = None
                                if rc is not None:
                                    states[rc] = _state(el.get("t"), el.find(v_tag))
                    elif el.tag == row_tag:
                        el.clear()
            out[sheet] = states
    return out


def _state(t: str | None, v) -> str:  # type: ignore[no-untyped-def]
    if v is None:
        return "missing_cache"
    text = v.text or ""
    if t == "e":
        return "cached_error"
    if t == "b":
        return "cached_bool"
    if t in ("str", "s", "inlineStr"):
        return "cached_empty_text" if text == "" else "cached_text"
    if text == "":
        return "missing_cache"
    try:
        return "cached_zero" if float(text) == 0 else "cached_number"
    except ValueError:
        return "cached_text"
