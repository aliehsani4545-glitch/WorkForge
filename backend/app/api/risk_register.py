"""Project risk register endpoint: one read-only list of the risks every module has already found."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.core.services import Services, get_services
from app.engines.risk_register import RiskRegister, Source

router = APIRouter(tags=["risk-register"])

Svc = Annotated[Services, Depends(get_services)]


@router.get("/projects/{project_id}/risk-register", response_model=RiskRegister,
            summary="Risks and issues from the latest stored analyses, with evidence and coverage (no probabilities)")
def risk_register(project_id: str, svc: Svc,
                  min_severity: Annotated[Literal["critical", "high", "medium", "low", "info"] | None, Query()] = None,
                  source: Annotated[Source | None, Query()] = None) -> RiskRegister:
    return svc.risk_register.register(project_id, min_severity=min_severity, source=source)
