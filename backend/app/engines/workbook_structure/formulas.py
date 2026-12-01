"""Fast static formula analysis: references, relative (R1C1) normal form, families, complexity.

Speed matters (a real scheduling workbook holds 137,000 formulas), so references are found with
one regular expression over the formula text with string literals masked, instead of a full
tokenizer per cell. What is recognised:

* A1 cells and ranges, optionally ``$``-absolute and sheet-qualified (``Sheet!A1``,
  ``'My sheet'!A1:B9``), whole columns (``A:C``) and whole rows (``3:7``);
* function names are never mistaken for cells (``LOG10(`` is a function call).

What is *not* resolved, and reported as a limitation when present: defined names, structured
table references (``Table1[Col]``), external workbook references (``[1]Sheet!A1``) and the
targets of ``INDIRECT``/``OFFSET``. Formulas using them are counted, never guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import NamedTuple

from openpyxl.utils import column_index_from_string

MAX_ROW = 1_048_576
MAX_COL = 16_384
VOLATILE = frozenset({"NOW", "TODAY", "RAND", "RANDBETWEEN", "OFFSET", "INDIRECT", "CELL", "INFO", "RANDARRAY"})
DYNAMIC = frozenset({"INDIRECT", "OFFSET"})

_STRING = re.compile(r'"(?:[^"]|"")*"')
_SHEET = r"(?:'(?P<qs>(?:[^']|'')+)'|(?P<us>[A-Za-z_À-￿][\w.À-￿]*))!"
_CELL = r"\$?[A-Za-z]{1,3}\$?\d{1,7}"
_REF = re.compile(
    r"(?<![\w.\]À-￿$])"
    r"(?:(?P<ext>\[[^\]]+\])?" + _SHEET + r")?"
    r"(?P<geom>"
    r"(?P<c1>" + _CELL + r")(?::(?P<c2>" + _CELL + r"))?"
    r"|(?P<col1>\$?[A-Za-z]{1,3}):(?P<col2>\$?[A-Za-z]{1,3})"
    r"|(?P<row1>\$?\d{1,7}):(?P<row2>\$?\d{1,7})"
    r")"
    r"(?![\w(À-￿!])"
)
_FUNC = re.compile(r"([A-Za-z_][A-Za-z0-9_.]*)\s*\(")
_CELL_PARTS = re.compile(r"(\$?)([A-Za-z]{1,3})(\$?)(\d{1,7})")
_STRUCTURED = re.compile(r"[A-Za-z_][\w.]*\[[^\]]*\]")


class Ref(NamedTuple):
    sheet: str | None           # None = the formula's own sheet
    r1: int
    c1: int
    r2: int
    c2: int
    whole: str | None = None    # 'column' / 'row' for whole-column / whole-row references
    external: bool = False


@dataclass
class ParsedFormula:
    normalized: str
    refs: list[Ref] = field(default_factory=list)
    functions: list[str] = field(default_factory=list)
    unresolved_sheets: list[str] = field(default_factory=list)
    has_external: bool = False
    has_structured: bool = False
    volatile: bool = False
    dynamic: bool = False
    tokens: int = 0
    depth: int = 0


def _mask_strings(text: str) -> tuple[str, list[str]]:
    strings: list[str] = []

    def keep(m: re.Match[str]) -> str:
        strings.append(m.group(0))
        return f'"\x00{len(strings) - 1}"'
    return _STRING.sub(keep, text), strings


@lru_cache(maxsize=65_536)
def _cell(part: str) -> tuple[bool, int, bool, int]:
    m = _CELL_PARTS.fullmatch(part)
    assert m is not None
    a, letters, b, digits = m.groups()
    return a == "$", _col(letters), b == "$", int(digits)


@lru_cache(maxsize=4_096)
def _col(letters: str) -> int:
    return column_index_from_string(letters.upper())


@lru_cache(maxsize=4_096)
def _sheet_prefix(ext: str | None, sheet_raw: str) -> str:
    return (ext or "") + "'" + sheet_raw.upper().replace("'", "''") + "'!"


def _r1c1(abs_col: bool, col: int, abs_row: bool, row: int, at_row: int, at_col: int) -> str:
    r = f"R{row}" if abs_row else f"R[{row - at_row}]"
    c = f"C{col}" if abs_col else f"C[{col - at_col}]"
    return r + c


_WS = re.compile(r"\s+")


def _strip_ws(text: str) -> str:
    if " " in text or "\n" in text or "\t" in text or "\r" in text:
        return _WS.sub("", text)
    return text


def parse(formula: str, row: int, col: int, sheet_lookup: dict[str, str], *, details: bool = True) -> ParsedFormula:
    """``sheet_lookup`` maps upper-cased sheet names to their real names (unknown names are unresolved).
    ``details=False`` skips functions, nesting depth and token counts (identical within a family, so they
    are computed once per family by :func:`add_details`)."""
    if '"' in formula:
        body, strings = _mask_strings(formula)
    else:
        body, strings = formula, []
    out = ParsedFormula(normalized="")
    refs = out.refs
    pieces: list[str] = []
    last = 0
    for m in _REF.finditer(body):
        start, stop = m.span()
        pieces.append(_strip_ws(body[last:start]))
        last = stop
        ext, qs, us, _geom, c1s, c2s, col1, col2, row1, row2 = m.groups()
        sheet_raw = qs.replace("''", "'") if qs is not None else us
        external = ext is not None
        sheet = None
        prefix = ""
        if sheet_raw is not None:
            prefix = _sheet_prefix(ext, sheet_raw)
            if external:
                out.has_external = True
            else:
                sheet = sheet_lookup.get(sheet_raw.upper())
                if sheet is None:
                    out.unresolved_sheets.append(sheet_raw)
        if c1s:
            a1 = _cell(c1s)
            if c2s:
                a2 = _cell(c2s)
                norm = (_r1c1(a1[0], a1[1], a1[2], a1[3], row, col) + ":"
                        + _r1c1(a2[0], a2[1], a2[2], a2[3], row, col))
                ra, rb = (a1[3], a2[3]) if a1[3] <= a2[3] else (a2[3], a1[3])
                ca, cb = (a1[1], a2[1]) if a1[1] <= a2[1] else (a2[1], a1[1])
                ref = Ref(sheet, ra, ca, rb, cb, None, external)
            else:
                norm = _r1c1(a1[0], a1[1], a1[2], a1[3], row, col)
                ref = Ref(sheet, a1[3], a1[1], a1[3], a1[1], None, external)
        elif col1:
            k1 = _col(col1.lstrip("$"))
            k2 = _col(col2.lstrip("$"))
            norm = (f"C{k1}" if col1[0] == "$" else f"C[{k1 - col}]") + ":" + (
                f"C{k2}" if col2[0] == "$" else f"C[{k2 - col}]")
            ref = Ref(sheet, 1, min(k1, k2), MAX_ROW, max(k1, k2), "column", external)
        else:
            q1 = int(row1.lstrip("$"))
            q2 = int(row2.lstrip("$"))
            norm = f"R{q1 if row1[0] == '$' else f'[{q1 - row}]'}"
            norm += f":R{q2 if row2[0] == '$' else f'[{q2 - row}]'}"
            ref = Ref(sheet, min(q1, q2), 1, max(q1, q2), MAX_COL, "row", external)
        if not external and (sheet_raw is None or sheet is not None):
            refs.append(ref)
        pieces.append(prefix + norm)
    pieces.append(_strip_ws(body[last:]))
    normalized = "".join(pieces)
    for i, s in enumerate(strings):
        normalized = normalized.replace(f'"\x00{i}"', s, 1)
    out.normalized = normalized
    if details:
        add_details(out, formula)
    return out


def add_details(out: ParsedFormula, body: str) -> None:
    """Functions, flags, nesting depth and token count of a formula, from its raw text."""
    body, _ = _mask_strings(body)
    funcs: list[str] = []
    for f in _FUNC.findall(body):
        up = f.upper()
        for p in ("_XLFN.", "_XLWS."):
            if up.startswith(p):
                up = up[len(p):]
        if up not in funcs:
            funcs.append(up)
    out.functions = funcs
    out.volatile = any(f in VOLATILE for f in funcs)
    out.dynamic = any(f in DYNAMIC for f in funcs)
    out.has_structured = bool(_STRUCTURED.search(body))
    depth = cur = 0
    # nesting depth: count only parentheses (fast path over the string)
    if "(" not in body:
        out.depth = 0
        out.tokens = len(re.findall(r"[A-Za-z_$][\w.$:!]*|\d+(?:\.\d+)?|[-+*/^&=<>,;()]", body))
        return
    for ch in body:
        if ch == "(":
            cur += 1
            depth = max(depth, cur)
        elif ch == ")":
            cur -= 1
    out.depth = depth
    out.tokens = len(re.findall(r"[A-Za-z_$][\w.$:!]*|\d+(?:\.\d+)?|[-+*/^&=<>,;()]", body))


def ref_cells(ref: Ref, max_row: int, max_col: int) -> int:
    """Cells a reference reads, with whole rows/columns clipped to the target's used range."""
    r2 = min(ref.r2, max_row) if ref.whole == "column" else ref.r2
    c2 = min(ref.c2, max_col) if ref.whole == "row" else ref.c2
    return max(0, r2 - ref.r1 + 1) * max(0, c2 - ref.c1 + 1)
