"""Static resolution of dynamic references (INDIRECT, OFFSET) and defined names, only where it is safe.

A reference is resolved only when every input is known *without calculating anything*:

* string and number constants in the formula, joined with ``&``;
* cells that hold a **literal** (typed) value. A cell holding a formula is never used, even when Excel cached a
  value for it: the cache may be stale, and following it would be a guess (reason ``input_is_formula``);
* user defined names whose definition is a plain range (``Sheet1!$A$1:$B$5``).

Everything else stays unresolved with an explicit reason (R1C1 text, a computed argument, an unknown sheet or
name, an unparseable target, nested functions). Resolved targets are reported as their own evidence class
(``dynamic_literal`` / ``defined_name``) and are **not** merged into the formula-reference dependency edges, so
those stay purely what the formula text states.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from openpyxl.utils import get_column_letter as L

from app.models.workbook_structure import (
    DynamicEdge,
    DynamicReferenceReport,
    ResolvedDynamicRef,
    UnresolvedDynamicRef,
)

from .cells import LITERAL, WorkbookData
from .formulas import MAX_COL, MAX_ROW

MAX_LISTED = 500
_CALL = re.compile(r"(?<![A-Za-z0-9_.])(?:_XLFN\.)?(INDIRECT|OFFSET)\s*\(", re.I)
_STRING = re.compile(r'"(?:[^"]|"")*"')
_TARGET = re.compile(
    r"^(?:(?:'(?P<qs>(?:[^']|'')+)'|(?P<us>[A-Za-z_À-￿][\w.À-￿]*))!)?"
    r"(?P<c1>\$?[A-Za-z]{1,3}\$?\d{1,7})(?::(?P<c2>\$?[A-Za-z]{1,3}\$?\d{1,7}))?$")
_CELL = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d{1,7})$")
_NAME_TOKEN = re.compile(r"(?<![A-Za-z0-9_.!$'\"])([A-Za-z_\\][A-Za-z0-9_.]*)(?![A-Za-z0-9_.(!\[])")


class Unresolved(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _col(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n


def _cell(text: str) -> tuple[int, int]:
    m = _CELL.match(text)
    if not m:
        raise Unresolved("unparseable_target")
    r, c = int(m.group(2)), _col(m.group(1))
    if not (1 <= r <= MAX_ROW and 1 <= c <= MAX_COL):
        raise Unresolved("target_out_of_bounds")
    return r, c


def _call_args(text: str, start: int) -> tuple[list[str], int]:
    """Top-level arguments of the call whose '(' is at ``start - 1``; returns (args, index after ')')."""
    depth, i, cur, args, in_str = 1, start, [], [], False
    while i < len(text):
        ch = text[i]
        if in_str:
            cur.append(ch)
            if ch == '"':
                if i + 1 < len(text) and text[i + 1] == '"':
                    cur.append('"')
                    i += 1
                else:
                    in_str = False
        elif ch == '"':
            in_str = True
            cur.append(ch)
        elif ch in "({":
            depth += 1
            cur.append(ch)
        elif ch in ")}":
            depth -= 1
            if depth == 0:
                args.append("".join(cur).strip())
                return args, i + 1
            cur.append(ch)
        elif ch in ",;" and depth == 1:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    raise Unresolved("unbalanced_parentheses")


class _Resolver:
    def __init__(self, wb: WorkbookData, names: dict[tuple[str | None, str], str]) -> None:
        self.wb = wb
        self.names = names
        self.lookup = {s.name.upper(): s.name for s in wb.sheets}

    # ---------------------------------------------------------------- values
    def literal_cell(self, sheet: str, row: int, col: int) -> Any:
        sd = self.wb.sheets[self.wb.sheet_pos[sheet]]
        i, j = row - sd.r0, col - sd.c0
        if not (0 <= i < sd.rows and 0 <= j < sd.cols):
            return None  # an empty cell outside the used range
        state = int(sd.states[i, j])
        if state == 0:
            return None
        if state != LITERAL:
            raise Unresolved("input_is_formula")
        if (row, col) not in sd.values:
            raise Unresolved("input_value_not_loaded")
        return sd.values[(row, col)]

    def sheet_of(self, quoted: str | None, unquoted: str | None, own: str) -> str:
        raw = quoted.replace("''", "'") if quoted is not None else unquoted
        if raw is None:
            return own
        real = self.lookup.get(raw.upper())
        if real is None:
            raise Unresolved("unknown_sheet")
        return real

    def value(self, expr: str, own: str) -> Any:
        """Evaluate a constant expression: strings, numbers, literal cells, joined with '&'."""
        expr = expr.strip()
        if not expr:
            raise Unresolved("empty_argument")
        parts = self._split_concat(expr)
        if len(parts) > 1:
            return "".join(self._text(self.value(p, own)) for p in parts)
        if expr.startswith('"') and expr.endswith('"') and len(expr) >= 2:
            return expr[1:-1].replace('""', '"')
        try:
            return float(expr) if any(ch in expr for ch in ".eE") else int(expr)
        except ValueError:
            pass
        if expr.upper() in ("TRUE", "FALSE"):
            return expr.upper() == "TRUE"
        m = _TARGET.match(expr)
        if m and not m.group("c2"):
            sheet = self.sheet_of(m.group("qs"), m.group("us"), own)
            r, c = _cell(m.group("c1"))
            return self.literal_cell(sheet, r, c)
        if "(" in expr:
            raise Unresolved("computed_argument")
        raise Unresolved("unsupported_argument")

    @staticmethod
    def _text(v: Any) -> str:
        if v is None:
            return ""
        if isinstance(v, bool):
            return "TRUE" if v else "FALSE"
        if isinstance(v, float) and v.is_integer():
            return str(int(v))
        return str(v)

    @staticmethod
    def _split_concat(expr: str) -> list[str]:
        parts, cur, depth, in_str = [], [], 0, False
        for ch in expr:
            if in_str:
                cur.append(ch)
                if ch == '"':
                    in_str = False  # a doubled quote re-opens on the next char
            elif ch == '"':
                in_str = True
                cur.append(ch)
            elif ch == "(":
                depth += 1
                cur.append(ch)
            elif ch == ")":
                depth -= 1
                cur.append(ch)
            elif ch == "&" and depth == 0:
                parts.append("".join(cur))
                cur = []
            else:
                cur.append(ch)
        parts.append("".join(cur))
        return [p.strip() for p in parts]

    def number(self, expr: str, own: str) -> int:
        v = self.value(expr, own)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != int(v):
            raise Unresolved("non_integer_offset")
        return int(v)

    # ---------------------------------------------------------------- targets
    def target(self, text: str, own: str, scope: str | None = None) -> tuple[str, int, int, int, int]:
        text = text.strip()
        m = _TARGET.match(text)
        if not m:
            name = self.names.get((scope, text.upper())) or self.names.get((None, text.upper()))
            if name is None:
                raise Unresolved("unparseable_target")
            return self.target(name, own)
        sheet = self.sheet_of(m.group("qs"), m.group("us"), own)
        r1, c1 = _cell(m.group("c1"))
        r2, c2 = _cell(m.group("c2")) if m.group("c2") else (r1, c1)
        return sheet, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)

    def indirect(self, args: list[str], own: str) -> tuple[str, int, int, int, int]:
        if len(args) > 1:
            style = self.value(args[1], own)
            if style is False or style == 0:
                raise Unresolved("r1c1_style")
        text = self.value(args[0], own)
        if not isinstance(text, str):
            raise Unresolved("non_text_reference")
        return self.target(text, own, own)

    def offset(self, args: list[str], own: str) -> tuple[str, int, int, int, int]:
        if len(args) < 3:
            raise Unresolved("missing_arguments")
        base = args[0]
        if _CALL.search(base):
            raise Unresolved("nested_dynamic_reference")
        sheet, r1, c1, r2, c2 = self.target(base, own)
        dr, dc = self.number(args[1], own), self.number(args[2], own)
        h = self.number(args[3], own) if len(args) > 3 and args[3] else r2 - r1 + 1
        w = self.number(args[4], own) if len(args) > 4 and args[4] else c2 - c1 + 1
        if h < 1 or w < 1:
            raise Unresolved("non_positive_size")
        nr, nc = r1 + dr, c1 + dc
        if nr < 1 or nc < 1 or nr + h - 1 > MAX_ROW or nc + w - 1 > MAX_COL:
            raise Unresolved("target_out_of_bounds")
        return sheet, nr, nc, nr + h - 1, nc + w - 1


def _fmt(t: tuple[str, int, int, int, int]) -> str:
    sheet, r1, c1, r2, c2 = t
    a = f"{L(c1)}{r1}"
    rng = a if (r1, c1) == (r2, c2) else f"{a}:{L(c2)}{r2}"
    q = f"'{sheet}'" if re.search(r"[^A-Za-z0-9_]", sheet) else sheet
    return f"{q}!{rng}"


def resolve_dynamic(wb: WorkbookData, user_names: list[tuple[str, str | None, str]]) -> DynamicReferenceReport:
    names: dict[tuple[str | None, str], str] = {}
    for name, scope, value in user_names:
        v = value.lstrip("=").strip()
        if _TARGET.match(v):
            names[(scope, name.upper())] = v
    res = _Resolver(wb, names)
    resolved: list[ResolvedDynamicRef] = []
    unresolved: list[UnresolvedDynamicRef] = []
    reasons: Counter[str] = Counter()
    edge_counts: dict[tuple[str, str, str], int] = defaultdict(int)
    n_resolved = n_unresolved = n_formulas = n_name_refs = 0
    name_keys = {k for _, k in names}

    for f in wb.formulas:
        own = wb.sheets[f.sheet].name
        cell = f"{own}!{L(f.col)}{f.row}"
        body = f.text[1:] if f.text.startswith("=") else f.text
        upper = body.upper()
        has_call = "INDIRECT" in upper or "OFFSET" in upper
        if not has_call and not name_keys:
            continue  # cheap pre-filter: most formulas use neither
        calls = list(_CALL.finditer(body)) if has_call else []
        name_hits = ([t for t in _NAME_TOKEN.findall(_STRING.sub('""', body)) if t.upper() in name_keys]
                     if name_keys else [])
        if not calls and not name_hits:
            continue
        n_formulas += 1
        for m in calls:
            fn = m.group(1).upper()
            expr = body[m.start():]
            try:
                args, end = _call_args(body, m.end())
                expr = body[m.start():end]
                t = res.indirect(args, own) if fn == "INDIRECT" else res.offset(args, own)
            except Unresolved as exc:
                n_unresolved += 1
                reasons[exc.reason] += 1
                if len(unresolved) < MAX_LISTED:
                    unresolved.append(UnresolvedDynamicRef(cell=cell, function=fn, reason=exc.reason,
                                                           expression=expr[:200]))
                continue
            n_resolved += 1
            if len(resolved) < MAX_LISTED:
                resolved.append(ResolvedDynamicRef(cell=cell, function=fn, expression=expr[:200], target=_fmt(t),
                                                   basis="dynamic_literal"))
            if t[0] != own:
                edge_counts[(t[0], own, "dynamic_literal")] += 1
        for token in dict.fromkeys(name_hits):
            definition = names.get((own, token.upper())) or names.get((None, token.upper()))
            if definition is None:
                continue
            n_name_refs += 1
            try:
                t = res.target(definition, own)
            except Unresolved as exc:
                reasons[f"name_{exc.reason}"] += 1
                continue
            if len(resolved) < MAX_LISTED:
                resolved.append(ResolvedDynamicRef(cell=cell, function="NAME", expression=token, target=_fmt(t),
                                                   basis="defined_name"))
            if t[0] != own:
                edge_counts[(t[0], own, "defined_name")] += 1

    edges = [DynamicEdge(precedent_sheet=p, dependent_sheet=d, reference_count=n, basis=b)
             for (p, d, b), n in sorted(edge_counts.items(), key=lambda kv: -kv[1])]
    return DynamicReferenceReport(
        formulas_examined=n_formulas, resolved=n_resolved, unresolved=n_unresolved,
        unresolved_reasons=dict(reasons.most_common()), defined_name_references=n_name_refs,
        resolved_examples=resolved, unresolved_examples=unresolved, additional_sheet_edges=edges)
