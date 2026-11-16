"""The engine's result type and helpers shared by the methods."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.models.common import ApiModel
from app.models.reviews import EvidenceItem, VerificationStatus
from pydantic import Field


class VerificationOutcome(ApiModel):
    """Exactly the content fields of :class:`app.models.reviews.VerificationRecord`.

    The API layer adds ``verification_id``, ``finding_key``, ``finding_id``,
    ``decided_by`` and ``created_at``.
    """

    method_id: str | None
    method_version: str | None
    parameters: dict[str, Any] = Field(default_factory=dict)
    tested_proposition: str | None
    status: VerificationStatus
    status_reason: str
    criteria: dict[str, Any] | None = None
    evidence: list[EvidenceItem] = Field(default_factory=list)
    calculation_details: dict[str, Any] = Field(default_factory=dict)
    data_references: list[dict[str, Any]] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    additional_requirements: list[str] = Field(default_factory=list)


@dataclass
class MethodResult:
    """What a method computes; the dispatcher adds method id/version/parameters."""

    status: VerificationStatus
    status_reason: str
    tested_proposition: str | None = None
    criteria: dict[str, Any] | None = None
    evidence: list[EvidenceItem] = field(default_factory=list)
    calculation_details: dict[str, Any] = field(default_factory=dict)
    data_references: list[dict[str, Any]] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    additional_requirements: list[str] = field(default_factory=list)


class NotVerifiable(Exception):
    """Raised inside a method when the proposition cannot be tested."""

    def __init__(self, reason: str, requirements: list[str] | None = None, *,
                 tested_proposition: str | None = None, evidence: list[EvidenceItem] | None = None,
                 calculation_details: dict[str, Any] | None = None,
                 data_references: list[dict[str, Any]] | None = None,
                 limitations: list[str] | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.requirements = list(requirements or [])
        self.tested_proposition = tested_proposition
        self.evidence = list(evidence or [])
        self.calculation_details = dict(calculation_details or {})
        self.data_references = list(data_references or [])
        self.limitations = list(limitations or [])

    def to_result(self) -> MethodResult:
        return MethodResult(status=VerificationStatus.NOT_VERIFIABLE, status_reason=self.reason,
                            tested_proposition=self.tested_proposition, evidence=self.evidence,
                            calculation_details=self.calculation_details,
                            data_references=self.data_references, limitations=self.limitations,
                            additional_requirements=self.requirements)


def ev(description: str, values: Any = None, location: dict[str, Any] | None = None) -> EvidenceItem:
    return EvidenceItem(description=description, location=location, values=values)
