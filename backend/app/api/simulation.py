"""Simulation Lab endpoints: saved model definitions (CRUD), numeric columns for empirical distributions,
and simulation runs (jobs). Results are read through the shared results index (module ``simulation``).

Definitions are structured JSON validated by Pydantic; expressions are typed trees and are never executed
as code. Simulated outcomes are results under stated assumptions and seeds, not forecasts.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.services import Services, get_services
from app.models.common import Job
from app.models.simulation import (NumericColumn, SimulationModel, SimulationModelBody, SimulationModelDeleted,
                                   SimulationModelSummary, SimulationRunRequest)

router = APIRouter(tags=["simulation"])

Svc = Annotated[Services, Depends(get_services)]


@router.get("/projects/{project_id}/simulation/models", response_model=list[SimulationModelSummary],
            summary="Saved simulation models, most recently updated first")
def list_models(project_id: str, svc: Svc) -> list[SimulationModelSummary]:
    return svc.simulation.list_models(project_id)


@router.post("/projects/{project_id}/simulation/models", response_model=SimulationModel,
             status_code=status.HTTP_201_CREATED, summary="Save a simulation model")
def create_model(project_id: str, body: SimulationModelBody, svc: Svc) -> SimulationModel:
    return svc.simulation.create_model(project_id, body)


@router.get("/projects/{project_id}/simulation/models/{model_id}", response_model=SimulationModel,
            summary="One simulation model")
def get_model(project_id: str, model_id: str, svc: Svc) -> SimulationModel:
    return svc.simulation.get_model(project_id, model_id)


@router.put("/projects/{project_id}/simulation/models/{model_id}", response_model=SimulationModel,
            summary="Replace a simulation model (optimistic concurrency with expected_version)")
def update_model(project_id: str, model_id: str, body: SimulationModelBody, svc: Svc,
                 expected_version: Annotated[int | None, Query(ge=1)] = None) -> SimulationModel:
    return svc.simulation.update_model(project_id, model_id, body, expected_version)


@router.delete("/projects/{project_id}/simulation/models/{model_id}", response_model=SimulationModelDeleted,
               summary="Delete a simulation model (stored results are kept)")
def delete_model(project_id: str, model_id: str, svc: Svc) -> SimulationModelDeleted:
    svc.simulation.delete_model(project_id, model_id)
    return SimulationModelDeleted()


@router.get("/projects/{project_id}/files/{file_id}/numeric-columns", response_model=list[NumericColumn],
            summary="Columns of a table with numeric values (for empirical distributions)")
def numeric_columns(project_id: str, file_id: str, svc: Svc,
                    table_id: Annotated[str, Query(min_length=1, max_length=1024)]) -> list[NumericColumn]:
    return svc.simulation.numeric_columns(project_id, file_id, table_id)


@router.post("/projects/{project_id}/simulation/runs", response_model=Job, status_code=status.HTTP_202_ACCEPTED,
             summary="Start a simulation job (parametric, staffing or queue)")
def start_run(project_id: str, body: SimulationRunRequest, svc: Svc) -> Job:
    """The job result is ``{result_id, kind}``; read it with ``GET /projects/{p}/results/{result_id}``."""
    return svc.simulation.start_run(project_id, body)
