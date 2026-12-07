"""The export document: one format-independent description of an analysis result.

Every module adapter turns its stored result into an :class:`ExportDocument`; every renderer (PDF, XLSX, CSV, JSON,
HTML, SVG, PNG) turns the document into bytes. So all formats say the same thing, and a new format or module is one
new function, not a per-module one-off.

Integrity rules the adapters follow:

* values come from the stored engine output, unchanged (numbers keep full precision; text is not rewritten);
* a value that is missing, unknown or not computable is ``None`` (rendered as an empty cell in data formats and as
  "(missing)" in documents), never 0;
* every warning and limitation of the source is carried into ``warnings`` / the status banner;
* the exact engine payload is kept in ``payload`` for the JSON format, with a SHA-256 of its canonical JSON.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

# Called by renderers between tables (and every few thousand rows) with a progress message; the export job uses it
# to check for cancellation and to report progress. It may raise to stop rendering.
Tick = Callable[[str], None]

ColumnType = Literal["text", "integer", "number", "boolean", "datetime", "formula_text", "json"]
Tone = Literal["normal", "meta", "note", "warning", "missing"]
EXPORT_SCHEMA = "workforge.analysis-export/1"


@dataclass
class Column:
    key: str
    label: str
    type: ColumnType = "text"
    unit: str | None = None


@dataclass
class TableBlock:
    id: str
    title: str
    columns: list[Column]
    rows: list[list[Any]]
    note: str | None = None
    key_column: str | None = None
    kind: str = "table"


@dataclass
class ChartBlock:
    """A bar chart (vertical or horizontal) or a count matrix (heat map with numbers)."""
    id: str
    title: str
    chart: Literal["bar", "hbar", "matrix"]
    categories: list[str] = field(default_factory=list)
    series: list[tuple[str, list[float | None]]] = field(default_factory=list)
    value_label: str = ""
    unit: str | None = None
    row_labels: list[str] = field(default_factory=list)
    col_labels: list[str] = field(default_factory=list)
    matrix: list[list[float | None]] = field(default_factory=list)
    note: str | None = None
    kind: str = "chart"


@dataclass
class KeyValueBlock:
    items: list[tuple[str, Any]]
    title: str | None = None
    kind: str = "kv"


@dataclass
class TextBlock:
    text: str
    tone: Tone = "normal"
    kind: str = "text"


@dataclass
class BulletBlock:
    items: list[str]
    kind: str = "bullets"


Block = TableBlock | ChartBlock | KeyValueBlock | TextBlock | BulletBlock


@dataclass
class Section:
    id: str
    title: str
    blocks: list[Block] = field(default_factory=list)
    level: int = 1


@dataclass
class ExportDocument:
    title: str
    module: str
    module_label: str
    source_label: str
    project_name: str
    generated_at: datetime
    workforge_version: str
    engine: str
    engine_version: str
    mode: Literal["full", "view"]
    complete: bool
    status_reasons: list[str]
    metadata: list[tuple[str, Any]]
    parameters: dict[str, Any]
    warnings: list[str]
    sections: list[Section]
    payload: Any
    source_sha256: str
    view_description: str | None = None
    source_file_name: str | None = None
    source_file_sha256: str | None = None
    notes: list[str] = field(default_factory=list)   # rendering notes added by renderers

    def tables(self) -> list[TableBlock]:
        return [b for s in self.sections for b in s.blocks if isinstance(b, TableBlock)]

    def charts(self) -> list[ChartBlock]:
        return [b for s in self.sections for b in s.blocks if isinstance(b, ChartBlock)]


def json_safe(value: Any) -> Any:
    """JSON-ready copy: NaN and infinities become the strings 'NaN', 'Infinity', '-Infinity' (stated in the notes)."""
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return value
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def canonical_sha256(payload: Any) -> str:
    text = json.dumps(json_safe(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def display(value: Any, column_type: str = "text") -> str:
    """Text for document formats (PDF, HTML). Numbers use repr (full precision); None is '(missing)'."""
    if value is None:
        return "(missing)"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return repr(value)
        return repr(value)
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if isinstance(value, (dict, list)):
        return json.dumps(json_safe(value), ensure_ascii=False, default=str)
    return str(value)
