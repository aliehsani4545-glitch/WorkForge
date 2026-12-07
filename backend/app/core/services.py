"""Application service container.

``create_app`` builds the container eagerly and stores it on
``app.state.services``, so storage is initialised (and migrated) before the
first request. The FastAPI lifespan is used only to shut the job manager down
on exit. Routers obtain the container through :func:`get_services`.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from app.core.config import Settings
from app.jobs.manager import JobManager
from app.storage.analysis_export_store import AnalysisExportService
from app.storage.audit import AuditService, ProjectDatabases
from app.storage.backups import BackupService
from app.storage.cases_store import CaseService
from app.storage.catalog import Catalog
from app.storage.comparison_store import ComparisonService
from app.storage.grants import GrantService
from app.storage.graph_store import GraphService
from app.storage.layout import DataLayout
from app.storage.model_studio_store import ModelStudioService
from app.storage.project_files import ProjectFileService
from app.storage.optimization_store import OptimizationService
from app.storage.projects import ProjectService
from app.storage.quality_store import QualityService
from app.storage.reports_store import ReportService
from app.storage.review_loop import ReviewLoopService
from app.storage.results_store import ResultsService
from app.storage.risk_register_store import RiskRegisterService
from app.storage.reviews_store import ReviewService
from app.storage.rules_store import RuleService
from app.storage.schedule_export_store import ScheduleExportService
from app.storage.schedule_impact_store import ScheduleImpactService
from app.storage.schedule_import_store import ScheduleImportService
from app.storage.schedule_store import ScheduleService
from app.storage.settings_store import SettingsService
from app.storage.statistics_store import StatisticsService
from app.storage.simulation_store import SimulationService
from app.storage.structure_store import StructureService
from app.storage.xray_store import XRayService

JOB_SHUTDOWN_TIMEOUT_SECONDS = 3.0


@dataclass
class Services:
    layout: DataLayout
    catalog: Catalog
    project_dbs: ProjectDatabases
    audit: AuditService
    settings: SettingsService
    projects: ProjectService
    grants: GrantService
    backups: BackupService
    jobs: JobManager
    project_files: ProjectFileService
    xray: XRayService
    structure: StructureService
    quality: QualityService
    rules: RuleService
    reviews: ReviewService
    review_loop: ReviewLoopService
    scheduling: ScheduleService
    schedule_import: ScheduleImportService
    schedule_export: ScheduleExportService
    schedule_impact: ScheduleImpactService
    results: ResultsService
    graph: GraphService
    statistics: StatisticsService
    simulation: SimulationService
    optimization: OptimizationService
    risk_register: RiskRegisterService
    cases: CaseService
    reports: ReportService
    comparison: ComparisonService
    model_studio: ModelStudioService
    exports: AnalysisExportService

    def close(self) -> None:
        self.jobs.shutdown(timeout=JOB_SHUTDOWN_TIMEOUT_SECONDS)


def build_services(settings: Settings) -> Services:
    layout = DataLayout(settings.data_dir)
    catalog = Catalog(layout)
    project_dbs = ProjectDatabases(layout)
    audit = AuditService(project_dbs)
    app_settings = SettingsService(catalog)
    projects = ProjectService(catalog, project_dbs, audit)
    grants = GrantService(catalog, app_settings)
    jobs = JobManager()
    xray = XRayService(project_dbs, projects, grants, audit, jobs)
    cases = CaseService(project_dbs, projects, audit)
    reviews = ReviewService(layout, project_dbs, projects, grants, audit, jobs, app_version=settings.version,
                            cases=cases)
    scheduling = ScheduleService(project_dbs, projects, audit, jobs)
    structure = StructureService(project_dbs, projects, grants, audit, jobs, xray)
    quality = QualityService(project_dbs, projects, grants, audit, jobs)
    results = ResultsService(project_dbs, audit)
    review_loop = ReviewLoopService(layout, project_dbs, projects, grants, audit, jobs, reviews,
                                    app_version=settings.version)
    rules = RuleService(project_dbs, projects, grants, audit, jobs)
    simulation = SimulationService(project_dbs, projects, grants, audit, jobs, scheduling, results)
    optimization = OptimizationService(project_dbs, projects, grants, audit, jobs, results, rules, scheduling)
    # model_studio calls the other engines in process; it reads them from this container (late-bound).
    container: Services = Services(
        layout=layout, catalog=catalog, project_dbs=project_dbs, audit=audit,
        settings=app_settings, projects=projects, grants=grants,
        backups=BackupService(layout, projects, audit, app_version=settings.version),
        jobs=jobs,
        project_files=ProjectFileService(project_dbs, projects, grants, audit, app_settings, jobs),
        xray=xray,
        structure=structure,
        quality=quality,
        rules=rules,
        reviews=reviews,
        review_loop=review_loop,
        scheduling=scheduling,
        schedule_import=ScheduleImportService(project_dbs, grants, audit, jobs, xray, scheduling),
        schedule_export=ScheduleExportService(layout, project_dbs, grants, audit, jobs, xray, scheduling),
        schedule_impact=ScheduleImpactService(project_dbs, grants, audit, jobs, xray, scheduling),
        results=results,
        graph=GraphService(project_dbs, projects, grants, jobs, xray, structure, scheduling, results),
        statistics=StatisticsService(project_dbs, projects, grants, audit, jobs, quality, results),
        simulation=simulation,
        optimization=optimization,
        risk_register=RiskRegisterService(project_dbs, projects, review_loop),
        cases=cases,
        reports=ReportService(project_dbs, projects, audit, results),
        comparison=ComparisonService(project_dbs, projects, grants, audit, jobs, results, scheduling, review_loop,
                                     optimization=optimization, simulation=simulation),
        model_studio=ModelStudioService(project_dbs, projects, audit, jobs, results, lambda: container),
        exports=AnalysisExportService(layout, project_dbs, audit, jobs, lambda: container, settings.version),
    )
    return container


def get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services
