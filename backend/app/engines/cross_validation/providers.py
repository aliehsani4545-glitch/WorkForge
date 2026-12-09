"""Data access the Cross-Validation Engine needs, as a Protocol.

The API layer implements :class:`VerificationContext` over project storage. The
engine never touches storage, the network or reviewer-supplied paths directly:
every file is addressed through ``resolve_file`` and the opaque ``file_id`` it
returns.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

import polars as pl

from app.engines.datasets import LoadedTable
from app.models.optimization import OptimizationModel
from app.models.results import AnalysisResult
from app.models.rules import Rule
from app.models.scheduling import SchedulingProblem
from app.models.xray import WorkbookXRay


@dataclass(frozen=True)
class FileRef:
    """A project file that a reference resolved to."""

    file_id: str
    name: str
    sha256: str | None = None
    source_id: str | None = None


@dataclass(frozen=True)
class ScheduleModelRef:
    """The current version of a project scheduling model (read-only)."""

    model_id: str
    name: str
    version: int
    problem: SchedulingProblem
    fingerprint: str  # SHA-256 of the canonical problem JSON, as in review packages


@dataclass(frozen=True)
class ResultRef:
    """A stored analysis result and whether its input files are unchanged (read-only)."""

    result: AnalysisResult
    changed_inputs: list[str] = field(default_factory=list)  # file ids whose SHA-256 differs now
    missing_inputs: list[str] = field(default_factory=list)  # file ids no longer in the project


@dataclass(frozen=True)
class OptimizationModelRef:
    """The current version of a saved optimization model (read-only)."""

    model_id: str
    name: str
    version: int
    model: OptimizationModel
    fingerprint: str  # SHA-256 of the canonical model JSON, as in review packages


@dataclass(frozen=True)
class Ambiguous:
    """Several project files match the reference (e.g. the same name twice)."""

    candidates: list[FileRef] = field(default_factory=list)


@dataclass(frozen=True)
class NotFound:
    reason: str = "No project file matches the reference"


FileResolution = FileRef | Ambiguous | NotFound


@runtime_checkable
class VerificationContext(Protocol):
    """Read-only access to one project's files and analysis results.

    Implementations raise :class:`app.core.errors.NotFoundError` /
    :class:`app.core.errors.ValidationFailed` for missing tables, sheets or
    invalid addresses; the dispatcher turns those into NOT_VERIFIABLE outcomes.
    """

    def resolve_file(self, ref: dict[str, Any]) -> FileResolution:
        """Resolve ``{file_id?, source_id?, file?, sha256?}``.

        Match by ``file_id`` (then ``source_id``) first; otherwise by exact file
        name among the project's files (``Ambiguous`` if several match). When a
        ``sha256`` is given, it must agree with the matched file.
        """
        ...

    def get_xray(self, file_id: str) -> WorkbookXRay | None:
        """Latest stored Workbook X-Ray of the file, or ``None`` if never run."""
        ...

    def load_table(self, file_id: str, table_id: str) -> LoadedTable: ...

    def list_tables(self, file_id: str) -> list[str]: ...

    def get_rule(self, rule_id: str) -> Rule | None: ...

    def load_rule_tables(self, rule: Rule) -> tuple[pl.DataFrame, pl.DataFrame | None]:
        """(data frame of the rule's binding, reference frame for reference rules or ``None``)."""
        ...

    def read_cell_cached_value(self, file_id: str, sheet: str, cell: str) -> Any:
        """Excel's cached value of ``sheet!cell`` (openpyxl ``data_only=True``).

        Returns ``None`` when the cell has no cached value (empty, or a formula
        without a stored result). A formula whose cached result is empty text
        returns ``""`` (a known value). Raises ``NotFoundError`` (code
        ``sheet_not_found``) for an unknown sheet and ``ValidationFailed`` for an
        invalid address or a non-workbook file.
        """
        ...

    def get_schedule_model(self, model_id: str) -> ScheduleModelRef | None:
        """Current version of a scheduling model, or ``None`` if the project has no such model."""
        ...

    def get_result(self, result_id: str) -> ResultRef | None:
        """A stored analysis result, or ``None`` if the project has no such result."""
        ...

    def get_optimization_model(self, model_id: str) -> OptimizationModelRef | None:
        """Current version of a saved optimization model, or ``None``."""
        ...
