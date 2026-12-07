"""Static parsing of one formula: references, functions, flags, normalised form.

Normalisation
-------------
Every A1 reference is rewritten relative to the formula cell in R1C1 style:
relative parts become ``R[dr]`` / ``C[dc]`` (``R[0]`` is always written),
``$``-absolute parts become ``R4`` / ``C2``. Sheet prefixes are kept
(upper-cased), function names are upper-cased with ``_xlfn.`` / ``_xlws.``
prefixes removed, names / structured references are upper-cased (Excel is
case-insensitive), string literals are kept verbatim and whitespace is dropped
except where it acts as Excel's intersection operator (kept as one space).
Formulas copied along a row or column therefore share one normalised form.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from openpyxl.formula.tokenizer import Token, Tokenizer

from .references import NameContext, ParsedRef, normalise_reference, parse_reference

VOLATILE_FUNCTIONS = frozenset({"NOW", "TODAY", "RAND", "RANDBETWEEN", "OFFSET", "INDIRECT", "CELL", "INFO"})
DYNAMIC_FUNCTIONS = frozenset({"INDIRECT", "OFFSET"})
LOCAL_NAME_FUNCTIONS = frozenset({"LET", "LAMBDA"})
ERROR_LITERALS = ("#REF!", "#NAME?", "#DIV/0!", "#VALUE!", "#N/A", "#NUM!", "#NULL!")
_FUNC_PREFIXES = ("_XLFN.", "_XLWS.")


@dataclass
class ParsedFormula:
    formula: str
    normalized: str
    refs: list[ParsedRef] = field(default_factory=list)
    functions: list[str] = field(default_factory=list)   # unique, in order of first use
    is_volatile: bool = False
    has_dynamic_reference: bool = False
    has_error_literal: bool = False
    parse_error: str | None = None

    @property
    def defines_local_names(self) -> bool:
        return any(f in LOCAL_NAME_FUNCTIONS for f in self.functions)


def clean_function_name(name: str) -> str:
    up = name.upper()
    changed = True
    while changed:
        changed = False
        for p in _FUNC_PREFIXES:
            if up.startswith(p):
                up = up[len(p):]
                changed = True
    return up


# Token-shape cache: formulas copied along a row or column differ only in digits, and digits never move token
# boundaries (scientific-notation numbers such as 1E+5 are excluded, because the tokenizer treats their sign
# specially). The tokens of one formula per shape are reused for every formula of the same shape by slicing the
# text at the cached boundaries. A cached entry is used only after checking that the token values joined back give
# the formula text exactly; otherwise the formula is tokenised normally.
_SHAPE_CACHE: dict[str, list[tuple[int, int, str, str]]] = {}
_SHAPE_CACHE_MAX = 50_000
_DIGIT_RE = re.compile(r"[0-9]")
_SCI_RE = re.compile(r"[0-9.][eE][+-]")


def tokenize(formula: str) -> list[Token]:
    """openpyxl tokens of ``formula`` (same result as ``Tokenizer(formula).items``), cached by shape."""
    if _SCI_RE.search(formula):
        return Tokenizer(formula).items
    key = _DIGIT_RE.sub("0", formula)
    spans = _SHAPE_CACHE.get(key)
    if spans is not None:
        return [Token(formula[a:b], t, st) for a, b, t, st in spans]
    items = Tokenizer(formula).items
    pos = len(formula) - len("".join(i.value for i in items))
    if pos not in (0, 1) or formula[pos:] != "".join(i.value for i in items):
        return items
    out: list[tuple[int, int, str, str]] = []
    for i in items:
        out.append((pos, pos + len(i.value), i.type, i.subtype))
        pos += len(i.value)
    if len(_SHAPE_CACHE) >= _SHAPE_CACHE_MAX:
        _SHAPE_CACHE.clear()
    _SHAPE_CACHE[key] = out
    return items


def _is_operandish_end(tok: Token) -> bool:
    return tok.type == Token.OPERAND or tok.subtype == Token.CLOSE


def _is_operandish_start(tok: Token) -> bool:
    return tok.type == Token.OPERAND or tok.subtype == Token.OPEN


def parse_formula(formula: str, sheet: str, row: int, col: int, ctx: NameContext) -> ParsedFormula:
    """Parse ``formula`` (text starting with '=') located at (row, col) on ``sheet``."""
    try:
        items = tokenize(formula)
    except Exception as exc:  # TokenizerError and anything unexpected on malformed text
        return ParsedFormula(formula=formula, normalized="=" + formula.lstrip("=").strip().upper(),
                             parse_error=str(exc) or type(exc).__name__,
                             has_error_literal=any(e in formula.upper() for e in ERROR_LITERALS))

    out: list[str] = []
    refs: list[ParsedRef] = []
    functions: list[str] = []
    seen_funcs: set[str] = set()
    has_error = False
    n = len(items)
    for idx, tok in enumerate(items):
        if tok.type == Token.WSPACE:
            prev = next((items[j] for j in range(idx - 1, -1, -1) if items[j].type != Token.WSPACE), None)
            nxt = next((items[j] for j in range(idx + 1, n) if items[j].type != Token.WSPACE), None)
            if prev is not None and nxt is not None and _is_operandish_end(prev) and _is_operandish_start(nxt):
                out.append(" ")  # intersection operator
            continue
        if tok.type == Token.FUNC and tok.subtype == Token.OPEN:
            body = tok.value[:-1]
            ref_prefix = ""
            if ":" in body:  # e.g. 'A1:INDEX(' -> range start 'A1' + function INDEX
                head, _, body = body.rpartition(":")
                pref = parse_reference(head, sheet, ctx)
                refs.append(pref)
                ref_prefix = normalise_reference(pref, row, col) + ":"
            name = clean_function_name(body)
            if name and name not in seen_funcs:
                seen_funcs.add(name)
                functions.append(name)
            out.append(ref_prefix + name + "(")
            continue
        if tok.type == Token.OPERAND:
            if tok.subtype == Token.RANGE:
                ref = parse_reference(tok.value, sheet, ctx)
                refs.append(ref)
                if ref.kind == "error":
                    has_error = True
                out.append(normalise_reference(ref, row, col))
                continue
            if tok.subtype == Token.ERROR:
                has_error = True
                up = tok.value.upper()
                if up == "#REF!":
                    refs.append(ParsedRef(raw=tok.value, kind="error", target="#REF!"))
                out.append(up)
                continue
            if tok.subtype == Token.TEXT:
                out.append(tok.value)
                continue
            out.append(tok.value.upper())
            continue
        out.append(tok.value)

    return ParsedFormula(
        formula=formula,
        normalized="=" + "".join(out),
        refs=refs,
        functions=functions,
        is_volatile=bool(seen_funcs & VOLATILE_FUNCTIONS),
        has_dynamic_reference=bool(seen_funcs & DYNAMIC_FUNCTIONS),
        has_error_literal=has_error,
    )
