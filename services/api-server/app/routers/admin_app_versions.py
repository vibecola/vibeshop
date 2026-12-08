"""Административное управление версиями мобильного приложения."""

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends

from app.database import get_db_pool
from app.models.app_version import (
    AppVersionSettings,
    AppVersionSettingsListResponse,
    AppVersionSettingsUpdate,
    MobilePlatform,
)
from app.repositories.app_versions import AppVersionRepository
from app.services.app_versions import AppVersionService
from app.utils import security

router = APIRouter(prefix="/admin/app-versions", tags=["Admin App Versions"])


def get_app_version_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> AppVersionService:
    return AppVersionService(AppVersionRepository(pool))


async def require_admin_session(
    current_user: dict = Depends(security.get_current_user),
) -> dict:
    """Допускать только пользовательскую admin-сессию, без service token."""
    security.check_admin(current_user, "управлять версиями приложения")
    return current_user


AppVersionServiceDep = Annotated[AppVersionService, Depends(get_app_version_service)]
AdminSessionDep = Annotated[dict, Depends(require_admin_session)]


@router.get(
    "",
    response_model=AppVersionSettingsListResponse,
    summary="Настройки версий iOS и Android",
)
async def list_app_versions(
    service: AppVersionServiceDep,
    current_user: AdminSessionDep,
) -> AppVersionSettingsListResponse:
    return AppVersionSettingsListResponse(items=await service.list_settings())


@router.get(
    "/{platform}",
    response_model=AppVersionSettings,
    summary="Настройки версии одной платформы",
)
async def get_app_version(
    platform: MobilePlatform,
    service: AppVersionServiceDep,
    current_user: AdminSessionDep,
) -> AppVersionSettings:
    return await service.get_settings(platform)


@router.patch(
    "/{platform}",
    response_model=AppVersionSettings,
    summary="Изменить настройки версии платформы",
)
async def update_app_version(
    platform: MobilePlatform,
    body: AppVersionSettingsUpdate,
    service: AppVersionServiceDep,
    current_user: AdminSessionDep,
) -> AppVersionSettings:
    return await service.update_settings(
        platform,
        body,
        admin_id=current_user.get("id"),
    )
