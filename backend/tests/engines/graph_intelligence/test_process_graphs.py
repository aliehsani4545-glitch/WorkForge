"""Event-log (directly-follows) and entity-column graphs: hand-checked counts, durations, skips and ties."""

from __future__ import annotations

from datetime import datetime

import polars as pl
import pytest

from app.core.errors import ValidationFailed
from app.engines.datasets import LoadedTable
from app.engines.graph_intelligence import run_analysis
from app.engines.graph_intelligence.process import build_entity_graph, build_event_log_graph
from app.models.graph import CyclesParams, EntityGraphSource, EventLogGraphSource
from app.models.results import FindingClass


def _t(data: dict) -> LoadedTable:
    return LoadedTable.from_frame(pl.DataFrame(data, strict=False), table_id="log", source_format="csv")


def _spec(**kw):
    return EventLogGraphSource(file_id="pfl_x", table_id="log", case_column="case", activity_column="act",
                               timestamp_column="ts", **kw)


def d(h: int, day: int = 1) -> datetime:
    return datetime(2026, 3, day, h)


LOG = {  # rows deliberately out of time order
    "case": ["c1", "c1", "c1", "c2", "c2", "c2", "c2", "c3", None, "c3"],
    "act": ["Register", "Check", "Approve", "Register", "Check", "Check", "Approve", "Register", "Check", None],
    "ts": [d(9), d(11), d(15), d(8), d(9), d(12), d(13), d(10), d(10), d(11)],
}


def test_directly_follows_counts_durations_and_variants():
    g, findings = build_event_log_graph(_t(LOG), _spec(), file_label="log.csv")
    e = {(x.source, x.target): x for x in g.edges}
    assert e[("act:Register", "act:Check")].weight == 2 and e[("act:Register", "act:Check")].attrs["cases"] == 2
    # Register->Check: c1 9->11 (2 h), c2 8->9 (1 h)
    assert e[("act:Register", "act:Check")].attrs["duration_mean"] == pytest.approx(1.5)
    assert e[("act:Register", "act:Check")].attrs["duration_max"] == pytest.approx(2)
    assert e[("act:Check", "act:Check")].weight == 1  # rework loop in c2
    assert e[("act:Check", "act:Approve")].weight == 2
    assert e[("__start__", "act:Register")].weight == 3 and e[("act:Approve", "__end__")].weight == 2
    assert e[("act:Register", "__end__")].weight == 1  # c3 has only Register (its other row has no activity)
    assert g.stats["cases"] == 3 and g.stats["events"] == 8 and g.stats["variants"] == 3
    assert g.stats["skipped_missing_case"] == 1 and g.stats["skipped_missing_activity"] == 1 and not g.complete
    stored = findings.done()
    assert any("3 distinct activity sequence" in f.statement for f in stored)
    # The rework loop is found by the ordinary cycle analysis.
    cyc = run_analysis(g, CyclesParams())
    assert cyc.result.self_loop_count == 1 and cyc.result.cycles


def test_ties_are_reported_and_ordered_by_row():
    log = {"case": ["a", "a", "a"], "act": ["X", "Y", "Z"], "ts": [d(9), d(9), d(10)]}
    g, findings = build_event_log_graph(_t(log), _spec(include_start_end=False), file_label="log.csv")
    assert {(x.source, x.target) for x in g.edges} == {("act:X", "act:Y"), ("act:Y", "act:Z")}
    assert g.stats["timestamp_ties"] == 1
    assert any(f.finding_class == FindingClass.limitation and "same time" in f.statement for f in findings.done())


def test_numeric_and_iso_text_times_and_invalid_times():
    g, _ = build_event_log_graph(_t({"case": ["a", "a", "a"], "act": ["X", "Y", "Z"], "ts": [3, 1, "bad"]}),
                                 _spec(include_start_end=False), file_label="l")
    assert [(x.source, x.target, x.attrs["duration_mean"], x.attrs["duration_unit"]) for x in g.edges] == [
        ("act:Y", "act:X", 2.0, "units")]
    assert g.stats["skipped_invalid_time"] == 1
    g2, _ = build_event_log_graph(_t({"case": ["a", "a"], "act": ["X", "Y"],
                                      "ts": ["2026-03-29T01:00", "2026-03-29T04:00"]}),
                                  _spec(include_start_end=False), file_label="l")
    assert g2.edges[0].attrs["duration_mean"] == pytest.approx(3)  # wall clock, no DST shift
    with pytest.raises(ValidationFailed) as exc:
        build_event_log_graph(_t({"case": ["a", "a"], "act": ["X", "Y"], "ts": ["2026-03-01", 5]}), _spec(),
                              file_label="l")
    assert exc.value.code == "mixed_time_types"
    with pytest.raises(ValidationFailed):
        build_event_log_graph(_t(LOG), EventLogGraphSource(file_id="p", table_id="log", case_column="nope",
                                                           activity_column="act", timestamp_column="ts"),
                              file_label="l")


def test_entity_graph_links_columns_of_a_row_and_keeps_columns_apart():
    t = _t({"person": ["Ann", "Bo", "Ann", None], "team": ["Red", "Red", "Blue", "Red"],
            "site": ["Ann", "North", "North", None]})
    g, findings = build_entity_graph(t, EntityGraphSource(file_id="p", table_id="log",
                                                          columns=["person", "team", "site"]), file_label="t")
    ids = {n.id: n for n in g.nodes}
    assert "person:Ann" in ids and "site:Ann" in ids and ids["person:Ann"].kind == "person"  # same text, apart
    w = {tuple(sorted((e.source, e.target))): e.weight for e in g.edges}
    assert w[("person:Ann", "team:Red")] == 1 and w[("person:Ann", "team:Blue")] == 1
    assert w[("site:North", "team:Red")] == 1 and w[("site:North", "team:Blue")] == 1
    assert not g.directed and g.stats["rows_without_link"] == 1
    assert any("fewer than two" in f.statement for f in findings.done())
