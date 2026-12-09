"""Structure-aware classification of formula anomalies (Workbook X-Ray).

Detection (``patterns.compute_inconsistencies``) is unchanged: it proposes every cell whose relative (R1C1) form
differs from a run of neighbours in the same column or row. This module *classifies* each candidate; it never
removes one. It also adds two candidates that the formula-only runs cannot see: a constant value or an empty cell
that interrupts a run of identical formulas.

Classes (``AnomalyClass``)
--------------------------
``critical``            the cell contains an Excel error literal (``#REF!``, ...) inside an otherwise working run.
``high``                a single cell inside a run reads a different relative cell (offset-only difference), a
                        constant replaces references, or a hard-coded number replaces the run's formula.
``medium``              a different function, structure, anchoring (``$``) or constant inside a run, or a whole
                        column/row that is consistently shifted against its neighbours.
``low``                 a deviation at the start or end of a run, a second pattern that recurs in the run, or a
                        text value / empty cell that interrupts a run.
``informational``       only text literals differ; the calculation structure is identical.
``likely_intentional``  the structure explains the deviation: the cell's own column (for a row comparison) or row
                        (for a column comparison) is a consistent run of its own, so the cells play different
                        roles ("column roles"); a summary formula (SUM, SUBTOTAL, ...) closes the run; the first
                        cell of a running calculation; a repeating (periodic) pattern; a whole row/column of values
                        or gaps forming a section boundary; the run's own formulas read the cell through a fixed
                        ($) reference (a header or key of the run); a label formula (text from fixed cells only)
                        at the start or end; an overall total of the same data the run splits by category; a
                        totals row in which this column keeps its own column formula; a consistent column/row whose
                        reference skips an empty cell the run's pattern would read; an empty gap where the inputs the formula would
                        read are absent or computed.

Signals used (all derived from the formula text and cell positions; nothing is evaluated):

* ``position``: interior / start / end of the run being compared.
* ``orthogonal_run``: length of the run of the cell's *own* form in the other direction through the cell. A
  transposed layout (each step reads the next column or row of a fixed block, e.g. row i reads column F+i) counts
  as a consistent run (signal ``transposed_run``).
* ``peer_orthogonal_run``: the same for the neighbour that shows the expected form.
* ``difference``: how the two relative forms differ (``offset_only``, ``anchor_change``, ``function_change``,
  ``structure_change``, ``literal_change``, ``text_literal_only``, ``error_literal``,
  ``constant_replaces_reference``).

Every finding states why it was flagged (``explanation``) and why it got its class (``class_reason``). The class
is a heuristic about *formula structure*, not a statement about business meaning or correctness.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from typing import Literal

from openpyxl.utils import get_column_letter

from app.models.xray import FormulaInconsistency

# (row, col) -> (normalized, formula)
SheetCells = dict[tuple[int, int], tuple[str, str]]
# (row, col) -> (value kind, short text) for non-formula, non-empty cells
SheetConstants = dict[tuple[int, int], tuple[str, str]]
# (sheet qualifier as written before "!" in a normalized formula, "" for the formula's own sheet, row, col) ->
# True when the cell holds a formula or a constant, False when it is empty, None when the sheet is unknown
Occupied = Callable[[str, int, int], "bool | None"]

CLASS_ORDER = ["critical", "high", "medium", "low", "informational", "likely_intentional"]
AGGREGATES = frozenset({"SUM", "SUBTOTAL", "AGGREGATE", "AVERAGE", "AVERAGEA", "COUNT", "COUNTA", "COUNTIF",
                        "COUNTIFS", "SUMIF", "SUMIFS", "SUMPRODUCT", "MIN", "MAX", "MINIFS", "MAXIFS", "PRODUCT",
                        "MEDIAN", "AVERAGEIF", "AVERAGEIFS", "COUNTBLANK", "STDEV", "STDEV.S", "STDEV.P", "VAR",
                        "VAR.S", "VAR.P", "LARGE", "SMALL"})
ERRORS = ("#REF!", "#NAME?", "#DIV/0!", "#VALUE!", "#N/A", "#NUM!", "#NULL!")
CONDITIONAL_AGGREGATES = frozenset({"SUMIF", "SUMIFS", "COUNTIF", "COUNTIFS", "AVERAGEIF", "AVERAGEIFS", "MAXIFS",
                                    "MINIFS"})
PLAIN_AGGREGATES = frozenset({"SUM", "COUNT", "COUNTA", "AVERAGE", "AVERAGEA", "MAX", "MIN", "SUBTOTAL", "AGGREGATE"})
ORTH_MIN = 3
MAX_PERIOD = 4
MAX_RUN_BREAK_SCAN = 2_000_000

_STR_RE = re.compile(r'"(?:[^"]|"")*"')
_REF_RE = re.compile(r"(?<![A-Z0-9_.])(?:R(?:\[-?\d+\]|\d+))(?:C(?:\[-?\d+\]|\d+))?|(?<![A-Z0-9_.])C(?:\[-?\d+\]|\d+)")
_NUM_RE = re.compile(r"(?<![A-Z0-9_.\[\]])\d+(?:\.\d+)?(?:E[+-]?\d+)?")
_FUN_RE = re.compile(r"([A-Z][A-Z0-9_.]*)\(")
_PART_RE = re.compile(r"R(\[-?\d+\]|\d+)C(\[-?\d+\]|\d+)")
_RANGE_RE = re.compile(r"(R(?:\[-?\d+\]|\d+)C(?:\[-?\d+\]|\d+)):(R(?:\[-?\d+\]|\d+)C(?:\[-?\d+\]|\d+))")

Difference = Literal["offset_only", "anchor_change", "function_change", "structure_change", "literal_change",
                     "text_literal_only", "error_literal", "constant_replaces_reference"]


def addr(row: int, col: int) -> str:
    return f"{get_column_letter(col)}{row}"


def finding_key(f: FormulaInconsistency) -> str:
    """Stable key of a finding. It includes both forms, so an approved exception goes stale when either changes."""
    text = "|".join([f.sheet, f.cell, f.direction, f.kind, f.normalized, f.expected_normalized])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


# ---------------------------------------------------------------- formula-text helpers
def _mask_strings(norm: str) -> tuple[str, list[str]]:
    strings = _STR_RE.findall(norm)
    return _STR_RE.sub('"$"', norm), strings


def _functions(norm: str) -> set[str]:
    masked, _ = _mask_strings(norm)
    return set(_FUN_RE.findall(masked))


def difference(own: str, expected: str) -> Difference:
    m_own, s_own = _mask_strings(own)
    m_exp, s_exp = _mask_strings(expected)
    # Error codes are looked for outside string literals only: "#N/A" typed as display text is not an error value.
    up_own, up_exp = m_own.upper(), m_exp.upper()
    if any(e in up_own for e in ERRORS) and not any(e in up_exp for e in ERRORS):
        return "error_literal"
    refs_own, refs_exp = _REF_RE.findall(m_own), _REF_RE.findall(m_exp)
    sk_own, sk_exp = _REF_RE.sub("@", m_own), _REF_RE.sub("@", m_exp)
    if sk_own == sk_exp and s_own == s_exp:
        if len(refs_own) == len(refs_exp) and any(("[" in a) != ("[" in b) or (a.count("[") != b.count("["))
                                                  for a, b in zip(refs_own, refs_exp)):
            return "anchor_change"
        return "offset_only"
    if sk_own == sk_exp:
        return "text_literal_only"
    lit_own, lit_exp = _NUM_RE.sub("#", sk_own), _NUM_RE.sub("#", sk_exp)
    if lit_own == lit_exp:
        return "literal_change"
    f_own, f_exp = set(_FUN_RE.findall(m_own)), set(_FUN_RE.findall(m_exp))
    if (len(refs_own) < len(refs_exp) and len(_NUM_RE.findall(sk_own)) > len(_NUM_RE.findall(sk_exp))
            and f_own <= f_exp):
        return "constant_replaces_reference"
    if f_own == f_exp:
        return "structure_change"
    return "function_change"


def _abs_part(token: str, row: int, col: int) -> tuple[int, int] | None:
    m = _PART_RE.fullmatch(token)
    if not m:
        return None
    r, c = m.group(1), m.group(2)
    rr = row + int(r[1:-1]) if r.startswith("[") else int(r)
    cc = col + int(c[1:-1]) if c.startswith("[") else int(c)
    return rr, cc


def _summary_covers(norm: str, row: int, col: int, direction: str, at_end: bool) -> bool:
    """True if ``norm`` uses an aggregate over a range on its own line that covers the cells before (end) or after
    (start) it in the run direction."""
    masked, _ = _mask_strings(norm)
    if not (set(_FUN_RE.findall(masked)) & AGGREGATES):
        return False
    for a, b in _RANGE_RE.findall(masked):
        pa, pb = _abs_part(a, row, col), _abs_part(b, row, col)
        if pa is None or pb is None:
            continue
        (r1, c1), (r2, c2) = (min(pa[0], pb[0]), min(pa[1], pb[1])), (max(pa[0], pb[0]), max(pa[1], pb[1]))
        if direction == "column":
            if c1 <= col <= c2 and ((at_end and r2 < row and r2 - r1 >= 1) or (not at_end and r1 > row and r2 - r1 >= 1)):
                return True
        else:
            if r1 <= row <= r2 and ((at_end and c2 < col and c2 - c1 >= 1) or (not at_end and c1 > col and c2 - c1 >= 1)):
                return True
    return False


def _reads_previous(norm: str, direction: str) -> bool:
    masked, _ = _mask_strings(norm)
    token = "R[-1]C[0]" if direction == "column" else "R[0]C[-1]"
    return token in masked


def _tokens(masked: str) -> list[tuple[str, str, bool, int]]:
    """(token, sheet qualifier, part of a range, start) for every R..C.. reference in a masked formula."""
    out: list[tuple[str, str, bool, int]] = []
    prev_end, prev_q = -2, ""
    for m in _PART_RE.finditer(masked):
        st, en = m.start(), m.end()
        in_range = (st > 0 and masked[st - 1] == ":") or masked[en:en + 1] == ":"
        if st > 0 and masked[st - 1] == "!":
            # text back to the last delimiter; '-' and spaces may be part of a sheet name, so the qualifier can
            # carry extra text in front ("R[0]C2-SHEET"): the Occupied lookup matches known sheet names as suffixes
            k = st - 1
            while k > 0 and masked[k - 1] not in '=(,+*/&^<>;"':
                k -= 1
            q = masked[k:st - 1]
        elif st > 0 and masked[st - 1] == ":" and prev_end == st - 1:
            q = prev_q
        else:
            q = ""
        out.append((m.group(0), q.strip("'"), in_range, st))
        prev_end, prev_q = en, q.strip("'")
    return out


def _anchors_cell(expected: str, er: int, ec: int, row: int, col: int) -> bool:
    """True if the run's formula (seen at its example cell) reads (row, col) of its own sheet through a reference
    with a fixed ($) part: the cell is a header, key or parameter of the run."""
    masked, _ = _mask_strings(expected)
    for tok, q, _rng, _st in _tokens(masked):
        m = _PART_RE.fullmatch(tok)
        if q or m is None or (m.group(1).startswith("[") and m.group(2).startswith("[")):
            continue
        if _abs_part(tok, er, ec) == (row, col):
            return True
    return False


def _is_label_formula(norm: str) -> bool:
    """A formula that builds text from string literals and fixed cells only (no relative reference)."""
    masked, strings = _mask_strings(norm)
    if not any(re.search(r"[^\W\d_]", t) for t in strings):
        return False
    return re.search(r"(?:R|C)\[-?\d+\]", masked) is None


def _category_total(own: str, expected: str) -> bool:
    """``own`` is a plain aggregate over fixed ranges that the run's conditional aggregate (SUMIFS, ...) also uses:
    an overall total of the same data the run splits by category."""
    m_own, _ = _mask_strings(own)
    m_exp, _ = _mask_strings(expected)
    f_own, f_exp = set(_FUN_RE.findall(m_own)), set(_FUN_RE.findall(m_exp))
    if not (f_own & PLAIN_AGGREGATES) or (f_own & CONDITIONAL_AGGREGATES) or not (f_exp & CONDITIONAL_AGGREGATES):
        return False
    r_own = _RANGE_RE.findall(m_own)
    r_exp = set(_RANGE_RE.findall(m_exp))
    return bool(r_own) and all("[" not in a + b and (a, b) in r_exp for a, b in r_own)


def _skips_empty(own: str, expected: str, row: int, col: int, occupied: Occupied | None) -> tuple[str, str] | None:
    """For an offset-only difference: (what the run's pattern would read here, what the cell reads) when every
    differing single-cell reference of the pattern points to an empty cell and the cell's own points to a filled one;
    None otherwise."""
    if occupied is None:
        return None
    m_own, _ = _mask_strings(own)
    m_exp, _ = _mask_strings(expected)
    t_own, t_exp = _tokens(m_own), _tokens(m_exp)
    if len(t_own) != len(t_exp):
        return None
    pairs = [(a, b) for a, b in zip(t_own, t_exp) if a[0] != b[0]]
    if not pairs or any(a[2] or b[2] or a[1] != b[1] for a, b in pairs):
        return None
    would, reads = [], []
    for (tok_o, q, _r, _s), (tok_e, _q, _r2, _s2) in pairs:
        po, pe = _abs_part(tok_o, row, col), _abs_part(tok_e, row, col)
        if po is None or pe is None or min(po + pe) < 1:
            return None
        if occupied(q, *pe) is not False or occupied(q, *po) is not True:
            return None
        prefix = f"{q}!" if q else ""
        would.append(prefix + addr(*pe))
        reads.append(prefix + addr(*po))
    return ", ".join(would), ", ".join(reads)


def _steps_with(own_tokens: list[tuple[str, str, bool, int]], other_tokens: list[tuple[str, str, bool, int]],
                k: int, axis: str) -> bool:
    """True if ``other`` equals ``own`` except fixed (absolute) parts on ``axis`` that differ by exactly ``k``."""
    if len(own_tokens) != len(other_tokens):
        return False
    for (a, qa, _ra, _sa), (b, qb, _rb, _sb) in zip(own_tokens, other_tokens):
        if a == b:
            continue
        ma, mb = _PART_RE.fullmatch(a), _PART_RE.fullmatch(b)
        if qa != qb or ma is None or mb is None:
            return False
        ra, ca, rb, cb = ma.group(1), ma.group(2), mb.group(1), mb.group(2)
        if axis == "col":
            if ra != rb or ca.startswith("[") or cb.startswith("[") or int(cb) - int(ca) != k:
                return False
        elif ca != cb or ra.startswith("[") or rb.startswith("[") or int(rb) - int(ra) != k:
            return False
    return True


def transposed_run(cells: SheetCells, row: int, col: int, direction: str) -> int:
    """Run length through (row, col), in the direction other than ``direction``, of formulas that equal the cell's
    own except for fixed references stepping one column (or row) per cell: a transposed layout."""
    own = cells[(row, col)][0]
    m_own, s_own = _mask_strings(own)
    sk_own = _PART_RE.sub("@", m_own)
    t_own = _tokens(m_own)
    if not t_own:
        return 1
    dr, dc = (0, 1) if direction == "column" else (1, 0)
    axis = "row" if direction == "column" else "col"
    n = 1
    for sign in (-1, 1):
        k = 1
        while True:
            other = cells.get((row + sign * k * dr, col + sign * k * dc))
            if other is None:
                break
            m_o, s_o = _mask_strings(other[0])
            if s_o != s_own or _PART_RE.sub("@", m_o) != sk_own or not _steps_with(t_own, _tokens(m_o), sign * k, axis):
                break
            n += 1
            k += 1
    return n


# ---------------------------------------------------------------- geometry helpers
def orth_run(cells: SheetCells, row: int, col: int, direction: str) -> int:
    """Length of the run of the cell's own form through (row, col) in the direction *other* than ``direction``."""
    own = cells[(row, col)][0]
    dr, dc = (0, 1) if direction == "column" else (1, 0)
    n = 1
    r, c = row - dr, col - dc
    while cells.get((r, c), ("",))[0] == own:
        n += 1
        r, c = r - dr, c - dc
    r, c = row + dr, col + dc
    while cells.get((r, c), ("",))[0] == own:
        n += 1
        r, c = r + dr, c + dc
    return n


def _line(cells: SheetCells, row: int, col: int, direction: str, region: str) -> list[str]:
    """Normalized forms of the region (A1 range on one line) in order."""
    a, _, b = region.partition(":")
    from openpyxl.utils import coordinate_to_tuple
    r1, c1 = coordinate_to_tuple(a)
    r2, c2 = coordinate_to_tuple(b or a)
    if direction == "column":
        return [cells[(r, col)][0] for r in range(r1, r2 + 1) if (r, col) in cells]
    return [cells[(row, c)][0] for c in range(c1, c2 + 1) if (row, c) in cells]


def periodic(norms: list[str]) -> int | None:
    n = len(norms)
    for p in range(2, MAX_PERIOD + 1):
        if n >= 2 * p and len(set(norms[:p])) > 1 and all(norms[k] == norms[k + p] for k in range(n - p)):
            return p
    return None


# ---------------------------------------------------------------- classification
_DOWN = {"critical": "high", "high": "medium", "medium": "low", "low": "low", "informational": "informational",
         "likely_intentional": "likely_intentional"}


def classify(f: FormulaInconsistency, cells: SheetCells, min_neighbors: int,
             occupied: Occupied | None = None) -> FormulaInconsistency:
    """Return a copy of ``f`` with ``anomaly_class``, ``class_reason``, ``signals``, ``difference`` and run data.

    ``occupied`` tells whether a cell (on this or another sheet) holds anything; without it the empty-gap rule is
    skipped."""
    from openpyxl.utils import coordinate_to_tuple
    row, col = coordinate_to_tuple(f.cell)
    norms = _line(cells, row, col, f.direction, f.region)
    pos_in = [i for i, (r, c) in enumerate(_coords(f.region, f.direction, row, col, cells)) if (r, c) == (row, col)]
    i = pos_in[0] if pos_in else 0
    position = "start" if i == 0 else ("end" if i == len(norms) - 1 else "interior")
    own_orth = orth_run(cells, row, col, f.direction)
    er, ec = coordinate_to_tuple(f.expected_example_cell)
    peer_orth = orth_run(cells, er, ec, f.direction) if (er, ec) in cells else 1
    diff = difference(f.normalized, f.expected_normalized)
    own_count = sum(1 for n in norms if n == f.normalized)
    period = periodic(norms)
    other = "row" if f.direction == "column" else "column"
    signals = [f"position:{position}", f"difference:{diff}", f"orthogonal_run:{own_orth}",
               f"peer_orthogonal_run:{peer_orth}"]

    def done(cls: str, reason: str) -> FormulaInconsistency:
        out = f.model_copy(update={"anomaly_class": cls, "class_reason": reason, "signals": signals,
                                   "difference": diff, "orthogonal_run": own_orth, "position": position})
        return out.model_copy(update={"finding_key": finding_key(out)})

    if diff == "error_literal":
        signals.append("error_literal")
        return done("critical", "The formula contains an Excel error literal (for example #REF!, left behind when a "
                                f"referenced cell was deleted), while {f.matching_neighbors} neighbouring cells of the "
                                "same run do not. This almost always breaks the calculation.")
    if period is not None:
        signals.append(f"periodic:{period}")
        return done("likely_intentional", f"The {f.direction} {f.region} repeats a pattern of {period} different "
                                          "formulas, so alternating forms are part of its design (mixed functions "
                                          "in one column/row by repetition).")
    if position != "interior" and _summary_covers(f.normalized, row, col, f.direction, at_end=position == "end"):
        signals.append("summary_formula")
        return done("likely_intentional", f"The cell is at the {position} of the run and aggregates the cells of the "
                                          "same run (for example a SUM total), which is a different logical role "
                                          "(a header or summary row/column), not a copied formula.")
    if position == "start" and _reads_previous(f.expected_normalized, f.direction):
        signals.append("recurrence_start")
        return done("likely_intentional", "The run's formula reads the previous cell of the run (a running "
                                          "calculation). The first cell cannot do that and must start differently.")
    if (er, ec) in cells and _anchors_cell(f.expected_normalized, er, ec, row, col):
        signals.append("anchor_of_run")
        return done("likely_intentional", f"The run's own formulas read this cell through a fixed ($) reference (for "
                                          f"example {f.expected_example_cell}: {f.expected_example_formula}), so the "
                                          "cell is the run's header, key or parameter and is expected to differ.")
    if position != "interior" and _is_label_formula(f.normalized) and not _is_label_formula(f.expected_normalized):
        signals.append("label_formula")
        return done("likely_intentional", f"At the {position} of the run, the formula builds text from string "
                                          "literals and fixed cells only (a heading or label), while the run "
                                          "calculates from relative cells.")
    if position != "interior" and _category_total(f.normalized, f.expected_normalized):
        signals.append("category_total")
        return done("likely_intentional", f"At the {position} of the run, the formula totals the same fixed range "
                                          "that the run's conditional aggregates (SUMIFS, COUNTIFS, ...) split by "
                                          "category: an overall total, not a copied formula.")
    if diff == "offset_only" and own_orth >= ORTH_MIN:
        # only for a whole consistent column/row: a single cell whose intended source is still empty is the classic
        # broken copy and keeps its class
        skipped = _skips_empty(f.normalized, f.expected_normalized, row, col, occupied)
        if skipped is not None:
            signals.append("skips_empty_cell")
            return done("likely_intentional", f"Following the run's pattern, this cell would read {skipped[0]}, which "
                                              f"is empty; it reads {skipped[1]} instead. The shift skips an empty gap "
                                              "(for example an empty column in the source), so it is deliberate.")
    if own_orth < ORTH_MIN:
        stepped = transposed_run(cells, row, col, f.direction)
        if stepped >= ORTH_MIN:
            signals.append(f"transposed_run:{stepped}")
            own_orth = stepped
    other_dir = "column" if f.direction == "row" else "row"
    if (own_orth >= ORTH_MIN and (er, ec) in cells
            and _summary_covers(f.expected_normalized, er, ec, other_dir, at_end=True)):
        signals.append("totals_line_own_formula")
        return done("likely_intentional", f"The {f.direction} is a totals line (the neighbours aggregate the cells "
                                          f"above or before them), and this cell keeps the formula of its own "
                                          f"consistent {other} run of {own_orth} cells (for example a ratio, which "
                                          "must be computed from the totals rather than summed).")
    structural = diff in ("function_change", "structure_change", "literal_change", "text_literal_only")
    if own_orth >= ORTH_MIN and peer_orth >= ORTH_MIN:
        signals.append("role_by_orthogonal_runs")
        line = "column" if f.direction == "row" else "row"
        if structural:
            return done("likely_intentional",
                        f"The cell belongs to a consistent {other} run of {own_orth} identical formulas and the "
                        f"neighbour with the expected form belongs to its own {other} run of {peer_orth}. Each "
                        f"{line} keeps its own formula, so the {line}s play different roles (for example an input, "
                        "calculation or summary column); comparing across them is not a copy error.")
        return done("medium",
                    f"The whole {line} through this cell ({own_orth} cells) consistently uses a reference shifted "
                    f"against the neighbouring {line} ({diff.replace('_', ' ')}). This may be intentional, but a "
                    "shifted reference copied along a whole column or row is a common error; review the "
                    f"{line}'s role.")
    if diff == "text_literal_only":
        cls, reason = "informational", ("Only text literals differ (labels or messages); the calculation structure "
                                        "and every reference match the neighbours.")
    elif position != "interior":
        if diff in ("offset_only", "anchor_change", "constant_replaces_reference"):
            cls, reason = "medium", (f"At the {position} of the run, the formula has the run's structure but "
                                     f"{_diff_text(diff)}. Ends of runs are often special, but this looks like a "
                                     "copy that was not adjusted.")
        else:
            cls, reason = "low", (f"The cell is at the {position} of the run and uses a different formula. The first "
                                  "and last cells of a run often have another role (header, total, start value).")
    elif diff in ("offset_only", "constant_replaces_reference"):
        cls, reason = "high", (f"Inside a run of {f.matching_neighbors} matching cells, the formula has the same "
                               f"structure but {_diff_text(diff)}. This is the typical pattern of a broken copy or "
                               "an overwritten reference.")
    else:
        cls, reason = "medium", (f"Inside a run of {f.matching_neighbors} matching cells, {_diff_text(diff)}. "
                                 "Check whether this cell needs a different calculation.")
    if own_orth >= ORTH_MIN and cls in ("high", "medium"):
        signals.append("own_orthogonal_run")
        cls = _DOWN[cls]
        reason += (f" The class was lowered one step because the cell is part of a consistent {other} run of "
                   f"{own_orth} cells with the same formula.")
    elif own_count >= min_neighbors and cls in ("high", "medium"):
        signals.append("second_pattern")
        cls = _DOWN[cls]
        reason += (f" The class was lowered one step because the cell's own form recurs {own_count} times in the "
                   "same run (a second pattern).")
    return done(cls, reason)


def _diff_text(diff: str) -> str:
    return {
        "offset_only": "one or more references point to a different relative cell",
        "anchor_change": "absolute ($) and relative anchoring of a reference differ",
        "function_change": "a different set of functions is used",
        "structure_change": "the same functions are combined differently",
        "literal_change": "a different numeric constant is used",
        "text_literal_only": "only text literals differ",
        "error_literal": "an error literal is present",
        "constant_replaces_reference": "a constant number stands where the neighbours have a reference",
    }[diff]


def _coords(region: str, direction: str, row: int, col: int, cells: SheetCells) -> list[tuple[int, int]]:
    from openpyxl.utils import coordinate_to_tuple
    a, _, b = region.partition(":")
    r1, c1 = coordinate_to_tuple(a)
    r2, c2 = coordinate_to_tuple(b or a)
    if direction == "column":
        return [(r, col) for r in range(r1, r2 + 1) if (r, col) in cells]
    return [(row, c) for c in range(c1, c2 + 1) if (row, c) in cells]


def summarize(findings: list[FormulaInconsistency]) -> dict[str, int]:
    counts = {k: 0 for k in CLASS_ORDER}
    for f in findings:
        if f.anomaly_class:
            counts[f.anomaly_class] += 1
    return counts


# ---------------------------------------------------------------- run breaks (constant / empty inside a formula run)
def _inputs_absent(norm: str, r: int, c: int, dr: int, dc: int, cells: SheetCells,
                   constants: SheetConstants) -> tuple[str, str] | None:
    """For an empty gap at (r, c): (input, its state here) when a single-cell input of the run's formula holds a typed
    value for both neighbours but is empty or computed by a formula at the gap; None otherwise."""
    def kind(rc: tuple[int, int]) -> str:
        return "formula" if rc in cells else ("constant" if rc in constants else "empty")

    masked, _ = _mask_strings(norm)
    for tok, q, in_range, _st in _tokens(masked):
        m = _PART_RE.fullmatch(tok)
        if q or in_range or m is None or not (m.group(1).startswith("[") or m.group(2).startswith("[")):
            continue
        prev = _abs_part(tok, r - dr, c - dc)
        nxt = _abs_part(tok, r + dr, c + dc)
        here = _abs_part(tok, r, c)
        if prev is None or nxt is None or here is None or min(prev + nxt + here) < 1:
            continue
        if kind(prev) == kind(nxt) == "constant" and kind(here) != "constant":
            return (f"column {get_column_letter(here[1])}" if dc == 0 else f"row {here[0]}",
                    "empty" if kind(here) == "empty" else f"computed by a formula ({addr(*here)})")
    return None


def run_breaks(sheet: str, cells: SheetCells, constants: SheetConstants, min_neighbors: int,
               cancel_check: Callable[[], None] | None = None,
               max_scan: int = MAX_RUN_BREAK_SCAN) -> tuple[list[FormulaInconsistency], list[str]]:
    """Non-formula cells sitting between identical formulas along a column or row.

    A constant (or empty cell) at X is reported when the cells directly before and after X along a line hold the
    same relative form F, and the run of F on at least one side has ``min_neighbors`` cells. Classes: a number or
    boolean -> high (a hard-coded value replaces the formula); text -> low (may be a label); empty -> low; any of
    these lined up with the same break in the neighbouring lines (a whole row/column of values or gaps) ->
    likely_intentional (a section boundary).

    Returns ``(findings, truncated_directions)``. Each direction scans at most ``max_scan // 2`` formula cells; a
    direction that stopped early is named in ``truncated_directions`` so the caller can mark the result incomplete.
    """
    out: list[tuple[tuple[int, int, int], FormulaInconsistency]] = []
    breaks: dict[str, set[tuple[int, int]]] = {"column": set(), "row": set()}
    candidates: list[tuple[str, int, int, str, int, int]] = []
    per_direction = max(1, max_scan // 2)
    truncated: list[str] = []
    for direction in ("column", "row"):
        dr, dc = (1, 0) if direction == "column" else (0, 1)
        scanned = 0
        for (r, c), (norm, _formula) in cells.items():
            scanned += 1
            if cancel_check is not None and scanned % 20_000 == 0:
                cancel_check()
            if scanned > per_direction:
                truncated.append(direction)
                break
            x = (r + dr, c + dc)
            nxt = (r + 2 * dr, c + 2 * dc)
            if x in cells or cells.get(nxt, ("",))[0] != norm:
                continue
            before = 1
            while cells.get((r - before * dr, c - before * dc), ("",))[0] == norm:
                before += 1
            after = 1
            while cells.get((nxt[0] + after * dr, nxt[1] + after * dc), ("",))[0] == norm:
                after += 1
            if max(before, after) < min_neighbors:
                continue
            breaks[direction].add(x)
            candidates.append((direction, x[0], x[1], norm, before, after))
    for direction, r, c, norm, before, after in candidates:
        dr, dc = (1, 0) if direction == "column" else (0, 1)
        or_, oc = (0, 1) if direction == "column" else (1, 0)
        aligned = sum(1 for k in (-1, 1) if (r + k * or_, c + k * oc) in breaks[direction])
        kind_value = constants.get((r, c))
        prev_cell = addr(r - dr, c - dc)
        next_cell = addr(r + dr, c + dc)
        formula = cells[(r - dr, c - dc)][1]
        region = f"{addr(r - before * dr, c - before * dc)}:{addr(r + after * dr, c + after * dc)}"
        if kind_value is None:
            kind, value_kind, value_text = "empty_in_formula_run", "empty", None
        else:
            kind, (value_kind, value_text) = "value_in_formula_run", kind_value
        what = ("is empty" if kind_value is None else f"holds a constant {value_kind} value instead of a formula")
        explanation = (f"{sheet}!{addr(r, c)} {what}, while {before} cell(s) before it (ending at {prev_cell}) and "
                       f"{after} after it (from {next_cell}) along {direction} {region} share the formula pattern of "
                       f"{prev_cell} ({formula}). This is a potential problem, not proof of an error.")
        signals = [f"value:{value_kind}", f"aligned_breaks:{aligned}"]
        absent = _inputs_absent(norm, r, c, dr, dc, cells, constants) if kind_value is None else None
        if absent is not None:
            signals.append("inputs_absent")
        if absent is not None:
            cls, reason = "likely_intentional", (f"The run's formula reads {absent[0]} in the neighbouring cells, which "
                                                 f"hold typed values there; in this row/column that input is "
                                                 f"{absent[1]}, so the formula has nothing to compare and the gap "
                                                 "is deliberate.")
        elif aligned >= 1:
            other = "row" if direction == "column" else "column"
            cls, reason = "likely_intentional", (f"The same kind of break lines up in the neighbouring {direction}s "
                                                 f"(a whole {other} of values or gaps), which usually marks a "
                                                 "section boundary or a separator, not one overwritten cell.")
        elif kind_value is None:
            cls, reason = "low", ("A single empty cell interrupts a run of identical formulas; a formula may be "
                                  "missing, or the gap is deliberate.")
        elif value_kind in ("number", "zero", "bool", "error"):
            cls, reason = "high", ("A hard-coded value sits where the cells above and below compute the same formula. "
                                   "A formula overwritten by a typed value is a classic spreadsheet error.")
        else:
            cls, reason = "low", ("A text value interrupts a run of identical formulas; it may be a label or a "
                                  "note rather than a replaced formula.")
        f = FormulaInconsistency(
            sheet=sheet, cell=addr(r, c), formula="", normalized="", expected_normalized=norm,
            expected_example_cell=prev_cell, expected_example_formula=formula, direction=direction,  # type: ignore[arg-type]
            region=region, matching_neighbors=before + after, differing_neighbors=0, explanation=explanation,
            kind=kind, value_kind=value_kind, value_text=value_text, anomaly_class=cls, class_reason=reason,  # type: ignore[arg-type]
            signals=signals, position="interior", orthogonal_run=None)
        f = f.model_copy(update={"finding_key": finding_key(f)})
        out.append(((r, c, 0 if direction == "column" else 1), f))
    out.sort(key=lambda t: t[0])
    return [f for _, f in out], truncated
