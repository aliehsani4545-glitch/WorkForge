"""Application settings endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.services import Services, get_services
from app.models.core import AppSettings, AppSettingsUpdate

router = APIRouter(tags=["settings"])

Svc = Annotated[Services, Depends(get_services)]


@router.get("/settings", response_model=AppSettings)
def get_settings(svc: Svc) -> AppSettings:
    return svc.settings.get()


@router.patch("/settings", response_model=AppSettings)
def update_settings(body: AppSettingsUpdate, svc: Svc) -> AppSettings:
    return svc.settings.update(body)
