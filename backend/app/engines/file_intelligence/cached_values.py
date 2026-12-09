"""Cached formula results as stored in the file: WorkForge's one definition of a "missing cached value".

Excel stores the last computed result of a formula in the cell's ``<v>`` element. This module streams each
worksheet part of the package with ``xml.etree.ElementTree.iterparse`` (no openpyxl objects, constant memory per
row) and classifies every formula cell:

* ``cached_number`` / ``cached_zero``: a numeric result (zero is kept apart from "empty" and "unknown");
* ``cached_text`` / ``cached_empty_text``: a text result; ``""`` is an *empty text*, not an empty cell;
* ``cached_bool`` / ``cached_error``;
* ``missing_cache``: no stored result (for example the file was written by a program that does not calculate).

**Definition (used by every engine).** A formula cell has a *missing cached value* when the saved file holds no
result for it: no ``<v>`` element, or an empty ``<v>`` without a text type. Its result is **unknown** (never 0,
never empty). A formula whose stored result is *empty text* (``t="str"`` with an empty ``<v>``, written by Excel
for a formula that returns ``""``) has a known value, the empty text, and is **not** missing.

Why this module exists: openpyxl's ``data_only=True`` read returns ``None`` both for a missing ``<v>`` and for a
cached empty text, so "value is None" overcounts missing values. Engines that read values through openpyxl use
:func:`empty_text_formula_cells` to tell the two apart.

The workbook is opened as a zip archive for reading only; it is never written. Macros are never loaded.
"""

from __future__ import annotations

import posixpath
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from xml.etree.ElementTree import ParseError, iterparse

from openpyxl.utils import coordinate_to_tuple

NS_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
NS_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
NS_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
STATES = ("cached_number", "cached_zero", "cached_text", "cached_empty_text", "cached_bool", "cached_error",
          "missing_cache")
CANCEL_EVERY = 20_000
MISSING_DEFINITION = (
    "A formula cell has a missing cached value when the saved file holds no result for it; its result is unknown "
    "(never 0, never empty). A formula whose saved result is empty text (\"\") has a known value and is counted "
    "separately as 'empty text', not as missing.")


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


def _formula_states(zf: zipfile.ZipFile, part: str, counter: list[int],
                    cancel_check: Callable[[], None] | None) -> Iterator[tuple[tuple[int, int], str]]:
    """((row, col), state) for every formula cell of one worksheet part."""
    c_tag, f_tag, v_tag, row_tag = f"{NS_MAIN}c", f"{NS_MAIN}f", f"{NS_MAIN}v", f"{NS_MAIN}row"
    with zf.open(part) as fh:
        for _ev, el in iterparse(fh):
            if el.tag == c_tag:
                counter[0] += 1
                if cancel_check is not None and counter[0] % CANCEL_EVERY == 0:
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
                            yield rc, _state(el.get("t"), el.find(v_tag))
            elif el.tag == row_tag:
                el.clear()


def read_cached_states(path: Path, sheets: list[str], cancel_check: Callable[[], None] | None = None
                       ) -> dict[str, dict[tuple[int, int], str]]:
    """Sheet title -> {(row, col): state} for every formula cell. Sheets that cannot be read are left out."""
    out: dict[str, dict[tuple[int, int], str]] = {}
    with zipfile.ZipFile(path) as zf:
        parts = _sheet_parts(zf)
        names = set(zf.namelist())
        counter = [0]
        for sheet in sheets:
            part = parts.get(sheet)
            if part is None or part not in names:
                continue
            out[sheet] = dict(_formula_states(zf, part, counter, cancel_check))
    return out


def empty_text_formula_cells(path: Path, sheets: list[str] | None = None,
                             cancel_check: Callable[[], None] | None = None
                             ) -> dict[str, set[tuple[int, int]]] | None:
    """Sheet title -> {(row, col)} of formula cells whose cached result is empty text.

    Returns ``None`` when the package cannot be read as an Office Open XML workbook (callers then say that empty
    text could not be told apart from a missing value, instead of guessing).
    """
    try:
        with zipfile.ZipFile(path) as zf:
            parts = _sheet_parts(zf)
            names = set(zf.namelist())
            counter = [0]
            out: dict[str, set[tuple[int, int]]] = {}
            for sheet in (sheets if sheets is not None else list(parts)):
                part = parts.get(sheet)
                if part is None or part not in names:
                    continue
                out[sheet] = {rc for rc, st in _formula_states(zf, part, counter, cancel_check)
                              if st == "cached_empty_text"}
            return out
    except (zipfile.BadZipFile, KeyError, OSError, ParseError, ValueError):
        return None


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
