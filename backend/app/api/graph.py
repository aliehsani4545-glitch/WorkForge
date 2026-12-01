"""Graph Studio endpoints: build graphs (jobs), run analyses (jobs), and read filtered views of stored graphs.

Built graphs and analyses are stored in the shared results index (module ``graph_intelligence``) and are
listed and read through ``/projects/{p}/results``. Node ids can contain characters such as ``!``, ``'``
and spaces, so they are sent in request bodies, never in URL paths.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.core.services import Services, get_services
from app.models.common import Job
from app.models.graph import (GraphAnalysisRequest, GraphBuildInfo, GraphBuildRequest, GraphView, GraphViewRequest, NodeDetail,
                              NodeDetailRequest, NodeSearchHit, NodeSearchRequest, TableColumn)

router = APIRouter(tags=["graph-intelligence"])

Svc = Annotated[Services, Depends(get_services)]


@router.get("/projects/{project_id}/graph/files/{file_id}/columns", response_model=list[TableColumn],
            summary="Columns of one table of an attached file (for edge-list graphs)")
def table_columns(project_id: str, file_id: str, svc: Svc,
                  table_id: Annotated[str, Query(min_length=1, max_length=1024)]) -> list[TableColumn]:
    return svc.graph.columns(project_id, file_id, table_id)


@router.post("/projects/{project_id}/graph/builds", response_model=Job, status_code=status.HTTP_202_ACCEPTED,
             summary="Start a job that builds a graph from a workbook, a table edge list or a scheduling model")
def start_build(project_id: str, body: GraphBuildRequest, svc: Svc) -> Job:
    return svc.graph.start_build(project_id, body)


@router.post("/projects/{project_id}/graph/analyses", response_model=Job, status_code=status.HTTP_202_ACCEPTED,
             summary="Start a job that runs one analysis on a stored graph build")
def start_analysis(project_id: str, body: GraphAnalysisRequest, svc: Svc) -> Job:
    return svc.graph.start_analysis(project_id, body)


@router.get("/projects/{project_id}/graph/builds/{result_id}", response_model=GraphBuildInfo,
            summary="A stored graph build's result envelope and graph metadata, without nodes and edges")
def build_info(project_id: str, result_id: str, svc: Svc) -> GraphBuildInfo:
    return svc.graph.build_info(project_id, result_id)


@router.post("/projects/{project_id}/graph/builds/{result_id}/view", response_model=GraphView,
             summary="Filtered, capped and laid-out view of a stored graph build")
def graph_view(project_id: str, result_id: str, body: GraphViewRequest, svc: Svc) -> GraphView:
    return svc.graph.view(project_id, result_id, body)


@router.post("/projects/{project_id}/graph/builds/{result_id}/node", response_model=NodeDetail,
             summary="One node of a stored graph with its evidence and neighbours")
def graph_node(project_id: str, result_id: str, body: NodeDetailRequest, svc: Svc) -> NodeDetail:
    return svc.graph.node(project_id, result_id, body.node)


@router.post("/projects/{project_id}/graph/builds/{result_id}/search", response_model=list[NodeSearchHit],
             summary="Search the nodes of a stored graph by id or label")
def graph_search(project_id: str, result_id: str, body: NodeSearchRequest, svc: Svc) -> list[NodeSearchHit]:
    return svc.graph.search(project_id, result_id, body.q, body.limit)
