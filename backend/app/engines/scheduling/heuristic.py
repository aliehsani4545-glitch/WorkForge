"""Deterministic construction + local-search improvement for large rosters.

Why this exists (measured, see docs/SCHEDULING_BENCHMARKS.md): for 60+ employees
over 8+ weeks, single-worker CP-SAT finds no schedule within practical time
limits, and CP-SAT's portfolio either finds an unbalanced schedule or does not
improve on a good starting schedule. This module builds a schedule directly:

1. **Construction**: day by day, cells with the fewest spare candidates first,
   each slot goes to the eligible employee who is furthest below their share
   (load, weekend and tag counts). Every hard rule is respected while building;
   a slot that cannot be filled is left empty and reported by the validator.
2. **Improvement**: simulated annealing over two moves that never change cell
   counts: *transfer* (a shift moves from one employee to another who is off
   that day) and *swap* (two employees working different shifts on the same day
   exchange them). Each move is checked against every hard rule before it is
   evaluated, so the schedule is valid at every step if it was valid at the start.

The objective is the same soft objective the CP-SAT model minimises (see
:func:`objective_value`), in the same units. Randomness comes only from
``random.Random(seed)`` and the number of iterations is fixed by the problem
size and the time budget's *iteration* allowance, so the result is reproducible.
A wall-clock guard stops early on very slow machines; that is reported.
"""

from __future__ import annotations

import math
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from app.engines.scheduling.index import LOAD_SCALE, ProblemIndex
from app.engines.scheduling.metrics import history, tag_shares

# One penalty unit = one weighted hour of load deviation = one shift of count imbalance (at weight 1).
UNIT = LOAD_SCALE

StopCheck = Callable[[], bool]


@dataclass
class Targets:
    """Fixed targets: the *required* workload (minimum staffing) plus counted history, shared by
    capacity; tag counts shared among qualified staff only. Shared with the CP-SAT objective."""
    load: list[int]                      # tenths of a weighted hour, incl. history
    history: list[int]
    weekend: list[int]                   # tenths of a shift
    tags: dict[str, tuple[set[int], list[int]]]  # tag -> (shift positions, target tenths of a shift)
    has_load_target: list[bool]
    has_weekend_target: list[bool]


def fixed_targets(idx: ProblemIndex) -> Targets:
    pol = idx.problem.fairness
    hist = [round(h * LOAD_SCALE) for h in history(idx)]
    req_load = req_weekend = 0
    req_tag: dict[str, int] = {}
    for (d, s), cell in idx.cells.items():
        req_load += cell.required * idx.load_units[s]
        req_weekend += cell.required * int(idx.weekend[d])
        for t in idx.shifts[s].tags:
            req_tag[t] = req_tag.get(t, 0) + cell.required
    total = req_load + sum(hist)
    share = idx.capacity_share
    tags: dict[str, tuple[set[int], list[int]]] = {}
    for tag, w in sorted(pol.tag_balance.items()):
        tagged = {s for s, sh in enumerate(idx.shifts) if tag in sh.tags}
        if w and tagged:
            tags[tag] = (tagged, [round(req_tag.get(tag, 0) * sh * UNIT) for sh in tag_shares(idx, tag)])
    return Targets(load=[round(total * sh) for sh in share], history=hist,
                   weekend=[round(req_weekend * sh * UNIT) for sh in share], tags=tags,
                   has_load_target=[sh > 0 for sh in share], has_weekend_target=[sh > 0 for sh in share])


@dataclass
class _State:
    idx: ProblemIndex
    tg: Targets
    grid: list[list[int | None]]         # [e][d] -> shift position or None
    load: list[int] = field(default_factory=list)
    count: list[int] = field(default_factory=list)
    weekend: list[int] = field(default_factory=list)
    tagc: dict[str, list[int]] = field(default_factory=dict)
    avoid: list[set[int]] = field(default_factory=list)
    baseline: set[tuple[int, int, int]] = field(default_factory=set)
    locked: set[tuple[int, int]] = field(default_factory=set)


def _new_state(idx: ProblemIndex, tg: Targets) -> _State:
    n_e = len(idx.employees)
    st = _State(idx=idx, tg=tg, grid=[[None] * idx.days for _ in range(n_e)])
    st.load = list(tg.history)
    st.count = [0] * n_e
    st.weekend = [0] * n_e
    st.tagc = {t: [0] * n_e for t in tg.tags}
    st.avoid = [{idx.shift_pos[s] for s in emp.avoid_shift_ids} for emp in idx.employees]
    if idx.problem.baseline:
        st.baseline = {(idx.emp_pos[b.employee_id], b.day, idx.shift_pos[b.shift_id]) for b in idx.problem.baseline}
    st.locked = {(idx.emp_pos[lk.employee_id], lk.day) for lk in idx.problem.locks}
    return st


def _set(st: _State, e: int, d: int, s: int | None) -> None:
    idx = st.idx
    old = st.grid[e][d]
    if old is not None:
        st.load[e] -= idx.load_units[old]
        st.count[e] -= 1
        st.weekend[e] -= int(idx.weekend[d])
        for t, (tagged, _) in st.tg.tags.items():
            if old in tagged:
                st.tagc[t][e] -= 1
    st.grid[e][d] = s
    if s is not None:
        st.load[e] += idx.load_units[s]
        st.count[e] += 1
        st.weekend[e] += int(idx.weekend[d])
        for t, (tagged, _) in st.tg.tags.items():
            if s in tagged:
                st.tagc[t][e] += 1


def _employee_cost(st: _State, e: int, load: int, weekend: int, tagc: dict[str, int], extra: int) -> int:
    """Soft cost of one employee, excluding the worst-deviation term. ``extra`` = preference and
    stability penalties already in penalty units."""
    pol = st.idx.problem.fairness
    tg = st.tg
    c = extra
    if pol.load_balance and tg.has_load_target[e]:
        c += pol.load_balance * abs(load - tg.load[e])
    if pol.weekend_balance and tg.has_weekend_target[e]:
        c += pol.weekend_balance * abs(weekend * UNIT - tg.weekend[e])
    for t, (_tagged, targets) in tg.tags.items():
        if targets[e] > 0:
            c += pol.tag_balance[t] * abs(tagc[t] * UNIT - targets[e])
    return c


def _soft_extra(st: _State, e: int) -> int:
    pol = st.idx.problem.fairness
    c = 0
    if pol.preferences and st.avoid[e]:
        c += pol.preferences * UNIT * sum(1 for s in st.grid[e] if s is not None and s in st.avoid[e])
    if pol.stability and st.baseline:
        c += pol.stability * UNIT * sum(1 for (be, d, s) in st.baseline if be == e and st.grid[e][d] != s)
    return c


def objective_value(idx: ProblemIndex, grid: list[list[int | None]], tg: Targets | None = None) -> int:
    """The soft objective of a complete schedule, in the CP-SAT model's units."""
    tg = tg or fixed_targets(idx)
    st = _new_state(idx, tg)
    for e, row in enumerate(grid):
        for d, s in enumerate(row):
            if s is not None:
                _set(st, e, d, s)
    return _total(st)


def _total(st: _State) -> int:
    idx, pol, tg = st.idx, st.idx.problem.fairness, st.tg
    n_e = len(idx.employees)
    total = sum(_employee_cost(st, e, st.load[e], st.weekend[e], {t: st.tagc[t][e] for t in tg.tags},
                               _soft_extra(st, e)) for e in range(n_e))
    if pol.max_deviation:
        devs = [abs(st.load[e] - tg.load[e]) for e in range(n_e) if tg.has_load_target[e]]
        if devs:
            total += pol.max_deviation * len(devs) * max(devs)
    if pol.overstaffing:
        counts: dict[tuple[int, int], int] = {}
        for e in range(n_e):
            for d, s in enumerate(st.grid[e]):
                if s is not None:
                    counts[(d, s)] = counts.get((d, s), 0) + 1
        for key, cell in idx.cells.items():
            total += pol.overstaffing * UNIT * max(0, counts.get(key, 0) - cell.required)
    return total


# ----------------------------------------------------------------------------- hard-rule checks
def _can_hold(st: _State, e: int, d: int, s: int | None) -> bool:
    """Would employee ``e`` holding shift ``s`` (None = off) on day ``d`` keep every per-employee
    hard rule, given the rest of their row? Cell counts are handled by the caller."""
    idx = st.idx
    if (e, d) in st.locked:
        return st.grid[e][d] == s
    row = st.grid[e]
    old = row[d]
    if s is not None:
        if not idx.eligible[(e, d, s)]:
            return False
        if d > 0 and row[d - 1] is not None and (row[d - 1], s) in idx.rest_conflicts:
            return False
        if d + 1 < idx.days and row[d + 1] is not None and (s, row[d + 1]) in idx.rest_conflicts:
            return False
        if old is None:
            k = idx.max_consecutive(e)
            left = 0
            i = d - 1
            while i >= 0 and row[i] is not None and left <= k:
                left += 1
                i -= 1
            right = 0
            i = d + 1
            while i < idx.days and row[i] is not None and right <= k:
                right += 1
                i += 1
            if left + 1 + right > k:
                return False
            mx = idx.employees[e].max_shifts
            if mx is not None and st.count[e] + 1 > mx:
                return False
    elif old is not None:
        mn = idx.employees[e].min_shifts
        if mn is not None and st.count[e] - 1 < mn:
            return False
    return True


# ----------------------------------------------------------------------------- construction
def construct(idx: ProblemIndex, tg: Targets | None = None) -> list[list[int | None]]:
    tg = tg or fixed_targets(idx)
    st = _new_state(idx, tg)
    n_e, n_s = len(idx.employees), len(idx.shifts)
    for lk in idx.problem.locks:
        if lk.shift_id is not None:
            e = idx.emp_pos[lk.employee_id]
            s = idx.shift_pos[lk.shift_id]
            if idx.eligible[(e, lk.day, s)]:
                _set(st, e, lk.day, s)
    for d in range(idx.days):
        cells = []
        for s in range(n_s):
            cell = idx.cells.get((d, s))
            if cell is None:
                continue
            have = sum(1 for e in range(n_e) if st.grid[e][d] == s)
            need = cell.required - have
            if need > 0:
                spare = sum(1 for e in range(n_e) if idx.eligible[(e, d, s)]) - cell.required
                cells.append((spare, s, need))
        cells.sort()
        for _spare, s, need in cells:
            cand = []
            for e in range(n_e):
                if st.grid[e][d] is not None or (e, d) in st.locked or not _can_hold(st, e, d, s):
                    continue
                score = (st.load[e] + idx.load_units[s]) / max(tg.load[e], 1)
                if idx.weekend[d]:
                    score += 0.5 * (st.weekend[e] + 1) * UNIT / max(tg.weekend[e], 1)
                for t, (tagged, targets) in tg.tags.items():
                    if s in tagged:
                        score += (st.tagc[t][e] + 1) * UNIT / max(targets[e], 1)
                if s in st.avoid[e]:
                    score += 1.0
                cand.append((score, e))
            cand.sort()
            for _score, e in cand[:need]:
                _set(st, e, d, s)
    return st.grid




# ----------------------------------------------------------------------------- improvement
MAX_BLOCK = 7  # longest block of consecutive days exchanged between two employees


@dataclass
class ImproveStats:
    iterations: int
    accepted: int
    initial_objective: int
    final_objective: int
    stopped_by_time: bool
    stopped_by_user: bool


def _row_ok(st: _State, e: int, lo: int, hi: int) -> bool:
    """Per-employee hard rules for row ``e`` after a change confined to days ``lo..hi``."""
    idx = st.idx
    row = st.grid[e]
    for d in range(lo, hi + 1):
        s = row[d]
        if s is not None and not idx.eligible[(e, d, s)]:
            return False
    if idx.rest_conflicts:
        for d in range(max(0, lo - 1), min(idx.days - 1, hi + 1)):
            a, b = row[d], row[d + 1]
            if a is not None and b is not None and (a, b) in idx.rest_conflicts:
                return False
    k = idx.max_consecutive(e)
    run = 0
    for d in range(max(0, lo - k), min(idx.days, hi + k + 1)):
        run = run + 1 if row[d] is not None else 0
        if run > k:
            return False
    emp = idx.employees[e]
    if emp.max_shifts is not None and st.count[e] > emp.max_shifts:
        return False
    return not (emp.min_shifts is not None and st.count[e] < emp.min_shifts)


def improve(idx: ProblemIndex, grid: list[list[int | None]], *, seed: int = 0, iterations: int | None = None,
            time_limit: float = 30.0, should_stop: StopCheck | None = None, tg: Targets | None = None,
            temperature: float | None = None) -> tuple[list[list[int | None]], ImproveStats]:
    """Simulated annealing over block exchanges: employees ``e1`` and ``e2`` swap their assignments on
    ``L`` consecutive days (``L = 1`` is a single-day transfer or swap). Cell counts never change, so
    coverage holds; every per-employee rule is re-checked before a move is scored. Returns the best
    schedule seen."""
    tg = tg or fixed_targets(idx)
    pol = idx.problem.fairness
    st = _new_state(idx, tg)
    for e, row in enumerate(grid):
        for d, s in enumerate(row):
            if s is not None:
                _set(st, e, d, s)
    n_e, days = len(idx.employees), idx.days
    if iterations is None:
        iterations = 400 * n_e * max(1, days // 7)
    rng = random.Random(seed)
    soft_rows = bool(pol.preferences and any(st.avoid)) or bool(pol.stability and st.baseline)
    extra = [_soft_extra(st, e) for e in range(n_e)]

    def emp_cost(e: int, x: int) -> int:
        return _employee_cost(st, e, st.load[e], st.weekend[e], {t: st.tagc[t][e] for t in tg.tags}, x)

    cost = [emp_cost(e, extra[e]) for e in range(n_e)]
    devs = [abs(st.load[e] - tg.load[e]) if tg.has_load_target[e] else 0 for e in range(n_e)]
    max_w = pol.max_deviation * sum(tg.has_load_target)

    def top3() -> list[tuple[int, int]]:
        return sorted(((devs[e], e) for e in range(n_e)), reverse=True)[:3]

    top = top3()
    current = sum(cost) + (max_w * top[0][0] if max_w and top else 0)
    initial = best = current
    best_grid = [row[:] for row in st.grid]
    # Typical size of a small move: a tenth of a weighted hour at the smallest active weight.
    weights = [w for w in (pol.load_balance, pol.weekend_balance, *pol.tag_balance.values()) if w]
    temp0 = temperature if temperature is not None else float(UNIT * min(weights, default=1))

    t0 = time.monotonic()
    accepted = 0
    stopped_by_time = stopped_by_user = False
    it = 0
    for it in range(iterations):
        if it % 2048 == 0:
            if should_stop is not None and should_stop():
                stopped_by_user = True
                break
            if time.monotonic() - t0 > time_limit:
                stopped_by_time = True
                break
        temp = temp0 * (1 - it / iterations) + 1e-9
        if max_w and rng.random() < 0.25:
            e1 = top[rng.randrange(len(top))][1]
        else:
            e1 = rng.randrange(n_e)
        e2 = rng.randrange(n_e - 1)
        if e2 >= e1:
            e2 += 1
        length = 1 if rng.random() < 0.5 else rng.randint(2, MAX_BLOCK)
        lo = rng.randrange(days)
        hi = min(days - 1, lo + length - 1)
        r1, r2 = st.grid[e1], st.grid[e2]
        if r1[lo:hi + 1] == r2[lo:hi + 1]:
            continue
        if any((e1, d) in st.locked or (e2, d) in st.locked for d in range(lo, hi + 1)):
            continue
        old1, old2 = r1[lo:hi + 1], r2[lo:hi + 1]
        for i, d in enumerate(range(lo, hi + 1)):
            if old1[i] != old2[i]:
                _set(st, e1, d, old2[i])
                _set(st, e2, d, old1[i])
        if not (_row_ok(st, e1, lo, hi) and _row_ok(st, e2, lo, hi)):
            for i, d in enumerate(range(lo, hi + 1)):
                if old1[i] != old2[i]:
                    _set(st, e1, d, old1[i])
                    _set(st, e2, d, old2[i])
            continue
        x1, x2 = (_soft_extra(st, e1), _soft_extra(st, e2)) if soft_rows else (extra[e1], extra[e2])
        c1, c2 = emp_cost(e1, x1), emp_cost(e2, x2)
        n1 = abs(st.load[e1] - tg.load[e1]) if tg.has_load_target[e1] else 0
        n2 = abs(st.load[e2] - tg.load[e2]) if tg.has_load_target[e2] else 0
        # top holds the three largest deviations, so at least one entry is neither e1 nor e2.
        new_max = max(n1, n2, next((v for v, e in top if e not in (e1, e2)), 0))
        old_max = top[0][0] if top else 0
        delta = (c1 + c2 - cost[e1] - cost[e2]) + (max_w * (new_max - old_max) if max_w else 0)
        if delta <= 0 or rng.random() < math.exp(-delta / temp):
            cost[e1], cost[e2] = c1, c2
            extra[e1], extra[e2] = x1, x2
            devs[e1], devs[e2] = n1, n2
            current += delta
            accepted += 1
            top = top3()
            if current < best:
                best = current
                best_grid = [row[:] for row in st.grid]
        else:
            for i, d in enumerate(range(lo, hi + 1)):
                if old1[i] != old2[i]:
                    _set(st, e1, d, old1[i])
                    _set(st, e2, d, old2[i])
    return best_grid, ImproveStats(iterations=it + 1, accepted=accepted, initial_objective=initial,
                                   final_objective=best, stopped_by_time=stopped_by_time,
                                   stopped_by_user=stopped_by_user)
