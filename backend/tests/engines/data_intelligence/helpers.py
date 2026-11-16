"""Shared helpers for Data Intelligence tests."""

from __future__ import annotations

import json
from typing import Any

import polars as pl
from pydantic import BaseModel

from app.engines.data_intelligence import analyze_quality
from app.engines.datasets import LoadedTable
from app.models.data_quality import DataQualityReport, DataQualityRequest


def table(data: dict[str, list[Any]] | pl.DataFrame, **kw: Any) -> LoadedTable:
    df = data if isinstance(data, pl.DataFrame) else pl.DataFrame(data, strict=False)
    return LoadedTable.from_frame(df, **kw)


def analyze(data: dict[str, list[Any]] | pl.DataFrame | LoadedTable, **request: Any) -> DataQualityReport:
    t = data if isinstance(data, LoadedTable) else table(data)
    report = analyze_quality(t, DataQualityRequest(table_id=t.table_id, **request))
    assert_json_safe(report)
    return report


def assert_json_safe(model: BaseModel) -> None:
    json.dumps(model.model_dump(mode="json"), allow_nan=False)
    json.dumps(model.model_dump(mode="python"), allow_nan=False, default=str)


def column(report: DataQualityReport, name: str):
    return next(c for c in report.columns if c.name == name)


def finding_ids(report) -> list[str]:
    return [f.finding_id for f in report.findings]
