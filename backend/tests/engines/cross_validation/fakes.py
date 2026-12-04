"""In-memory VerificationContext for tests (the real one lives in the API layer)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import openpyxl
import polars as pl
from openpyxl.utils import coordinate_to_tuple

from app.core.errors import NotFoundError, ValidationFailed
from app.engines.cross_validation import Ambiguous, FileRef, NotFound
from app.engines.cross_validation.providers import OptimizationModelRef, ResultRef, ScheduleModelRef
from app.engines.datasets import LoadedTable
from app.models.reviews import Finding, VerificationStatus
from app.models.rules import ReferenceRule, Rule
from app.models.xray import WorkbookXRay


@dataclass
class FakeContext:
    files: list[FileRef] = field(default_factory=list)
    paths: dict[str, Path] = field(default_factory=dict)
    xrays: dict[str, WorkbookXRay] = field(default_factory=dict)
    tables: dict[tuple[str, str], pl.DataFrame] = field(default_factory=dict)
    rules: dict[str, Rule] = field(default_factory=dict)
    schedules: dict[str, ScheduleModelRef] = field(default_factory=dict)
    results: dict[str, ResultRef] = field(default_factory=dict)
    optimization_models: dict[str, OptimizationModelRef] = field(default_factory=dict)
    calls: list[tuple[str, Any]] = field(default_factory=list)

    def add_file(self, file_id: str, name: str, *, path: Path | None = None, sha256: str | None = None,
                 source_id: str | None = None) -> FileRef:
        ref = FileRef(file_id=file_id, name=name, sha256=sha256, source_id=source_id)
        self.files.append(ref)
        if path is not None:
            self.paths[file_id] = path
        return ref

    def add_table(self, file_id: str, table_id: str, df: pl.DataFrame) -> None:
        self.tables[(file_id, table_id)] = df

    # ---- protocol
    def resolve_file(self, ref: dict[str, Any]):
        self.calls.append(("resolve_file", dict(ref)))
        matches: list[FileRef] = []
        if ref.get("file_id"):
            matches = [f for f in self.files if f.file_id == ref["file_id"]]
        elif ref.get("source_id"):
            matches = [f for f in self.files if f.source_id == ref["source_id"] or f.file_id == ref["source_id"]]
        elif ref.get("file"):
            matches = [f for f in self.files if f.name == ref["file"]]
        elif ref.get("sha256"):
            matches = [f for f in self.files if f.sha256 == ref["sha256"]]
        if ref.get("sha256"):
            matches = [f for f in matches if f.sha256 == ref["sha256"]]
        if not matches:
            return NotFound("no project file matches")
        if len(matches) > 1:
            return Ambiguous(candidates=matches)
        return matches[0]

    def get_xray(self, file_id: str) -> WorkbookXRay | None:
        return self.xrays.get(file_id)

    def load_table(self, file_id: str, table_id: str) -> LoadedTable:
        df = self.tables.get((file_id, table_id))
        if df is None:
            raise NotFoundError(f"Table {table_id!r} not found", code="table_not_found")
        return LoadedTable.from_frame(df, table_id=table_id)

    def list_tables(self, file_id: str) -> list[str]:
        return [t for (f, t) in self.tables if f == file_id]

    def get_rule(self, rule_id: str) -> Rule | None:
        return self.rules.get(rule_id)

    def load_rule_tables(self, rule: Rule) -> tuple[pl.DataFrame, pl.DataFrame | None]:
        df = self.load_table(rule.binding.file_id, rule.binding.table_id).df
        ref = None
        if isinstance(rule.body, ReferenceRule):
            ref = self.load_table(rule.body.reference.file_id, rule.body.reference.table_id).df
        return df, ref

    def read_cell_cached_value(self, file_id: str, sheet: str, cell: str) -> Any:
        path = self.paths.get(file_id)
        if path is None:
            raise ValidationFailed("Not a workbook", code="unsupported_file")
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        try:
            titles = {n.lower(): n for n in wb.sheetnames}
            if sheet.lower() not in titles:
                raise NotFoundError(f"Sheet {sheet!r} not found", code="sheet_not_found")
            row, col = coordinate_to_tuple(cell)
            ws = wb[titles[sheet.lower()]]
            return ws.cell(row=row, column=col).value
        finally:
            wb.close()


    def get_schedule_model(self, model_id: str) -> ScheduleModelRef | None:
        self.calls.append(("get_schedule_model", model_id))
        return self.schedules.get(model_id)

    def get_result(self, result_id: str) -> ResultRef | None:
        self.calls.append(("get_result", result_id))
        return self.results.get(result_id)

    def get_optimization_model(self, model_id: str) -> OptimizationModelRef | None:
        self.calls.append(("get_optimization_model", model_id))
        return self.optimization_models.get(model_id)


def make_finding(**kw: Any) -> Finding:
    base: dict[str, Any] = dict(
        id="fnd_0001", import_id="imp_0001", finding_id="F001", origin="external", reviewer_provider="Claude",
        round=1, category=None, severity="medium", finding_type="hypothesis", confidence="medium",
        claim="(claim text is never interpreted)", location={}, raw={}, current_status=VerificationStatus.PENDING)
    base.update(kw)
    return Finding(**base)
