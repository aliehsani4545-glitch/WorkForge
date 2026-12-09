"""Technical architecture of a workbook: sheet roles, flow layers and bottlenecks (Workbook X-Ray).

Roles describe *technical dependency structure only*, derived from reference counts and formula/constant shares.
They do not say what a sheet means for the business, and no business rule is inferred from them. Visibility is not a
role: a hidden or very hidden sheet that other sheets read gets ``hidden_support=True`` next to its role.

Signals per sheet: F formula cells, C constant cells, constant share c = C / (F + C), P sheets it reads, D sheets
that read it, betweenness b in the sheet graph (max_b = the workbook's highest).

Role rules (first match wins; thresholds are the module constants):

* P = 0 and D = 0 -> ``isolated`` (high: a structural fact), or ``documentation`` / ``log_history`` when the name says
  so (at most medium, because only the name supports it).
* D = 0 (an end point that reads other sheets):
  - c < 0.5 -> ``output`` (high when F >= 10 and c < 0.3, else medium);
  - otherwise -> ``log_history``: recorded values that no formula reads (low; alternatives: an output written by
    macros, or an input read only by macros).
* c >= 0.8 (constant-heavy) and D >= 1:
  - C <= 2,000 and D >= 3 -> ``configuration`` (high when D >= 5 and P <= 1, else medium): a small block of values
    many sheets read;
  - otherwise -> ``input`` (high when P = 0 and c >= 0.9, else medium).
* P = 0 and D >= 1 -> ``input`` (medium).
* F > 0, P >= 1, D >= 1 and a hub (b >= 0.5 * max_b > 0, or P >= 3 and D >= 2) -> ``central_calculation`` (high
  when both hold, else medium).
* otherwise -> ``intermediate_calculation`` (medium; low with fewer than 10 formula cells).

Name hints (keywords in the sheet name, Swedish and English) adjust confidence by one step: up when they agree with
the structural role, down when they suggest another role (which is then listed as an alternative). Generic words
("data", "raw") only confirm and never lower. A name never gives a role high confidence on its own. In a workbook
with VBA macros, a constant-heavy input also lists "values written by macros" as an alternative. When the workbook contains VBA macros, sheets that no formula reads say that
macros may read or write them, which static analysis cannot see.

Bottlenecks: articulation points of the (undirected) sheet graph, the sheets with the highest betweenness, the
cells with the most direct dependents and the ranges read by the most formulas. A bottleneck is a place where many
dependencies meet; it is not a claim that anything there is wrong.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

import networkx as nx

from app.models.xray import Bottleneck, SheetArchitecture, SheetEdge, SheetSummary, WorkbookArchitecture

DISCLAIMER = ("Roles and bottlenecks describe technical dependency structure (who reads whom, how many formulas and "
              "constants). They do not describe business meaning, and no business rule is inferred from reference "
              "counts. Each role has a confidence and the evidence it rests on; treat a role as a structural hint to "
              "check, not as a fact about what the sheet is for. Hidden-sheet and dynamic references follow the same "
              "static rules as the rest of X-Ray.")
METHOD = ("Signals: formula cells F, constant cells C, constant share c = C/(F+C), sheets read P, sheets reading it D, "
          "betweenness b. Rules, first match: P=0 and D=0 -> isolated; D=0 -> output if c < 0.5, else log/history; "
          "c >= 0.8 and D >= 1 -> configuration if C <= 2,000 and D >= 3, else input; P=0 -> input; a hub "
          "(b >= half the highest, or P >= 3 and D >= 2) -> central calculation; else intermediate calculation. "
          "Confidence: high / medium / low from how clearly the thresholds are met. Sheet-name keywords move "
          "confidence one step (up if they agree, down if they disagree; generic words such as 'data' only confirm) "
          "and never decide a role alone. In a workbook with VBA macros, sheets no formula reads, and constant-heavy "
          "inputs, may be written or read by macros, which static analysis cannot see. Visibility "
          "is shown separately (hidden support = hidden and read by other sheets).")
TOP_N = 15
CONSTANT_HEAVY = 0.8
CONFIG_MAX_CONSTANTS = 2_000
CONFIG_MIN_READERS = 3
LEVELS = ("low", "medium", "high")
ROLE_LABEL = {"input": "input", "configuration": "configuration", "central_calculation": "central calculation",
              "intermediate_calculation": "intermediate calculation", "output": "output",
              "log_history": "log / history", "documentation": "documentation", "isolated": "isolated"}
# role suggested by a sheet name: case-insensitive patterns. Swedish compounds match anywhere in the name
# ("Körlogg"); short English words must stand alone ("Log", not "Catalog"). Generic words such as "help" are left
# out on purpose: a "Helper" or "Hjälpblad" sheet usually holds support calculations, not documentation.
NAME_HINTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("documentation", re.compile(r"readme|read me|läs ?mig|las ?mig|instruktion|instruction|\babout\b", re.I)),
    ("log_history", re.compile(r"logg|\blogs?\b|histor|audit|journal|register|registrering|changelog|ändringar",
                               re.I)),
    ("configuration", re.compile(r"inställning|installning|setting|config|konfig|parameter|\boptions?\b|\bsetup\b",
                                 re.I)),
    ("output", re.compile(r"rapport|report|dashboard|översikt|oversikt|overview|summary|sammanfattning|resultat|"
                          r"\bresults?\b|\boutput\b|utdata", re.I)),
    ("input", re.compile(r"indata|\binput\b|\bimport\b|rådata", re.I)),
)
# generic words: they may confirm a role (raise confidence) but never lower it, as many calculation sheets
# are called "... data"
WEAK_HINTS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("input", re.compile(r"\bdata\b|\braw\b", re.I)),
)
# roles a name hint may confirm (a 'data' name fits an input; a 'report' name fits an output, ...)
COMPATIBLE = {"input": {"input"}, "configuration": {"configuration", "input"}, "output": {"output"},
              "log_history": {"log_history"}, "documentation": {"documentation"}}


def name_hint(name: str) -> str | None:
    return name_hint_strength(name)[0]


def name_hint_strength(name: str) -> tuple[str | None, bool]:
    """(role the name suggests, strong?) - a weak hint only ever confirms."""
    for role, pattern in NAME_HINTS:
        if pattern.search(name):
            return role, True
    for role, pattern in WEAK_HINTS:
        if pattern.search(name):
            return role, False
    return None, False


def _step(level: str, delta: int) -> str:
    return LEVELS[max(0, min(len(LEVELS) - 1, LEVELS.index(level) + delta))]


def classify_sheet(s: SheetSummary, precedents: list[str], dependents: list[str], b: float, max_b: float,
                   has_macros: bool) -> tuple[str, str, list[str], list[str], str | None]:
    """(role, confidence, alternatives, evidence lines, name hint) for one sheet (rules in the module docstring)."""
    f, c = s.formula_count, s.constant_cell_count
    p, d = len(precedents), len(dependents)
    share = c / (f + c) if f + c else 0.0
    hint, strong = name_hint_strength(s.name)
    ev = [f"{f} formula cells, {c} constant cells (constant share {share:.0%})",
          f"reads {p} sheet(s), read by {d} sheet(s)",
          f"betweenness {b:.3f} (highest in workbook {max_b:.3f})"]
    alternatives: list[str] = []
    by_name = False      # the role rests on the name only: confidence is capped at medium
    if p == 0 and d == 0:
        if strong and hint in ("documentation", "log_history"):
            plain = (hint == "documentation" and f == 0) or share >= CONSTANT_HEAVY   # values only, as the name says
            role, conf, by_name = hint, "medium" if plain else "low", True
            ev.append(f"no references to or from other sheets; the name suggests {ROLE_LABEL[hint]}")
        else:
            role, conf = "isolated", "high"
            ev.append("no references to or from other sheets")
    elif d == 0:
        if share < 0.5:
            role, conf = "output", "high" if f >= 10 and share < 0.3 else "medium"
            ev.append("reads other sheets and no sheet reads it: an end point of the flow, mostly formulas")
        else:
            role, conf = "log_history", "low"
            alternatives = ["output written by macros", "input read only by macros"]
            ev.append("reads other sheets, no formula reads it and it holds mostly constants: recorded values, as in "
                      "a log, a history or a register")
    elif share >= CONSTANT_HEAVY:
        if c <= CONFIG_MAX_CONSTANTS and d >= CONFIG_MIN_READERS:
            # a settings block that itself reads several sheets is less clearly configuration: at most medium
            role, conf = "configuration", "high" if d >= 5 and p <= 1 else "medium"
            alternatives = ["input"]
            ev.append(f"a small block of mostly constants ({c} cells) that {d} sheets read: settings or parameters")
        else:
            role = "input"
            conf = "high" if p == 0 and share >= 0.9 else "medium"
            ev.append("mostly constants that other sheets read: data entered or imported"
                      + ("" if p == 0 else f"; it also reads {p} sheet(s), e.g. for lookups"))
            if has_macros:
                alternatives = ["values written by macros"]
    elif p == 0:
        role, conf = "input", "medium"
        ev.append("reads no other sheet and other sheets read it: a source of the flow")
    else:
        hub_b = max_b > 0 and b >= 0.5 * max_b
        hub_n = p >= 3 and d >= 2
        if f > 0 and (hub_b or hub_n):
            role, conf = "central_calculation", "high" if hub_b and hub_n else "medium"
            ev.append("a hub of the flow: " + " and ".join(
                t for t, ok in (("high betweenness", hub_b), ("many sheets in and out", hub_n)) if ok))
        else:
            role, conf = "intermediate_calculation", "medium" if f >= 10 else "low"
            ev.append("computes values that other sheets read" if f else
                      "is read by other sheets and reads other sheets")
    if hint is not None and not by_name:
        if hint in COMPATIBLE.get(role, set()) or hint == role:
            conf = _step(conf, 1)      # low -> medium, medium -> high: high always needs structural support too
            ev.append(f"the sheet name suggests {ROLE_LABEL[hint]}, which agrees (confidence raised one step)")
        elif not strong:
            ev.append(f"the sheet name loosely suggests {ROLE_LABEL[hint]} (a generic word; confidence unchanged)")
        else:
            conf = _step(conf, -1)
            alternatives = [ROLE_LABEL[hint]] + [a for a in alternatives if a != ROLE_LABEL[hint]]
            ev.append(f"the sheet name suggests {ROLE_LABEL[hint]}, which the structure does not show (confidence "
                      "lowered one step)")
    if by_name and conf == "high":
        conf = "medium"
    if has_macros and d == 0:
        ev.append("the workbook contains VBA macros: macros can read or write this sheet without any formula "
                  "reference, which static analysis does not see")
    return role, conf, alternatives, ev, hint


def build_architecture(sheets: list[SheetSummary], edges: list[SheetEdge], g: nx.DiGraph,
                       range_refs: dict[str, int], has_macros: bool = False) -> WorkbookArchitecture:
    names = [s.name for s in sheets]
    sg = nx.DiGraph()
    sg.add_nodes_from(names)
    weights: Counter[tuple[str, str]] = Counter()
    for e in edges:
        if e.external or e.source_sheet == e.target_sheet:
            continue
        # value flow: precedent (target_sheet) -> dependent (source_sheet)
        sg.add_edge(e.target_sheet, e.source_sheet)
        weights[(e.target_sheet, e.source_sheet)] += e.reference_count
    between = nx.betweenness_centrality(sg) if sg.number_of_edges() else {n: 0.0 for n in names}
    articulation = set(nx.articulation_points(sg.to_undirected())) if sg.number_of_edges() else set()
    max_b = max(between.values(), default=0.0)

    # layers on the condensation (cycles collapse into one layer node)
    cond = nx.condensation(sg)
    layer_of: dict[str, int] = {}
    for comp in nx.topological_sort(cond):
        preds = list(cond.predecessors(comp))
        lvl = 0 if not preds else 1 + max(cond.nodes[p]["layer"] for p in preds)
        cond.nodes[comp]["layer"] = lvl
        for n in cond.nodes[comp]["members"]:
            layer_of[n] = lvl
    sheet_cycles = sorted(sorted(cond.nodes[c]["members"]) for c in cond.nodes if len(cond.nodes[c]["members"]) > 1)

    out: list[SheetArchitecture] = []
    for s in sheets:
        precedents = sorted(sg.predecessors(s.name))
        dependents = sorted(sg.successors(s.name))
        b = round(float(between.get(s.name, 0.0)), 6)
        role, conf, alternatives, ev, hint = classify_sheet(s, precedents, dependents, b, max_b, has_macros)
        hidden_support = s.state != "visible" and bool(dependents)
        if hidden_support:
            ev.append(f"hidden support: the sheet is {s.state} and {len(dependents)} sheet(s) read it")
        if s.name in articulation:
            ev.append("articulation point: removing it would split the sheet graph")
        out.append(SheetArchitecture(name=s.name, state=s.state, role=role, confidence=conf,  # type: ignore[arg-type]
                                     hidden_support=hidden_support, name_hint=hint, alternatives=alternatives,
                                     evidence=ev, layer=layer_of.get(s.name, 0), formula_count=s.formula_count,
                                     constant_count=s.constant_cell_count, precedent_sheets=precedents,
                                     dependent_sheets=dependents, betweenness=b,
                                     articulation_point=s.name in articulation))

    bottlenecks: list[Bottleneck] = []
    for n in sorted(articulation):
        bottlenecks.append(Bottleneck(kind="sheet", ref=n, metric="articulation_point", value=1.0,
                                      explanation="All dependency paths between some sheets pass through this sheet."))
    for n, b in sorted(between.items(), key=lambda kv: (-kv[1], kv[0]))[:5]:
        if b > 0:
            bottlenecks.append(Bottleneck(kind="sheet", ref=n, metric="betweenness", value=round(float(b), 6),
                                          explanation="Share of shortest sheet-to-sheet dependency paths through "
                                                      "this sheet."))
    fan_in: list[tuple[int, str]] = []
    for node in g.nodes:
        if ":" in node or node.startswith("["):
            continue
        d = g.in_degree(node)
        if d >= 2:
            fan_in.append((d, node))
    for d, node in sorted(fan_in, key=lambda t: (-t[0], t[1]))[:TOP_N]:
        bottlenecks.append(Bottleneck(kind="cell", ref=node, metric="direct_dependents", value=float(d),
                                      explanation=f"{d} formulas or ranges read this cell directly; a change here "
                                                  "reaches all of them."))
    for rng, cnt in sorted(range_refs.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_N]:
        if cnt >= 2:
            bottlenecks.append(Bottleneck(kind="range", ref=rng, metric="referencing_formulas", value=float(cnt),
                                          explanation=f"{cnt} formula cells read exactly this range."))
    layers: dict[int, list[str]] = defaultdict(list)
    for s in out:
        layers[s.layer].append(s.name)
    return WorkbookArchitecture(sheets=out, bottlenecks=bottlenecks,
                                layers=[sorted(layers[k]) for k in sorted(layers)], sheet_cycles=sheet_cycles,
                                disclaimer=DISCLAIMER, method=METHOD)
