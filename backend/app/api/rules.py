"""Rule Engine endpoints: templates, project rules (CRUD) and rule runs.

Rules are structured JSON (a typed expression tree) validated by Pydantic and
against the bound table's schema; they are never evaluated as code. Rule runs
execute as jobs and are stored in the project database. Run routes are
declared before ``/rules/{rule_id}`` so that ``runs`` is never taken as a rule id.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, Query, status

from app.core.services import Services, get_services
from app.models.common import ApiModel, Job
from app.models.rules import Rule, RuleCreate, RuleRun, RuleRunRequest, RuleTemplate, RuleUpdate

router = APIRouter(tags=["rules"])

Svc = Annotated[Services, Depends(get_services)]


class RuleRunSummary(ApiModel):
    run_id: str
    created_at: datetime
    hard_violations: int
    soft_penalty: float
    rules_passed: int
    rules_violated: int
    rules_errored: int


class RuleDeleted(ApiModel):
    status: Literal["deleted"] = "deleted"


@router.get("/rules/templates", response_model=list[RuleTemplate], summary="Built-in rule templates")
def list_templates(svc: Svc) -> list[RuleTemplate]:
    return svc.rules.templates()


# ---------------------------------------------------------------- runs (before /rules/{rule_id})
@router.post("/projects/{project_id}/rules/runs", response_model=Job, status_code=status.HTTP_202_ACCEPTED,
             summary="Start a rule run job (empty rule_ids = all enabled rules)")
def start_run(project_id: str, svc: Svc, body: Annotated[RuleRunRequest | None, Body()] = None) -> Job:
    return svc.rules.start_run(project_id, body if body is not None else RuleRunRequest())


@router.get("/projects/{project_id}/rules/runs", response_model=list[RuleRunSummary],
            summary="Rule run summaries, newest first")
def list_runs(project_id: str, svc: Svc,
              limit: Annotated[int, Query(ge=1, le=500)] = 100) -> list[RuleRunSummary]:
    return [RuleRunSummary.model_validate(r) for r in svc.rules.list_runs(project_id, limit)]


@router.get("/projects/{project_id}/rules/runs/{run_id}", response_model=RuleRun, summary="One rule run")
def get_run(project_id: str, run_id: str, svc: Svc) -> RuleRun:
    return svc.rules.get_run(project_id, run_id)


# ---------------------------------------------------------------- rules
@router.post("/projects/{project_id}/rules", response_model=Rule, status_code=status.HTTP_201_CREATED,
             summary="Create a rule (validated against the bound table's schema)")
def create_rule(project_id: str, body: RuleCreate, svc: Svc) -> Rule:
    return svc.rules.create(project_id, body)


@router.get("/projects/{project_id}/rules", response_model=list[Rule],
            summary="Project rules ordered by priority, then name")
def list_rules(project_id: str, svc: Svc) -> list[Rule]:
    return svc.rules.list(project_id)


@router.get("/projects/{project_id}/rules/{rule_id}", response_model=Rule, summary="One rule")
def get_rule(project_id: str, rule_id: str, svc: Svc) -> Rule:
    return svc.rules.get(project_id, rule_id)


@router.patch("/projects/{project_id}/rules/{rule_id}", response_model=Rule,
              summary="Update a rule (re-validated; version incremented)")
def update_rule(project_id: str, rule_id: str, body: RuleUpdate, svc: Svc) -> Rule:
    return svc.rules.update(project_id, rule_id, body)


@router.delete("/projects/{project_id}/rules/{rule_id}", response_model=RuleDeleted,
               summary="Delete a rule (past runs keep their results)")
def delete_rule(project_id: str, rule_id: str, svc: Svc) -> RuleDeleted:
    svc.rules.delete(project_id, rule_id)
    return RuleDeleted()
