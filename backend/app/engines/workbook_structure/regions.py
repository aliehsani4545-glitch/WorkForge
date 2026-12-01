"""Layout analysis: split each sheet into logical regions and classify them with evidence.

1. **Occupancy** = non-empty cells, merged ranges and data-validation input ranges.
2. **Recursive XY-cut**: a block is split at fully blank rows, then at fully blank columns, until
   no blank line remains inside. A sheet with several unrelated areas therefore yields several regions.
3. **Section headings**: inside a block, a row holding a single text cell (or a merged cell spanning
   most of the block) followed by content starts a new section.
4. **Declared structures** (Excel tables) are taken exactly from the file; autofilter ranges are
   strong evidence of a data table.
5. **Classification**: every region type gets a score from measured features; the confidence
   reflects both the score and the margin over the runner-up, and close calls are marked for review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np
from openpyxl.utils import get_column_letter as L
from openpyxl.utils import range_boundaries

from app.models.workbook_structure import (CellStateCounts, Classification, ColumnInfo, Evidence, Region,
                                           RegionType)

from .cells import (EMPTY, F_CACHED, F_ERROR, F_MISSING, F_UNRESOLVED, F_UNSUPPORTED, LITERAL, STATE_NAMES,
                    T_BOOL, T_DATE, T_NUMBER, T_TEXT, SheetData)

REVIEW_BELOW = 0.6
MAX_DEPTH = 40
WEEKDAYS = {"mån", "tis", "ons", "tor", "fre", "lör", "sön", "måndag", "tisdag", "onsdag", "torsdag", "fredag",
            "lördag", "söndag", "mon", "tue", "wed", "thu", "fri", "sat", "sun", "monday", "tuesday", "wednesday",
            "thursday", "friday", "saturday", "sunday", "ma", "ti", "on", "to", "fr", "lö", "sö"}
LOG_WORDS = re.compile(r"logg|log\b|händelse|registrer|ändr|historik|history|tidsstämpel|timestamp|ångra", re.I)


@dataclass
class Block:
    r1: int  # 0-based, inclusive, relative to the sheet's used range
    c1: int
    r2: int
    c2: int
    title: str | None = None
    declared: str | None = None  # Excel table name
    evidence: list[Evidence] = field(default_factory=list)


def _bbox(mask: np.ndarray) -> tuple[int, int, int, int] | None:
    rows = np.flatnonzero(mask.any(axis=1))
    if rows.size == 0:
        return None
    cols = np.flatnonzero(mask.any(axis=0))
    return int(rows[0]), int(cols[0]), int(rows[-1]), int(cols[-1])


def _cut(occ: np.ndarray, r1: int, c1: int, r2: int, c2: int, out: list[Block], depth: int = 0) -> None:
    sub = occ[r1:r2 + 1, c1:c2 + 1]
    bb = _bbox(sub)
    if bb is None:
        return
    r1, c1, r2, c2 = r1 + bb[0], c1 + bb[1], r1 + bb[2], c1 + bb[3]
    sub = occ[r1:r2 + 1, c1:c2 + 1]
    if depth < MAX_DEPTH:
        for axis in (1, 0):  # blank rows first, then blank columns
            filled = sub.any(axis=axis)
            if filled.all():
                continue
            start = None
            for i, f in enumerate(list(filled) + [False]):
                if f and start is None:
                    start = i
                elif not f and start is not None:
                    if axis == 1:
                        _cut(occ, r1 + start, c1, r1 + i - 1, c2, out, depth + 1)
                    else:
                        _cut(occ, r1, c1 + start, r2, c1 + i - 1, out, depth + 1)
                    start = None
            return
    out.append(Block(r1, c1, r2, c2))


def _heading_rows(sd: SheetData, b: Block) -> list[int]:
    """Rows inside a block that look like section headings: one text cell (or one merged cell
    spanning at least half the width) with content below."""
    width = b.c2 - b.c1 + 1
    if width < 3 or b.r2 - b.r1 < 3:
        return []
    out = []
    merged_rows = {}
    for (mr1, mc1, mr2, mc2) in sd.merged:
        merged_rows.setdefault(mr1 - sd.r0, []).append((mc1 - sd.c0, mc2 - sd.c0))
    for r in range(b.r1 + 1, b.r2):
        states = sd.states[r, b.c1:b.c2 + 1]
        nonempty = np.flatnonzero(states != EMPTY)
        if nonempty.size != 1:
            continue
        j = b.c1 + int(nonempty[0])
        if sd.types[r, j] != T_TEXT:
            continue
        spans = [s for s in merged_rows.get(r, []) if s[0] <= j <= s[1]]
        wide = any(s[1] - s[0] + 1 >= width / 2 for s in spans)
        if wide or sd.text_len[r, j] >= 3:
            below = sd.states[r + 1:min(b.r2, r + 3) + 1, b.c1:b.c2 + 1]
            if (below != EMPTY).sum() >= 2 and (wide or (sd.states[r - 1, b.c1:b.c2 + 1] == EMPTY).all()
                                                 or _bold(sd, r, j)):
                out.append(r)
    return out


def _bold(sd: SheetData, r: int, c: int) -> bool:
    cell = sd.ws._cells.get((r + sd.r0, c + sd.c0)) if sd.ws is not None else None
    try:
        return bool(cell is not None and cell.font is not None and cell.font.b)
    except Exception:  # pragma: no cover - style proxies on damaged files
        return False


def _filled(sd: SheetData, r: int, c: int) -> bool:
    cell = sd.ws._cells.get((r + sd.r0, c + sd.c0)) if sd.ws is not None else None
    try:
        return bool(cell is not None and cell.fill is not None and cell.fill.fill_type not in (None, "none"))
    except Exception:  # pragma: no cover
        return False


def split_blocks(sd: SheetData) -> list[Block]:
    if sd.rows == 0:
        return []
    occ = (sd.states != EMPTY) | sd.covered | sd.dv
    raw: list[Block] = []
    _cut(occ, 0, 0, sd.rows - 1, sd.cols - 1, raw)
    blocks: list[Block] = []
    for b in raw:
        cuts = _heading_rows(sd, b)
        if not cuts:
            blocks.append(b)
            continue
        start = b.r1
        for r in cuts:
            if r - 1 >= start:
                blocks.append(Block(start, b.c1, r - 1, b.c2))
            start = r
        blocks.append(Block(start, b.c1, b.r2, b.c2))
    # Declared Excel tables replace the detected blocks they overlap.
    declared = []
    for name, (c1, r1, c2, r2) in sd.tables:
        d = Block(r1 - sd.r0, c1 - sd.c0, r2 - sd.r0, c2 - sd.c0, declared=name)
        declared.append(d)
    if declared:
        def overlaps(a: Block, b: Block) -> bool:
            return not (a.r2 < b.r1 or b.r2 < a.r1 or a.c2 < b.c1 or b.c2 < a.c1)
        blocks = [b for b in blocks if not any(overlaps(b, d) for d in declared)] + declared
    # A one-cell block directly above another block is its title.
    blocks.sort(key=lambda b: (b.r1, b.c1))
    merged_blocks: list[Block] = []
    for b in blocks:
        area = (b.r2 - b.r1 + 1) * (b.c2 - b.c1 + 1)
        cells = int((sd.states[b.r1:b.r2 + 1, b.c1:b.c2 + 1] != EMPTY).sum())
        if b.declared is None and cells == 1 and area <= 3:
            text = sd.texts.get((b.r1 + sd.r0, b.c1 + sd.c0))
            nxt = next((o for o in blocks if o is not b and 0 < o.r1 - b.r2 <= 2 and o.c1 <= b.c1 <= o.c2), None)
            if text and nxt is not None and nxt.title is None:
                nxt.title = text
                continue
        merged_blocks.append(b)
    return merged_blocks


# ----------------------------------------------------------------------------- features
@dataclass
class Features:
    cells: int
    area: int
    rows: int
    cols: int
    formula_share: float
    text_share: float
    number_share: float
    date_share: float
    long_text_share: float
    merged_share: float
    dv_share: float
    cf: bool
    header_row: int | None
    header_texts: list[str | None]
    consistency: float
    date_header_run: int
    short_code_share: float
    key_value: bool
    autofilter: bool
    has_date_column: bool
    log_words: bool
    states: CellStateCounts
    columns: list[ColumnInfo]


def _is_dateish(sd: SheetData, r: int, c: int, prev: object) -> tuple[bool, object]:
    v = sd.values.get((r + sd.r0, c + sd.c0))
    if v is None:
        return False, None
    t = sd.types[r, c]
    if t == T_DATE:
        return True, v
    if t == T_NUMBER and isinstance(v, (int, float)) and float(v).is_integer() and 1 <= v <= 31:
        return True, int(v)
    if t == T_TEXT and str(v).strip().lower().rstrip(".") in WEEKDAYS:
        return True, str(v)
    return False, None


def _date_run(sd: SheetData, r: int, c1: int, c2: int) -> int:
    best = cur = 0
    prev = None
    for c in range(c1, c2 + 1):
        ok, val = _is_dateish(sd, r, c, prev)
        if ok and (cur == 0 or type(val) is type(prev)):
            cur += 1
        else:
            cur = 1 if ok else 0
        prev = val
        best = max(best, cur)
    return best


def features(sd: SheetData, b: Block) -> Features:
    st = sd.states[b.r1:b.r2 + 1, b.c1:b.c2 + 1]
    ty = sd.types[b.r1:b.r2 + 1, b.c1:b.c2 + 1]
    nonempty = st != EMPTY
    cells = int(nonempty.sum())
    area = st.size
    formula = np.isin(st, (F_CACHED, F_MISSING, F_ERROR, F_UNRESOLVED, F_UNSUPPORTED))
    literal = st == LITERAL
    lit_text = literal & (ty == T_TEXT)
    long_text = lit_text & (sd.text_len[b.r1:b.r2 + 1, b.c1:b.c2 + 1] > 60)
    counts = np.bincount(st.ravel().astype(np.int64), minlength=7)
    states = CellStateCounts(**{STATE_NAMES[i]: int(counts[i]) for i in range(7)})
    nrows, ncols = b.r2 - b.r1 + 1, b.c2 - b.c1 + 1

    # Header: first of the top 3 rows where most filled cells are literal text and the rows below differ.
    header_row = None
    for k in range(min(3, nrows - 1)):
        row_st, row_ty = st[k], ty[k]
        filled = row_st != EMPTY
        if filled.sum() < max(2, 0.5 * ncols * 0.6):
            continue
        text_share = ((row_st == LITERAL) & (row_ty == T_TEXT)).sum() / max(1, filled.sum())
        below = st[k + 1:]
        below_ty = ty[k + 1:]
        below_text = ((below == LITERAL) & (below_ty == T_TEXT)).sum() / max(1, (below != EMPTY).sum())
        styled = _bold(sd, b.r1 + k, b.c1 + int(np.flatnonzero(filled)[0])) or _filled(
            sd, b.r1 + k, b.c1 + int(np.flatnonzero(filled)[0]))
        if text_share >= 0.8 and (below_text < 0.7 or styled):
            header_row = k
            break
    data_st = st[header_row + 1:] if header_row is not None else st
    data_ty = ty[header_row + 1:] if header_row is not None else ty
    columns: list[ColumnInfo] = []
    cons = []
    header_texts: list[str | None] = []
    for j in range(ncols):
        col_st, col_ty = data_st[:, j], data_ty[:, j]
        filled = col_st != EMPTY
        kinds: dict[str, int] = {}
        for code, name in ((T_TEXT, "text"), (T_NUMBER, "number"), (T_DATE, "date"), (T_BOOL, "bool")):
            n = int((filled & (col_ty == code) & (col_st == LITERAL)).sum())
            if n:
                kinds[name] = n
        nf = int((filled & (col_st != LITERAL)).sum())
        if nf:
            kinds["formula"] = nf
        unknown = int((col_st == F_MISSING).sum())
        total = int(filled.sum())
        dom = max(kinds, key=kinds.get) if kinds else "empty"
        if total:
            cons.append(kinds[dom] / total)
        if kinds and kinds[dom] / max(1, total) < 0.6:
            dom = "mixed"
        head = sd.texts.get((b.r1 + header_row + sd.r0, b.c1 + j + sd.c0)) if header_row is not None else None
        header_texts.append(head)
        columns.append(ColumnInfo(column=L(b.c1 + j + sd.c0), header=head, dominant_type=dom, type_counts=kinds,
                                  unknown_count=unknown))
    consistency = float(np.mean(cons)) if cons else 0.0
    date_run = max((_date_run(sd, r, b.c1, b.c2) for r in range(b.r1, min(b.r2, b.r1 + 3) + 1)), default=0)
    data_lit_text = (data_st == LITERAL) & (data_ty == T_TEXT)
    first = b.r1 + (header_row + 1 if header_row is not None else 0)
    lens = sd.text_len[first:b.r2 + 1, b.c1:b.c2 + 1]
    short = int((data_lit_text & (lens > 0) & (lens <= 4)).sum())
    short_share = short / max(1, int(data_lit_text.sum()))
    key_value = (ncols in (2, 3) and nrows >= 3 and
                 ((st[:, 0] == LITERAL) & (ty[:, 0] == T_TEXT)).sum() >= 0.7 * (st[:, 0] != EMPTY).sum() and
                 (st[:, 1:] != EMPTY).any(axis=1).sum() >= 0.6 * nrows)
    if not key_value and ncols >= 4 and nrows >= 3:
        # label/value pairs side by side (e.g. A label, B value, D label, E value)
        label_cols = [j for j in range(ncols) if ((st[:, j] == LITERAL) & (ty[:, j] == T_TEXT)).sum()
                      >= 0.7 * max(1, (st[:, j] != EMPTY).sum()) and (st[:, j] != EMPTY).sum() >= 3]
        key_value = bool(label_cols) and header_row is None and consistency < 0.9 and len(label_cols) * 2 >= ncols - 1
    af = False
    if sd.autofilter:
        try:
            c1, r1, c2, r2 = range_boundaries(sd.autofilter)
            af = not (r2 - sd.r0 < b.r1 or b.r2 < r1 - sd.r0 or c2 - sd.c0 < b.c1 or b.c2 < c1 - sd.c0)
        except ValueError:
            af = False
    cf = any(not (r2 - sd.r0 < b.r1 or b.r2 < r1 - sd.r0 or c2 - sd.c0 < b.c1 or b.c2 < c1 - sd.c0)
             for (c1, r1, c2, r2) in sd.cf_ranges)
    head_text = " ".join(t for t in header_texts if t) + " " + (b.title or "")
    return Features(
        cells=cells, area=area, rows=nrows, cols=ncols,
        formula_share=float(formula.sum()) / max(1, cells), text_share=float(lit_text.sum()) / max(1, cells),
        number_share=float((literal & (ty == T_NUMBER)).sum()) / max(1, cells),
        date_share=float((literal & (ty == T_DATE)).sum()) / max(1, cells),
        long_text_share=float(long_text.sum()) / max(1, int(lit_text.sum())),
        merged_share=float(sd.covered[b.r1:b.r2 + 1, b.c1:b.c2 + 1].sum()) / max(1, area),
        dv_share=float(sd.dv[b.r1:b.r2 + 1, b.c1:b.c2 + 1].sum()) / max(1, area), cf=cf,
        header_row=header_row, header_texts=header_texts, consistency=consistency, date_header_run=date_run,
        short_code_share=short_share, key_value=bool(key_value), autofilter=af,
        has_date_column=any(c.dominant_type == "date" for c in columns),
        log_words=bool(LOG_WORDS.search(head_text)), states=states, columns=columns)


def classify(f: Features, *, hidden: bool, inbound: int, inbound_sheets: int, outbound: int,
             declared: bool) -> tuple[RegionType, float, list[Classification], list[Evidence], list[str]]:
    ev: dict[RegionType, list[Evidence]] = {t: [] for t in RegionType}

    def add(t: RegionType, kind: str, detail: str, w: float) -> None:
        ev[t].append(Evidence(kind=kind, detail=detail, weight=round(w, 3)))

    if declared:
        add(RegionType.excel_table, "declared_table", "Declared as a structured Excel table in the file", 1.0)
    if f.formula_share >= 0.6 and f.cells >= 20:
        add(RegionType.calculation, "formula_share", f"{f.formula_share:.0%} of filled cells are formulas", 0.5)
        if f.cells >= 500:
            add(RegionType.calculation, "size", f"{f.cells} filled cells", 0.15)
        if inbound:
            add(RegionType.calculation, "read_by_formulas", f"read by {inbound} formula references", 0.15)
        if hidden:
            add(RegionType.calculation, "hidden_sheet", "on a hidden sheet", 0.1)
    if f.date_header_run >= 7:
        add(RegionType.schedule_matrix, "date_axis", f"{f.date_header_run} consecutive day/date headers", 0.5)
        if f.short_code_share >= 0.5:
            add(RegionType.schedule_matrix, "short_codes", f"{f.short_code_share:.0%} of text cells are short codes",
                0.25)
        if f.cols >= 8 and f.rows >= 3:
            add(RegionType.schedule_matrix, "matrix_shape", f"{f.rows} x {f.cols} grid", 0.1)
    if f.header_row is not None:
        add(RegionType.data_table, "header_row", "a text header row above differently typed rows", 0.3)
        if f.consistency >= 0.75:
            add(RegionType.data_table, "column_consistency",
                f"columns are {f.consistency:.0%} consistent in type", 0.3)
        if f.rows >= 6:
            add(RegionType.data_table, "rows", f"{f.rows - 1} data rows", 0.15)
    if f.autofilter:
        add(RegionType.data_table, "autofilter", "covered by the sheet's autofilter", 0.25)
    if f.dv_share >= 0.2 and f.formula_share < 0.5:
        add(RegionType.data_table, "input_validation", f"{f.dv_share:.0%} of cells have data validation (input)", 0.1)
    if f.has_date_column and f.rows >= 15 and f.formula_share < 0.3 and f.header_row is not None:
        add(RegionType.log, "dated_rows", "many dated rows of literal values", 0.35)
        if f.log_words:
            add(RegionType.log, "header_words", "headings mention log/registration/history (text hint)", 0.15)
    if f.key_value:
        add(RegionType.configuration, "label_value_pairs", "labels next to single values (settings layout)", 0.45)
        if f.dv_share > 0:
            add(RegionType.configuration, "validated_inputs", "values restricted by data validation", 0.15)
        if inbound_sheets >= 2:
            add(RegionType.configuration, "read_by_many_sheets", f"read by formulas on {inbound_sheets} sheets", 0.25)
        if f.cells <= 300:
            add(RegionType.configuration, "small", f"{f.cells} filled cells", 0.05)
    if f.formula_share <= 0.2 and f.header_row is not None and inbound >= 10 and f.rows >= 3:
        add(RegionType.lookup, "read_by_lookups", f"mostly literal values read by {inbound} references", 0.55)
    if f.merged_share >= 0.08:
        add(RegionType.dashboard, "merged_layout", f"{f.merged_share:.0%} of the area is merged cells", 0.25)
    if f.consistency < 0.6 and f.cells >= 10:
        add(RegionType.dashboard, "mixed_layout", f"columns mix types ({f.consistency:.0%} consistent)", 0.15)
    if outbound and f.formula_share >= 0.2:
        add(RegionType.dashboard, "reads_other_sheets", f"{outbound} references to other sheets", 0.2)
    if f.cf and not hidden:
        add(RegionType.dashboard, "conditional_formatting", "conditional formatting on a visible sheet", 0.1)
    if hidden:
        add(RegionType.dashboard, "hidden_sheet", "hidden sheets are rarely dashboards", -0.3)
    if f.long_text_share >= 0.3 and f.formula_share < 0.1:
        add(RegionType.documentation, "long_text", f"{f.long_text_share:.0%} of text cells are long sentences", 0.6)
        if f.merged_share > 0.05:
            add(RegionType.documentation, "merged_text", "text in merged cells", 0.1)
    if f.dv_share >= 0.3 and f.header_row is None and f.cells < 200:
        add(RegionType.form, "input_cells", f"{f.dv_share:.0%} of cells are validated inputs without a header",
            0.45)

    scores = {t: sum(e.weight for e in evs) for t, evs in ev.items() if evs}
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    uncertainties: list[str] = []
    if not ranked or ranked[0][1] <= 0.2:
        uncertainties.append("No structural pattern matched clearly.")
        return RegionType.unknown, 0.2, [], ev.get(RegionType.unknown, []), uncertainties
    top_t, top_s = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0.0
    margin = top_s - second
    conf = min(1.0, top_s) * (0.6 + 0.4 * min(1.0, margin / 0.3))
    if len(ranked) > 1 and margin < 0.15:
        uncertainties.append(f"Close call between {top_t.value} and {ranked[1][0].value}.")
    if f.states.formula_missing_cache:
        uncertainties.append(f"{f.states.formula_missing_cache} formula cells have no cached value; their values "
                             "are unknown.")
    alts = [Classification(category=t.value, confidence=round(min(1.0, s), 2), evidence=ev[t])
            for t, s in ranked[1:4] if s > 0]
    return top_t, round(conf, 2), alts, ev[top_t], uncertainties


def region_id(sd: SheetData, b: Block) -> str:
    return f"rg:{sd.name}!{block_range(sd, b)}"


def block_range(sd: SheetData, b: Block) -> str:
    return f"{L(b.c1 + sd.c0)}{b.r1 + sd.r0}:{L(b.c2 + sd.c0)}{b.r2 + sd.r0}"


def build_region(sd: SheetData, b: Block, f: Features, *, inbound: int, inbound_sheets: int,
                 outbound: int) -> Region:
    hidden = sd.state != "visible"
    t, conf, alts, ev, unc = classify(f, hidden=hidden, inbound=inbound, inbound_sheets=inbound_sheets,
                                      outbound=outbound, declared=b.declared is not None)
    if b.declared is not None:
        # The type of a declared table is read from the file, not inferred.
        t, conf = RegionType.excel_table, 1.0
    labels = []
    if hidden and (inbound or outbound):
        labels.append("hidden_operational")
    if f.states.formula_missing_cache:
        labels.append("has_unknown_values")
    return Region(
        region_id=region_id(sd, b), sheet=sd.name, range=block_range(sd, b),
        detection="declared" if b.declared else "detected", type=t, labels=labels, confidence=conf,
        needs_review=conf < REVIEW_BELOW and b.declared is None, alternatives=alts, evidence=ev,
        uncertainties=unc, header_row=(b.r1 + f.header_row + sd.r0) if f.header_row is not None else None,
        columns=f.columns[:200], cell_states=f.states, referenced_by_formulas=inbound, references_out=outbound,
        title=b.title or b.declared)
