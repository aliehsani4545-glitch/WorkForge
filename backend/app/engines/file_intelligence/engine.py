"""File Intelligence (Engine 01) dispatcher: :func:`inspect_file`."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

from app.core.errors import ValidationFailed
from app.models.files import FileInspection

from .delimited import inspect_delimited
from .documents import inspect_docx, inspect_markdown, inspect_pdf, inspect_text, inspect_xml
from .excel import inspect_excel
from .hashing import sha256_file
from .jsonfile import inspect_json
from .parquet import inspect_parquet
from .result import FormatResult

ENGINE_VERSION = "1.0"

_READERS: dict[str, Callable[..., FormatResult]] = {
    ".xlsx": inspect_excel,
    ".xlsm": inspect_excel,
    ".csv": inspect_delimited,
    ".tsv": inspect_delimited,
    ".json": inspect_json,
    ".parquet": inspect_parquet,
}

SUPPORTED_EXTENSIONS = tuple(_READERS)
"""Tabular formats: the only ones the dataset loader (data quality, rules, comparison) accepts."""

_DOCUMENT_READERS: dict[str, Callable[..., FormatResult]] = {
    ".txt": inspect_text,
    ".md": inspect_markdown,
    ".xml": inspect_xml,
    ".docx": inspect_docx,
    ".pdf": inspect_pdf,
}
DOCUMENT_EXTENSIONS = tuple(_DOCUMENT_READERS)
"""Document formats: inspected for text and structure, never loaded as datasets."""


def inspect_file(
    path: Path,
    *,
    preview_rows: int = 200,
    max_bytes: int | None = None,
    cancel_check: Callable[[], None] | None = None,
    progress: Callable[[float | None, str | None], None] | None = None,
) -> FileInspection:
    """Inspect a tabular or document file read-only and return a :class:`FileInspection`.

    Dispatches on the (case-insensitive) extension. Raises
    :class:`~app.core.errors.ValidationFailed` with code ``unsupported_format``,
    ``file_too_large``, ``file_not_found``, ``invalid_argument``, ``invalid_file``,
    ``parse_error`` or ``unsupported_json_shape``. Exceptions raised by
    ``cancel_check`` propagate unchanged. The input file is never written.
    """
    started = time.perf_counter()
    path = Path(path)
    if cancel_check is not None:
        cancel_check()
    suffix = path.suffix.lower()
    reader = _READERS.get(suffix) or _DOCUMENT_READERS.get(suffix)
    if reader is None:
        hint = (" Legacy .xls workbooks are not supported yet; support is planned separately."
                if suffix == ".xls" else "")
        raise ValidationFailed(
            f"Unsupported file format '{suffix or '(none)'}'. Supported: "
            f"{', '.join(SUPPORTED_EXTENSIONS + DOCUMENT_EXTENSIONS)}.{hint}",
            code="unsupported_format", details={"extension": suffix})
    if not path.is_file():
        raise ValidationFailed(f"File not found: {path.name}", code="file_not_found")
    size = path.stat().st_size
    if max_bytes is not None and size > max_bytes:
        raise ValidationFailed(f"File is {size} bytes; the limit is {max_bytes} bytes.",
                               code="file_too_large", details={"size_bytes": size, "max_bytes": max_bytes})
    if preview_rows < 0:
        raise ValidationFailed("preview_rows must be >= 0", code="invalid_argument")

    if progress:
        progress(0.0, "Hashing file")
    digest = sha256_file(path, cancel_check)
    result = reader(path, preview_rows=preview_rows, cancel_check=cancel_check, progress=progress)
    if progress:
        progress(1.0, "Done")
    return FileInspection(
        format=result.format, file_name=path.name, size_bytes=size, sha256=digest,
        encoding=result.encoding, delimiter=result.delimiter, tables=result.tables,
        workbook=result.workbook, document=result.document, diagnostics=result.diagnostics,
        elapsed_ms=(time.perf_counter() - started) * 1000.0, engine_version=ENGINE_VERSION)
