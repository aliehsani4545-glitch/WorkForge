"""Reference extraction and normalisation (pure functions, no workbook)."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st
from openpyxl.utils import get_column_letter

from app.engines.workbook_xray.formula import parse_formula
from app.engines.workbook_xray.references import NameContext


def ctx() -> NameContext:
    return NameContext(
        sheets={"sheet1": "Sheet1", "o'brien": "O'Brien", "data": "Data"},
        workbook_names={"overtimerate"},
        sheet_names={"data": {"localrate"}},
        tables={"stafftable"},
    )


def refs(formula: str, sheet: str = "Sheet1", row: int = 1, col: int = 1):
    return parse_formula(formula, sheet, row, col, ctx()).refs


def one(formula: str, **kw):
    (r,) = refs(formula, **kw)
    return r


def test_cell_range_column_row_kinds():
    r = one("=$B$4")
    assert (r.kind, r.sheet, r.target) == ("cell", None, "B4")
    r = one("=Sheet1!B4:F4")
    assert (r.kind, r.sheet, r.target) == ("range", "Sheet1", "B4:F4")
    r = one("=SUM(A:C)")
    assert (r.kind, r.target) == ("whole_column", "A:C")
    r = one("=SUM($3:5)")
    assert (r.kind, r.target) == ("whole_row", "3:5")


def test_quoted_sheet_names_with_escaped_quote_and_spaces():
    r = one("='O''Brien'!A1")
    assert (r.kind, r.sheet, r.target) == ("cell", "O'Brien", "A1")
    r = one("=SUM('My Sheet'!$A$1:B2)")
    assert (r.kind, r.sheet, r.target) == ("range", "My Sheet", "A1:B2")


def test_named_references():
    r = refs("=A1*OvertimeRate")[1]
    assert (r.kind, r.target) == ("named", "OvertimeRate")
    # sheet-scoped name, used on its own sheet
    r = one("=LocalRate", sheet="Data")
    assert r.kind == "named"
    # not a valid A1 reference -> named (undefined)
    r = one("=NoSuchName")
    assert (r.kind, r.target) == ("named", "NoSuchName")


def test_structured_references():
    r = one("=SUM(StaffTable[Hours])")
    assert (r.kind, r.target) == ("structured", "StaffTable[Hours]")
    r = one("=StaffTable[[#This Row],[Hourly rate]]")
    assert r.kind == "structured"
    r = one("=[@Hours]*2")
    assert r.kind == "structured"


def test_external_references():
    r = one("=[1]Sheet1!A1")
    assert (r.kind, r.external_workbook, r.sheet, r.target) == ("external", "1", "Sheet1", "A1")
    r = one(r"='C:\Data\[Book.xlsx]Rates'!$B$2")
    assert (r.kind, r.external_workbook, r.sheet, r.target) == ("external", "C:\\Data\\Book.xlsx", "Rates", "B2")
    r = one("='[Book 1.xlsx]My Sheet'!A1:B3")
    assert (r.kind, r.external_workbook, r.sheet, r.target) == ("external", "Book 1.xlsx", "My Sheet", "A1:B3")


def test_error_references():
    r = one("=#REF!+1")
    assert (r.kind, r.target) == ("error", "#REF!")
    r = one("=Sheet2!#REF!")
    assert (r.kind, r.sheet) == ("error", "Sheet2")
    pf = parse_formula("=A1/0+#DIV/0!", "Sheet1", 1, 1, ctx())
    assert pf.has_error_literal
    assert not parse_formula('="#REF!"', "Sheet1", 1, 1, ctx()).has_error_literal


def test_out_of_bounds_flag():
    assert one("=A1048577").out_of_bounds
    assert one("=XFE1").out_of_bounds
    assert not one("=XFD1048576").out_of_bounds


def test_function_names_and_flags():
    pf = parse_formula('=_xlfn.XLOOKUP("a",A1:A3,B1:B3)+sum(1)+IF(NOW()>0,INDIRECT("A1"),0)', "Sheet1", 1, 1, ctx())
    assert pf.functions == ["XLOOKUP", "SUM", "IF", "NOW", "INDIRECT"]
    assert pf.is_volatile and pf.has_dynamic_reference
    pf = parse_formula("=TODAY()", "Sheet1", 1, 1, ctx())
    assert pf.is_volatile and not pf.has_dynamic_reference
    pf = parse_formula("=SUM(A1:INDEX(B:B,3))", "Sheet1", 1, 1, ctx())
    assert "INDEX" in pf.functions and [r.target for r in pf.refs] == ["A1", "B:B"]


def norm(formula: str, row: int, col: int, sheet: str = "Sheet1") -> str:
    return parse_formula(formula, sheet, row, col, ctx()).normalized


def test_normalisation_copied_down_a_column():
    assert norm("=SUM(B4:F4)", 4, 7) == norm("=SUM(B5:F5)", 5, 7) == "=SUM(R[0]C[-5]:R[0]C[-1])"
    assert norm("=SUM(B24:E24)", 24, 7) == "=SUM(R[0]C[-5]:R[0]C[-2])"


def test_normalisation_absolute_mixed_and_whole_ranges():
    assert norm("=$B$4", 10, 10) == "=R4C2"
    assert norm("=B$4+$B10", 10, 3) == "=R4C[-1]+R[0]C2"
    assert norm("=SUM(A:A)", 5, 3) == "=SUM(C[-2]:C[-2])"
    assert norm("=SUM($2:2)", 5, 3) == "=SUM(R2:R[-3])"
    assert norm("=data!A1", 1, 1) == norm("=Data!A1", 1, 1) == norm("='Data'!A1", 1, 1) == "=DATA!R[0]C[0]"


def test_normalisation_whitespace_case_strings_and_intersection():
    assert norm('=sum( a1 , "Hi there" )', 1, 2) == norm('=SUM(A1,"Hi there")', 1, 2) == '=SUM(R[0]C[-1],"Hi there")'
    assert norm('="a b"', 1, 1) != norm('="ab"', 1, 1)
    # a space between two references is the intersection operator and is kept
    assert norm("=A1:B2 B1:B3", 5, 5) == "=R[-4]C[-4]:R[-3]C[-3] R[-4]C[-3]:R[-2]C[-3]"


_FUNCS = st.sampled_from(["SUM", "MAX", "AVERAGE", "ABS"])
_REF = st.tuples(st.integers(-5, 5), st.integers(-5, 5), st.integers(0, 3),  # dr, dc, height-1
                 st.booleans())                                               # absolute?


def _a1(row: int, col: int, absolute: bool) -> str:
    d = "$" if absolute else ""
    return f"{d}{get_column_letter(col)}{d}{row}"


def _build(row: int, col: int, parts, funcs, shift_r: int, shift_c: int) -> str:
    terms = []
    for (dr, dc, h, absolute), fn in zip(parts, funcs, strict=False):
        if absolute:  # absolute refs stay put when the formula is shifted
            r0, c0 = 20 + dr, 20 + dc
        else:
            r0, c0 = row + dr + shift_r, col + dc + shift_c
        ref = _a1(r0, c0, absolute)
        if h:
            ref += ":" + _a1(r0 + h, c0, absolute)
        terms.append(f"{fn}({ref})")
    return "=" + "+".join(terms)


@settings(deadline=None, max_examples=200)
@given(row=st.integers(10, 200), col=st.integers(10, 100), parts=st.lists(_REF, min_size=1, max_size=5),
       funcs=st.lists(_FUNCS, min_size=5, max_size=5), shift_r=st.integers(-4, 500), shift_c=st.integers(-4, 300))
def test_property_consistent_shift_preserves_normalised_form(row, col, parts, funcs, shift_r, shift_c):
    original = _build(row, col, parts, funcs, 0, 0)
    shifted = _build(row, col, parts, funcs, shift_r, shift_c)
    assert norm(original, row, col) == norm(shifted, row + shift_r, col + shift_c)


@settings(deadline=None, max_examples=100)
@given(row=st.integers(10, 200), col=st.integers(10, 100), dr=st.integers(-5, 5), dc=st.integers(-5, 5),
       shift=st.integers(1, 50))
def test_property_inconsistent_shift_changes_normalised_form(row, col, dr, dc, shift):
    # moving the formula cell without moving its relative reference changes the pattern
    formula = f"=SUM({_a1(row + dr, col + dc, False)})"
    assert norm(formula, row, col) != norm(formula, row + shift, col)
