"""Compact, persisted dependency index for on-demand graph exploration (Workbook X-Ray).

The in-memory graph of an analysis is bounded by an expansion budget; this index is not. It stores, as numpy
arrays (saved with ``allow_pickle=False``):

* every formula cell (sheet, row, col), its formula text, its cached-value state and flags;
* every non-empty constant cell (sheet, row, col) and its value kind;
* every static reference *area* a formula reads: (source cell, target sheet, c1, r1, c2, r2).

Queries are exact containment tests on the areas, so "which cells reference this range", "what does this cell
depend on" and "expand this range" never depend on the analysis budget. What the index cannot know is stated in
every answer: dynamic references (INDIRECT / OFFSET), defined names that are not static ranges, unresolved
structured references and references to other workbooks are not areas.

Cell keys pack (sheet index, row, column) into one int64: ``sheet << 35 | row << 14 | col`` (rows need 21 bits).
"""

from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass

import numpy as np
from openpyxl.utils import column_index_from_string, get_column_letter

from app.models.xray import XRayGraphEdge, XRayGraphNode, XRayGraphQuery, XRayNodeHit, XRayRangeDetail

FORMAT = "workforge.xray-index/1"
FLAG_DYNAMIC, FLAG_PARSE_ERROR, FLAG_UNRESOLVED = 1, 2, 4
STATE_CODES = ["cached_number", "cached_zero", "cached_text", "cached_empty_text", "cached_bool", "cached_error",
               "missing_cache", "not_read"]
KIND_CODES = ["number", "zero", "text", "empty_text", "bool", "error", "date"]
MAX_ROW, MAX_COL = 1_048_576, 16_384
SHEET_SHIFT = 35
ROW_MASK = (1 << 21) - 1
_ADDR_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?([0-9]{1,7})(?::\$?([A-Za-z]{1,3})\$?([0-9]{1,7}))?$")
_COLS_RE = re.compile(r"^\$?([A-Za-z]{1,3}):\$?([A-Za-z]{1,3})$")
_ROWS_RE = re.compile(r"^\$?([0-9]{1,7}):\$?([0-9]{1,7})$")


def key(sheet: int, row: int, col: int) -> int:
    return (sheet << SHEET_SHIFT) | (row << 14) | col


def addr(row: int, col: int) -> str:
    return f"{get_column_letter(col)}{row}"


def parse_target(text: str, sheets: list[str]) -> tuple[int, tuple[int, int, int, int]] | None:
    """'Sheet!A1', 'Sheet!A1:B9', 'Sheet!A:A', 'Sheet!3:3' (quotes optional) -> (sheet index, (c1, r1, c2, r2))."""
    text = text.strip()
    if "!" not in text:
        return None
    sheet, _, target = text.rpartition("!")
    if sheet.startswith("'") and sheet.endswith("'") and len(sheet) >= 2:
        sheet = sheet[1:-1].replace("''", "'")
    lower = {s.lower(): i for i, s in enumerate(sheets)}
    si = lower.get(sheet.lower())
    if si is None:
        return None
    target = target.strip()
    m = _ADDR_RE.match(target)
    if m:
        c1, r1 = column_index_from_string(m.group(1).upper()), int(m.group(2))
        c2, r2 = (column_index_from_string(m.group(3).upper()), int(m.group(4))) if m.group(3) else (c1, r1)
    elif (m := _COLS_RE.match(target)):
        c1, c2, r1, r2 = column_index_from_string(m.group(1).upper()), column_index_from_string(m.group(2).upper()), 1, MAX_ROW
    elif (m := _ROWS_RE.match(target)):
        c1, c2, r1, r2 = 1, MAX_COL, int(m.group(1)), int(m.group(2))
    else:
        return None
    c1, c2 = sorted((c1, c2))
    r1, r2 = sorted((r1, r2))
    if not (1 <= r1 <= MAX_ROW and 1 <= r2 <= MAX_ROW and 1 <= c1 <= MAX_COL and 1 <= c2 <= MAX_COL):
        return None
    return si, (c1, r1, c2, r2)


class IndexBuilder:
    def __init__(self, sheets: list[str]) -> None:
        self.sheets = sheets
        self.sheet_ix = {s: i for i, s in enumerate(sheets)}
        self.f_keys: list[int] = []
        self.f_state: list[int] = []
        self.f_flags: list[int] = []
        self.f_text: list[bytes] = []
        self.c_keys: list[int] = []
        self.c_kind: list[int] = []
        self.refs: list[tuple[int, int, int, int, int, int]] = []   # src key, tgt sheet, c1, r1, c2, r2

    def add_formula(self, sheet: str, row: int, col: int, text: str, state: str, flags: int) -> int:
        k = key(self.sheet_ix[sheet], row, col)
        self.f_keys.append(k)
        self.f_state.append(STATE_CODES.index(state) if state in STATE_CODES else STATE_CODES.index("not_read"))
        self.f_flags.append(flags)
        self.f_text.append(text.encode("utf-8"))
        return k

    def add_constant(self, sheet: str, row: int, col: int, kind: str) -> None:
        self.c_keys.append(key(self.sheet_ix[sheet], row, col))
        self.c_kind.append(KIND_CODES.index(kind) if kind in KIND_CODES else KIND_CODES.index("text"))

    def add_ref(self, src_key: int, tgt_sheet: str, bounds: tuple[int, int, int, int]) -> None:
        ti = self.sheet_ix.get(tgt_sheet)
        if ti is None:
            return
        c1, r1, c2, r2 = bounds
        self.refs.append((src_key, ti, c1, r1, c2, r2))

    def to_bytes(self) -> bytes:
        f_keys = np.array(self.f_keys, dtype=np.int64)
        order = np.argsort(f_keys, kind="stable")
        texts = [self.f_text[i] for i in order]
        offsets = np.zeros(len(texts) + 1, dtype=np.int64)
        if texts:
            offsets[1:] = np.cumsum([len(t) for t in texts])
        blob = np.frombuffer(b"".join(texts), dtype=np.uint8) if texts else np.zeros(0, dtype=np.uint8)
        c_keys = np.array(self.c_keys, dtype=np.int64)
        c_order = np.argsort(c_keys, kind="stable")
        refs = np.array(self.refs, dtype=np.int64).reshape(-1, 6)
        r_order = np.lexsort((refs[:, 0], refs[:, 1])) if len(refs) else np.zeros(0, dtype=np.int64)
        meta = json.dumps({"format": FORMAT, "sheets": self.sheets}).encode("utf-8")
        buf = io.BytesIO()
        np.savez_compressed(
            buf, meta=np.frombuffer(meta, dtype=np.uint8),
            f_keys=f_keys[order], f_state=np.array(self.f_state, dtype=np.int8)[order],
            f_flags=np.array(self.f_flags, dtype=np.int8)[order], f_text=blob, f_off=offsets,
            c_keys=c_keys[c_order], c_kind=np.array(self.c_kind, dtype=np.int8)[c_order],
            refs=refs[r_order])
        return buf.getvalue()


@dataclass
class _Node:
    id: str
    sheet: str
    kind: str
    depth: int
    formula: str | None = None
    value_state: str | None = None
    cell_count: int | None = None


class XRayIndex:
    """Read-only queries over a stored index (see module docstring)."""

    def __init__(self, data: bytes) -> None:
        with np.load(io.BytesIO(data), allow_pickle=False) as z:
            meta = json.loads(bytes(z["meta"]).decode("utf-8"))
            if meta.get("format") != FORMAT:
                raise ValueError("unsupported index format")
            self.sheets: list[str] = meta["sheets"]
            self.f_keys = z["f_keys"]
            self.f_state = z["f_state"]
            self.f_flags = z["f_flags"]
            self.f_text = z["f_text"]
            self.f_off = z["f_off"]
            self.c_keys = z["c_keys"]
            self.c_kind = z["c_kind"]
            refs = z["refs"]
        self.r_src = refs[:, 0].copy()
        self.r_sheet = refs[:, 1].copy()
        self.r_c1, self.r_r1, self.r_c2, self.r_r2 = (refs[:, i].copy() for i in range(2, 6))
        # refs are sorted by (target sheet, source); slices per target sheet for dependents queries
        self.sheet_slices = {i: (int(np.searchsorted(self.r_sheet, i, "left")),
                                 int(np.searchsorted(self.r_sheet, i, "right"))) for i in range(len(self.sheets))}
        self.src_order = np.argsort(self.r_src, kind="stable")
        self.src_sorted = self.r_src[self.src_order]

    # ------------------------------------------------------------- cell facts
    def _formula_pos(self, k: int) -> int | None:
        i = int(np.searchsorted(self.f_keys, k))
        return i if i < len(self.f_keys) and int(self.f_keys[i]) == k else None

    def _constant_kind(self, k: int) -> str | None:
        i = int(np.searchsorted(self.c_keys, k))
        return KIND_CODES[int(self.c_kind[i])] if i < len(self.c_keys) and int(self.c_keys[i]) == k else None

    def formula_text(self, pos: int) -> str:
        return bytes(self.f_text[int(self.f_off[pos]):int(self.f_off[pos + 1])]).decode("utf-8")

    @property
    def formula_count(self) -> int:
        return len(self.f_keys)

    def formula_rows(self, state: str | None = None):  # type: ignore[no-untyped-def]
        """(sheet, cell, formula text, cached-value state, flags) for every formula cell, in sheet/row/column order;
        only cells in ``state`` when given (e.g. 'missing_cache')."""
        positions = range(len(self.f_keys))
        if state is not None:
            if state not in STATE_CODES:
                return
            positions = np.nonzero(self.f_state == STATE_CODES.index(state))[0]
        col_mask = (1 << 14) - 1
        for p in positions:
            k = int(self.f_keys[p])
            si, row, col = k >> SHEET_SHIFT, (k >> 14) & ROW_MASK, k & col_mask
            yield (self.sheets[si], addr(row, col), self.formula_text(int(p)), STATE_CODES[int(self.f_state[p])],
                   int(self.f_flags[p]))

    def _cell_node(self, si: int, row: int, col: int, depth: int) -> _Node:
        k = key(si, row, col)
        nid = f"{self.sheets[si]}!{addr(row, col)}"
        p = self._formula_pos(k)
        if p is not None:
            return _Node(nid, self.sheets[si], "formula", depth, formula=self.formula_text(p),
                         value_state=STATE_CODES[int(self.f_state[p])])
        kind = self._constant_kind(k)
        if kind is not None:
            return _Node(nid, self.sheets[si], "constant", depth, value_state=kind)
        return _Node(nid, self.sheets[si], "empty", depth, value_state="empty")

    def _range_id(self, si: int, b: tuple[int, int, int, int]) -> str:
        c1, r1, c2, r2 = b
        return f"{self.sheets[si]}!{addr(r1, c1)}:{addr(r2, c2)}"

    # ------------------------------------------------------------- primitive queries
    def precedents(self, si: int, row: int, col: int) -> list[tuple[int, tuple[int, int, int, int]]]:
        k = key(si, row, col)
        lo, hi = np.searchsorted(self.src_sorted, k, "left"), np.searchsorted(self.src_sorted, k, "right")
        idx = self.src_order[lo:hi]
        return [(int(self.r_sheet[i]), (int(self.r_c1[i]), int(self.r_r1[i]), int(self.r_c2[i]), int(self.r_r2[i])))
                for i in idx]

    def _overlap_idx(self, si: int, b: tuple[int, int, int, int]) -> np.ndarray:
        lo, hi = self.sheet_slices.get(si, (0, 0))
        c1, r1, c2, r2 = b
        m = ((self.r_c1[lo:hi] <= c2) & (self.r_c2[lo:hi] >= c1) & (self.r_r1[lo:hi] <= r2) & (self.r_r2[lo:hi] >= r1))
        return np.nonzero(m)[0] + lo

    def dependents(self, si: int, row: int, col: int) -> list[tuple[int, tuple[int, int, int, int]]]:
        """(source key, area) of every reference whose area contains the cell."""
        return [(int(self.r_src[i]), (int(self.r_c1[i]), int(self.r_r1[i]), int(self.r_c2[i]), int(self.r_r2[i])))
                for i in self._overlap_idx(si, (col, row, col, row))]

    def _key_cell(self, k: int) -> tuple[int, int, int]:
        return k >> SHEET_SHIFT, (k >> 14) & ROW_MASK, k & ((1 << 14) - 1)

    def _flags(self, k: int) -> int:
        p = self._formula_pos(k)
        return int(self.f_flags[p]) if p is not None else 0

    # ------------------------------------------------------------- public queries
    def graph(self, center: str, direction: str, depth: int, limit: int) -> XRayGraphQuery:
        target = parse_target(center, self.sheets)
        if target is None:
            raise KeyError(center)
        si, b = target
        nodes: dict[str, _Node] = {}
        edges: dict[tuple[str, str, str], None] = {}
        notes: list[str] = []
        truncated = False
        incomplete = False

        def add(n: _Node) -> bool:
            nonlocal truncated
            if n.id in nodes:
                return True
            if len(nodes) >= limit:
                truncated = True
                return False
            nodes[n.id] = n
            return True

        is_range = b[0] != b[2] or b[1] != b[3]
        if is_range:
            add(_Node(self._range_id(si, b), self.sheets[si], "range", 0, cell_count=(b[2] - b[0] + 1) * (b[3] - b[1] + 1)))
            frontier_up = self._formulas_in(si, b, limit)
            for (fs, fr, fc) in frontier_up:
                n = self._cell_node(fs, fr, fc, 1)
                if add(n):
                    edges[(self._range_id(si, b), n.id, "contains")] = None
            frontier_up = [(fs, fr, fc, 1) for fs, fr, fc in frontier_up]
            frontier_down = [("range", si, b, 0)]
        else:
            n0 = self._cell_node(si, b[1], b[0], 0)
            add(n0)
            frontier_up = [(si, b[1], b[0], 0)]
            frontier_down = [("cell", si, b, 0)]

        if direction in ("upstream", "both"):
            queue = list(frontier_up)
            while queue:
                s, r, c, d = queue.pop(0)
                if d >= depth:
                    continue
                k = key(s, r, c)
                src_id = f"{self.sheets[s]}!{addr(r, c)}"
                fl = self._flags(k)
                if fl & (FLAG_DYNAMIC | FLAG_UNRESOLVED | FLAG_PARSE_ERROR):
                    incomplete = True
                    notes.append(f"{src_id} has references that are not static areas (INDIRECT/OFFSET, names that are "
                                 "formulas, unresolved structured references or unparsable text); its upstream is "
                                 "incomplete.")
                for ts, tb in self.precedents(s, r, c):
                    if tb[0] == tb[2] and tb[1] == tb[3]:
                        n = self._cell_node(ts, tb[1], tb[0], d + 1)
                        if not add(n):
                            break
                        edges[(src_id, n.id, "reads")] = None
                        if n.kind == "formula":
                            queue.append((ts, tb[1], tb[0], d + 1))
                    else:
                        rid = self._range_id(ts, tb)
                        if not add(_Node(rid, self.sheets[ts], "range", d + 1,
                                         cell_count=(tb[2] - tb[0] + 1) * (tb[3] - tb[1] + 1))):
                            break
                        edges[(src_id, rid, "reads")] = None
                        if d + 2 <= depth:
                            for fs, fr, fc in self._formulas_in(ts, tb, max(1, limit - len(nodes))):
                                n = self._cell_node(fs, fr, fc, d + 2)
                                if not add(n):
                                    break
                                edges[(rid, n.id, "contains")] = None
                                queue.append((fs, fr, fc, d + 2))

        if direction in ("downstream", "both"):
            queue2: list[tuple[str, int, tuple[int, int, int, int], int]] = list(frontier_down)
            seen: set[str] = set()
            while queue2:
                kind, s, bb, d = queue2.pop(0)
                if d >= depth:
                    continue
                here = self._range_id(s, bb) if kind == "range" else f"{self.sheets[s]}!{addr(bb[1], bb[0])}"
                if here in seen:
                    continue
                seen.add(here)
                for i in self._overlap_idx(s, bb):
                    sk = int(self.r_src[i])
                    area = (int(self.r_c1[i]), int(self.r_r1[i]), int(self.r_c2[i]), int(self.r_r2[i]))
                    ss, sr, sc = self._key_cell(sk)
                    n = self._cell_node(ss, sr, sc, d + 1)
                    if area[0] == area[2] and area[1] == area[3]:
                        if not add(n):
                            break
                        edges[(n.id, here, "reads")] = None
                    else:
                        rid = self._range_id(s, area)
                        if rid != here:
                            if not add(_Node(rid, self.sheets[s], "range", d + 1,
                                             cell_count=(area[2] - area[0] + 1) * (area[3] - area[1] + 1))):
                                break
                            edges[(rid, here, "contains")] = None
                        if not add(n):
                            break
                        edges[(n.id, rid, "reads")] = None
                    queue2.append(("cell", ss, (sc, sr, sc, sr), d + 1))
            if self._any_dynamic():
                incomplete = True
                notes.append("The workbook has formulas with dynamic references (INDIRECT/OFFSET) or names that are not "
                             "static ranges; cells they read at run time are not known, so dependents may be missing.")
        if truncated:
            notes.append(f"Only the first {limit} nodes are shown; narrow the search or lower the depth.")
        out_nodes = [XRayGraphNode(id=n.id, sheet=n.sheet, kind=n.kind, formula=n.formula,  # type: ignore[arg-type]
                                   value_state=n.value_state, cell_count=n.cell_count, depth=n.depth)
                     for n in nodes.values()]
        out_edges = [XRayGraphEdge(source=a, target=t, kind=k) for (a, t, k) in edges  # type: ignore[arg-type]
                     if a in nodes and t in nodes]
        return XRayGraphQuery(center=out_nodes[0].id if out_nodes else center, direction=direction,  # type: ignore[arg-type]
                              depth=depth, nodes=out_nodes, edges=out_edges, truncated=truncated, limit=limit,
                              complete=not incomplete and not truncated, notes=list(dict.fromkeys(notes)))

    def _any_dynamic(self) -> bool:
        return bool(np.any(self.f_flags & (FLAG_DYNAMIC | FLAG_UNRESOLVED)))

    def _formulas_in(self, si: int, b: tuple[int, int, int, int], limit: int) -> list[tuple[int, int, int]]:
        c1, r1, c2, r2 = b
        lo, hi = np.searchsorted(self.f_keys, key(si, r1, 0)), np.searchsorted(self.f_keys, key(si, r2, MAX_COL + 1))
        ks = self.f_keys[lo:hi]
        cols = ks & ((1 << 14) - 1)
        sel = ks[(cols >= c1) & (cols <= c2)][:limit]
        return [self._key_cell(int(k)) for k in sel]

    def range_detail(self, ref: str, offset: int, limit: int, analysis_ranges: dict[str, dict]) -> XRayRangeDetail:
        target = parse_target(ref, self.sheets)
        if target is None:
            raise KeyError(ref)
        si, b = target
        c1, r1, c2, r2 = b
        size = (c2 - c1 + 1) * (r2 - r1 + 1)
        lo, hi = np.searchsorted(self.f_keys, key(si, r1, 0)), np.searchsorted(self.f_keys, key(si, r2, MAX_COL + 1))
        fk = self.f_keys[lo:hi]
        fsel = fk[((fk & 16383) >= c1) & ((fk & 16383) <= c2)]
        clo, chi = np.searchsorted(self.c_keys, key(si, r1, 0)), np.searchsorted(self.c_keys, key(si, r2, MAX_COL + 1))
        ck = self.c_keys[clo:chi]
        csel = ck[((ck & 16383) >= c1) & ((ck & 16383) <= c2)]
        members_all = np.concatenate([fsel, csel])
        page = members_all[offset:offset + limit]
        members = []
        for k in page:
            s, r, c = self._key_cell(int(k))
            n = self._cell_node(s, r, c, 1)
            members.append(XRayGraphNode(id=n.id, sheet=n.sheet, kind=n.kind, formula=n.formula,  # type: ignore[arg-type]
                                         value_state=n.value_state, depth=1))
        ov = self._overlap_idx(si, b)
        exact = [int(self.r_src[i]) for i in ov if (int(self.r_c1[i]), int(self.r_r1[i]), int(self.r_c2[i]),
                                                     int(self.r_r2[i])) == b]
        exact_ids = []
        for k in sorted(set(exact))[offset:offset + limit]:
            s, r, c = self._key_cell(k)
            exact_ids.append(f"{self.sheets[s]}!{addr(r, c)}")
        rid = self._range_id(si, b)
        info = analysis_ranges.get(rid)
        notes = ["Empty cells are counted but not listed: an empty cell is empty, never 0."]
        if self._any_dynamic():
            notes.append("Dynamic references (INDIRECT/OFFSET) or names that are not static ranges exist in the "
                         "workbook; references they create at run time are not counted here.")
        return XRayRangeDetail(
            range=rid, sheet=self.sheets[si], cell_count=size, formula_cells=int(len(fsel)),
            constant_cells=int(len(csel)), empty_cells=size - int(len(fsel)) - int(len(csel)), members=members,
            members_offset=offset, members_total=int(len(members_all)), referenced_exactly_by=exact_ids,
            referenced_exactly_total=len(set(exact)), overlapping_references=int(len(ov)),
            expanded_in_analysis=info is None,
            reason=(info or {}).get("reason"), notes=notes)

    def search(self, q: str, limit: int) -> list[XRayNodeHit]:
        q = q.strip()
        hits: list[XRayNodeHit] = []
        if not q:
            return hits
        if "!" in q:
            t = parse_target(q, self.sheets)
            if t is not None:
                si, b = t
                if b[0] == b[2] and b[1] == b[3]:
                    n = self._cell_node(si, b[1], b[0], 0)
                    kind = "formula" if n.kind == "formula" else "constant"
                    hits.append(XRayNodeHit(id=n.id, kind=kind, sheet=n.sheet))  # type: ignore[arg-type]
                else:
                    hits.append(XRayNodeHit(id=self._range_id(si, b), kind="range", sheet=self.sheets[si]))
            return hits
        m = _ADDR_RE.match(q)
        if m:
            for si, s in enumerate(self.sheets):
                t = parse_target(f"{s}!{q}", self.sheets)
                if t is None:
                    continue
                _si, b = t
                if b[0] == b[2] and b[1] == b[3]:
                    k = key(si, b[1], b[0])
                    if self._formula_pos(k) is not None or self._constant_kind(k) is not None:
                        hits.append(XRayNodeHit(id=f"{s}!{addr(b[1], b[0])}",
                                                kind="formula" if self._formula_pos(k) is not None else "constant",
                                                sheet=s))
                else:
                    hits.append(XRayNodeHit(id=self._range_id(si, b), kind="range", sheet=s))
                if len(hits) >= limit:
                    break
            return hits
        ql = q.lower()
        for s in self.sheets:
            if ql in s.lower():
                hits.append(XRayNodeHit(id=s, kind="sheet", sheet=s))
                if len(hits) >= limit:
                    break
        return hits
