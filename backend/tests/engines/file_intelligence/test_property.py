"""Property test: CSV counts match a pure-Python reference computation."""

from __future__ import annotations

import csv
import io
import tempfile
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.engines.file_intelligence import inspect_file

# Typed cells: None (missing), ints, or "s_"-prefixed words, so no value can be
# re-interpreted by type inference (no nan/inf/true, dates, leading zeros, delimiters).
CELL = st.one_of(
    st.none(),
    st.integers(min_value=-1000, max_value=1000),
    st.text(alphabet="abcxyz", min_size=1, max_size=4).map(lambda s: "s_" + s),
)


@st.composite
def tables(draw):
    ncols = draw(st.integers(min_value=1, max_value=4))
    rows = draw(st.lists(st.lists(CELL, min_size=ncols, max_size=ncols), min_size=1, max_size=30))
    # duplicate a few rows on purpose
    extra = draw(st.lists(st.sampled_from(rows), max_size=5))
    return ncols, rows + extra


def _canonical(v):
    """Reference identity: a column's values are all ints or are read as strings."""
    return None if v is None else str(v)


@settings(max_examples=60, deadline=None, database=None,
          suppress_health_check=[HealthCheck.too_slow])
@given(tables())
def test_csv_counts_match_reference(table) -> None:
    ncols, rows = table
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([f"c{i}" for i in range(ncols)])
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "prop.csv"
        path.write_bytes(buf.getvalue().encode("utf-8"))
        result = inspect_file(path)

    t = result.tables[0]
    canon = [tuple(_canonical(v) for v in r) for r in rows]
    body = [r for r in canon if any(v is not None for v in r)]
    assert t.empty_row_count == len(canon) - len(body)
    assert t.row_count == len(body)
    assert t.duplicate_row_count == len(body) - len(set(body))
    assert t.column_count == ncols
    for i, c in enumerate(t.columns):
        values = [r[i] for r in body]
        assert c.null_count == sum(v is None for v in values)
        assert c.non_null_count == sum(v is not None for v in values)
        assert c.distinct_count == len({v for v in values if v is not None})
        non_null = [r[i] for r in rows if r[i] is not None and any(x is not None for x in r)]
        if not non_null:
            assert c.inferred_type.value == "empty"
        elif all(isinstance(v, int) for v in non_null):
            assert c.inferred_type.value == "integer"
        else:
            assert c.inferred_type.value == "string"
