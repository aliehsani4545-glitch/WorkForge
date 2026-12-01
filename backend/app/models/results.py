"""Shared analytical result contract (the "results index").

Every analytical module (Statistics, Graph, Simulation, Optimization, Comparison, Model Studio, ...) stores
each completed analysis as one ``AnalysisResult``: a common envelope, plus the module's own full payload.
The envelope is what other modules rely on:

- Comparison Studio compares two results through their ``metrics``: same ``key``, same ``unit`` and the
  stated ``direction``. A metric that is missing on one side, or has a different unit or basis, is
  reported as not directly comparable, never silently matched.
- Report Studio quotes ``findings`` with their ``finding_class``, so facts, calculations, assumptions,
  inferences, recommendations, unverified statements and limitations stay distinguishable, and every
  finding carries its evidence.
- ``provenance`` records exactly what produced the result (inputs with fingerprints, parameters, seed,
  engine version), so it can be traced and reproduced.

Results are immutable (append-only table). A module never edits a stored result; it stores a new one.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from app.models.common import ApiModel

# Patterns are anchored: Pydantic applies `pattern` as a search, not a full match.
RESULT_ID_PATTERN = r"^RES-[0-9]{8}-[0-9a-f]{12}$"
MODULE_PATTERN = r"^[a-z][a-z0-9_]{1,40}$"
KEY_PATTERN = r"^[A-Za-z0-9_.:\-]{1,120}$"


class ResultStatus(StrEnum):
    completed = "completed"          # the analysis ran to completion on all of its input
    partial = "partial"              # it ran, but on part of the input or with parts not computable (see findings)
    infeasible = "infeasible"        # a model was proven to have no solution
    not_computable = "not_computable"  # the analysis could not produce a result (reason in status_explanation)
    failed = "failed"                # an error stopped it
    cancelled = "cancelled"          # the user cancelled it


class MetricBasis(StrEnum):
    measured = "measured"        # read directly from the input data
    calculated = "calculated"    # computed exactly from the input (deterministic formula)
    estimated = "estimated"      # a statistical estimate (has uncertainty)
    simulated = "simulated"      # an outcome of a simulation run (depends on assumptions and seed)
    optimised = "optimised"      # a value of a solution found by an optimiser
    bound = "bound"              # a proven bound (for example a solver's lower bound)
    assumed = "assumed"          # an input assumption, not a result


class Direction(StrEnum):
    higher_is_better = "higher_is_better"
    lower_is_better = "lower_is_better"
    neutral = "neutral"          # a change is neither good nor bad by itself


class FindingClass(StrEnum):
    fact = "fact"                    # directly observed in the input
    calculation = "calculation"      # follows from a deterministic calculation
    assumption = "assumption"        # taken as given by the analysis
    inference = "inference"          # a conclusion that goes beyond the data (for example a statistical test)
    recommendation = "recommendation"  # a suggested action; never applied automatically
    unverified = "unverified"        # a statement WorkForge has not verified (for example from a reviewer)
    limitation = "limitation"        # what the analysis cannot show


class Severity(StrEnum):
    info = "info"
    low = "low"
    medium = "medium"
    high = "high"
    critical = "critical"


class EvidenceRef(ApiModel):
    kind: str = Field(pattern=MODULE_PATTERN, description="file, table, column, cell, sheet, result, model, run, rule, node, ...")
    ref: str = Field(min_length=1, max_length=500, description="Identifier of the evidence (file id, result id, cell address, ...)")
    detail: str | None = Field(None, max_length=2000)


class Metric(ApiModel):
    key: str = Field(pattern=KEY_PATTERN, description="Stable key; equal keys mean the same quantity")
    label: str = Field(min_length=1, max_length=200)
    value: float | int | str | bool | None = Field(description="None = not computable (never 0 in its place)")
    unit: str | None = Field(None, max_length=40)
    basis: MetricBasis
    direction: Direction = Direction.neutral
    group: str | None = Field(None, max_length=80, description="Optional grouping for display (for example a column name)")
    note: str | None = Field(None, max_length=1000)


class Finding(ApiModel):
    id: str = Field(pattern=KEY_PATTERN)
    finding_class: FindingClass
    severity: Severity = Severity.info
    statement: str = Field(min_length=1, max_length=4000)
    evidence: list[EvidenceRef] = Field(default_factory=list, max_length=200)


class InputRef(ApiModel):
    kind: str = Field(pattern=MODULE_PATTERN, description="file, table, result, model, run, ...")
    ref: str = Field(min_length=1, max_length=500)
    fingerprint: str | None = Field(None, max_length=128, description="SHA-256 (or other stated hash) of the input as used")
    label: str | None = Field(None, max_length=300)


class Provenance(ApiModel):
    inputs: list[InputRef] = Field(default_factory=list, max_length=100)
    parameters: dict[str, Any] = Field(default_factory=dict, description="Every parameter that affects the result")
    seed: int | None = Field(None, description="Random seed, when randomness is involved")
    engine: str = Field(pattern=MODULE_PATTERN)
    engine_version: str = Field(min_length=1, max_length=40)
    deterministic: bool = Field(description="True when the same inputs, parameters and seed give the same result")
    input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$", description="SHA-256 over inputs + parameters + seed")


class AnalysisResultCreate(ApiModel):
    """What a module hands to the results store (the store assigns id, project and time)."""
    module: str = Field(pattern=MODULE_PATTERN)
    kind: str = Field(pattern=MODULE_PATTERN, description="Module-specific result kind, for example 'descriptive'")
    title: str = Field(min_length=1, max_length=300)
    status: ResultStatus
    status_explanation: str | None = Field(None, max_length=4000)
    quality: str | None = Field(None, max_length=80, description="Module-specific quality label, for example 'proven_optimal' or 'heuristic'")
    summary: str | None = Field(None, max_length=4000)
    provenance: Provenance
    metrics: list[Metric] = Field(default_factory=list, max_length=5000)
    findings: list[Finding] = Field(default_factory=list, max_length=2000)


class AnalysisResult(AnalysisResultCreate):
    id: str = Field(pattern=RESULT_ID_PATTERN)
    project_id: str
    created_at: datetime


class AnalysisResultSummary(ApiModel):
    id: str
    module: str
    kind: str
    title: str
    status: ResultStatus
    quality: str | None
    created_at: datetime
    input_fingerprint: str
    metric_count: int
    finding_count: int


class AnalysisResultWithPayload(ApiModel):
    result: AnalysisResult
    payload: dict[str, Any] = Field(description="The module's own full result (its schema is the module's contract)")
