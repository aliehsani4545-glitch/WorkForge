"""Parsing of single reference operands (as produced by openpyxl's Tokenizer).

A RANGE operand such as ``'O''Brien'!$A$1:B2`` is split into an optional
sheet / external-workbook prefix and a target, then classified as one of the
contract's :class:`~app.models.xray.Reference` kinds.

Classification order for the target (after the prefix):

1. contains ``#REF!``                        -> ``error``
2. matches a defined name in scope           -> ``named``
3. A1 cell / range / whole column / whole row -> ``cell`` / ``range`` /
   ``whole_column`` / ``whole_row`` (coordinates beyond Excel's grid are kept
   and marked ``out_of_bounds``)
4. contains ``[`` or matches a table name    -> ``structured``
5. anything else                             -> ``named`` (possibly undefined)

A prefix containing ``[...]`` (``[1]Sheet1!A1``,
``'C:\\dir\\[Book.xlsx]Sheet'!A1``) makes the reference ``external``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from openpyxl.utils import column_index_from_string

from app.models.xray import Reference

MAX_ROW = 1_048_576
MAX_COL = 16_384  # XFD

_CELL_RE = re.compile(r"^(\$?)([A-Za-z]{1,3})(\$?)([1-9][0-9]{0,6})$")
_COL_RE = re.compile(r"^(\$?)([A-Za-z]{1,3})$")
_ROW_RE = re.compile(r"^(\$?)([1-9][0-9]{0,6})$")
_UNQUOTED_PREFIX_RE = re.compile(r"^(\[[^\]]*\])?([^!\[\]']*)!(.*)$", re.S)
_EXTERNAL_IN_PREFIX_RE = re.compile(r"^(.*?)\[([^\]]*)\](.*)$", re.S)
_SECOND_PREFIX_RE = re.compile(r":(?:'(?:[^']|'')*'|[^:!'\[\]]+)!")
NAME_RE = re.compile(r"^[A-Za-z_\\][A-Za-z0-9_.\\?]*$")


@dataclass(frozen=True)
class CellPart:
    """One A1 endpoint. ``col``/``row`` are None for whole-row / whole-column parts."""

    col: int | None
    row: int | None
    col_abs: bool = False
    row_abs: bool = False


@dataclass
class NameContext:
    """What the parser needs to know about the workbook (all keys lower-case)."""

    sheets: dict[str, str] = field(default_factory=dict)          # lower -> title
    workbook_names: set[str] = field(default_factory=set)
    sheet_names: dict[str, set[str]] = field(default_factory=dict)  # sheet lower -> names
    tables: set[str] = field(default_factory=set)
    # parse_reference memo for this workbook: (raw, formula_sheet) -> ParsedRef (treated as immutable)
    ref_cache: dict[tuple[str, str], "ParsedRef"] = field(default_factory=dict, repr=False, compare=False)

    def is_defined_name(self, name: str, formula_sheet: str, target_sheet: str | None) -> bool:
        key = name.lower()
        scope = (target_sheet or formula_sheet).lower()
        if key in self.sheet_names.get(scope, ()):
            return True
        return key in self.workbook_names  # 'Sheet1!GlobalName' falls back to workbook scope


@dataclass
class ParsedRef:
    raw: str
    kind: str
    sheet: str | None = None                 # as written (unquoted, unescaped)
    target: str | None = None
    external_workbook: str | None = None
    prefix: str = ""                         # original prefix incl. '!' (for normalisation)
    parts: tuple[CellPart, ...] = ()          # 1 part (cell) or 2 parts (range / col / row)
    out_of_bounds: bool = False

    def model(self) -> Reference:
        return Reference(raw=self.raw, kind=self.kind, sheet=self.sheet, target=self.target,  # type: ignore[arg-type]
                         external_workbook=self.external_workbook)

    def bounds(self) -> tuple[int, int, int, int] | None:
        """(min_col, min_row, max_col, max_row) in grid coordinates, whole rows/columns spanning the grid."""
        if self.kind == "cell":
            p = self.parts[0]
            return p.col, p.row, p.col, p.row  # type: ignore[return-value]
        if self.kind in ("range", "whole_column", "whole_row"):
            a, b = self.parts
            c1, c2 = (a.col, b.col) if a.col is not None else (1, MAX_COL)
            r1, r2 = (a.row, b.row) if a.row is not None else (1, MAX_ROW)
            return min(c1, c2), min(r1, r2), max(c1, c2), max(r1, r2)  # type: ignore[type-var]
        return None


def _parse_cell(text: str) -> CellPart | None:
    m = _CELL_RE.match(text)
    if not m:
        return None
    return CellPart(col=column_index_from_string(m.group(2).upper()), row=int(m.group(4)),
                    col_abs=bool(m.group(1)), row_abs=bool(m.group(3)))


def split_prefix(raw: str) -> tuple[str | None, str, str]:
    """Return (prefix_inner_or_None, prefix_as_written_including_bang, rest)."""
    if raw.startswith("'"):
        i, buf = 1, []
        while i < len(raw):
            ch = raw[i]
            if ch == "'":
                if i + 1 < len(raw) and raw[i + 1] == "'":
                    buf.append("'")
                    i += 2
                    continue
                break
            buf.append(ch)
            i += 1
        if i + 1 < len(raw) and raw[i + 1] == "!":
            return "".join(buf), raw[: i + 2], raw[i + 2:]
        return None, "", raw
    m = _UNQUOTED_PREFIX_RE.match(raw)
    if m:
        return (m.group(1) or "") + m.group(2), raw[: m.end(2) + 1], m.group(3)
    return None, "", raw


REF_CACHE_MAX = 200_000


def parse_reference(raw: str, formula_sheet: str, ctx: NameContext) -> ParsedRef:
    """Parse one reference operand; memoised per workbook context (results must not be mutated)."""
    key = (raw, formula_sheet)
    hit = ctx.ref_cache.get(key)
    if hit is not None:
        return hit
    ref = _parse_reference(raw, formula_sheet, ctx)
    if len(ctx.ref_cache) >= REF_CACHE_MAX:
        ctx.ref_cache.clear()
    ctx.ref_cache[key] = ref
    return ref


def _parse_reference(raw: str, formula_sheet: str, ctx: NameContext) -> ParsedRef:
    inner, prefix, rest = split_prefix(raw)
    sheet: str | None = None
    external: str | None = None
    if inner is not None:
        m = _EXTERNAL_IN_PREFIX_RE.match(inner)
        if m:
            external = m.group(1) + m.group(2)
            sheet = m.group(3) or None
        else:
            sheet = inner
    # 'A1:Sheet1!B2' -> 'A1:B2'
    if "!" in rest:
        rest = _SECOND_PREFIX_RE.sub(":", rest)
    up = rest.upper()
    ref = ParsedRef(raw=raw, kind="named", sheet=sheet, external_workbook=external, prefix=prefix)

    if "#REF!" in up:
        ref.kind, ref.target = "error", "#REF!"
        return ref

    # Classify target geometry first (needed for external refs too).
    geometry = _geometry(rest)
    if external is not None:
        ref.kind = "external"
        if geometry is not None:
            ref.parts, ref.target = geometry[1], geometry[2]
        else:
            ref.target = rest
        return ref

    if NAME_RE.match(rest) and ctx.is_defined_name(rest, formula_sheet, sheet):
        ref.kind, ref.target = "named", rest
        return ref
    if geometry is not None:
        kind, parts, target = geometry
        ref.kind, ref.parts, ref.target = kind, parts, target
        ref.out_of_bounds = any((p.col is not None and p.col > MAX_COL) or (p.row is not None and p.row > MAX_ROW)
                                for p in parts)
        return ref
    if "[" in rest or rest.lower() in ctx.tables:
        ref.kind, ref.target = "structured", rest
        return ref
    ref.kind, ref.target = "named", rest
    return ref


def _geometry(rest: str) -> tuple[str, tuple[CellPart, ...], str] | None:
    if ":" not in rest:
        p = _parse_cell(rest)
        if p is None:
            return None
        return "cell", (p,), rest.replace("$", "").upper()
    left, _, right = rest.partition(":")
    a, b = _parse_cell(left), _parse_cell(right)
    if a is not None and b is not None:
        return "range", (a, b), rest.replace("$", "").upper()
    ma, mb = _COL_RE.match(left), _COL_RE.match(right)
    if ma and mb:
        pa = CellPart(col=column_index_from_string(ma.group(2).upper()), row=None, col_abs=bool(ma.group(1)))
        pb = CellPart(col=column_index_from_string(mb.group(2).upper()), row=None, col_abs=bool(mb.group(1)))
        return "whole_column", (pa, pb), rest.replace("$", "").upper()
    ra, rb = _ROW_RE.match(left), _ROW_RE.match(right)
    if ra and rb:
        pa = CellPart(col=None, row=int(ra.group(2)), row_abs=bool(ra.group(1)))
        pb = CellPart(col=None, row=int(rb.group(2)), row_abs=bool(rb.group(1)))
        return "whole_row", (pa, pb), rest.replace("$", "")
    return None


def r1c1_part(part: CellPart, row: int, col: int) -> str:
    out = ""
    if part.row is not None:
        out += f"R{part.row}" if part.row_abs else f"R[{part.row - row}]"
    if part.col is not None:
        out += f"C{part.col}" if part.col_abs else f"C[{part.col - col}]"
    return out


def normalise_reference(ref: ParsedRef, row: int, col: int) -> str:
    """Relative R1C1-style text of a reference as seen from (row, col)."""
    # canonical prefix: quoting and case of sheet names do not change the pattern
    if ref.external_workbook is not None:
        prefix = f"[{ref.external_workbook}]{ref.sheet or ''}!".upper()
    elif ref.sheet is not None:
        prefix = ref.sheet.upper() + "!"
    else:
        prefix = ""
    if ref.parts:
        return prefix + ":".join(r1c1_part(p, row, col) for p in ref.parts)
    return prefix + (ref.target or ref.raw).upper() if ref.kind != "error" else ref.raw.upper()
