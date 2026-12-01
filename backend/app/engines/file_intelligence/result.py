"""Internal result type returned by each format reader to the dispatcher."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.models.files import Diagnostic, DocumentInspection, FileFormat, TableInspection, WorkbookMetadata

CancelCheck = Callable[[], None] | None
Progress = Callable[[float | None, str | None], None] | None


@dataclass
class FormatResult:
    """Format-specific part of a :class:`~app.models.files.FileInspection`."""

    format: FileFormat
    tables: list[TableInspection]
    diagnostics: list[Diagnostic] = field(default_factory=list)
    encoding: str | None = None
    delimiter: str | None = None
    workbook: WorkbookMetadata | None = None
    document: DocumentInspection | None = None
