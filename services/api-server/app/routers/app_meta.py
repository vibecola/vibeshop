"""Мета-эндпоинты мобильного приложения."""

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Query

from app.database import get_db_pool
from app.models.app_version import AppVersionResponse, MobilePlatform
from app.repositories.app_versions import AppVersionRepository
from app.services.app_versions import AppVersionService

router = APIRouter(prefix="/app", tags=["App"])


def get_app_version_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> AppVersionService:
    return AppVersionService(AppVersionRepository(pool))


AppVersionServiceDep = Annotated[AppVersionService, Depends(get_app_version_service)]


@router.get("/version", response_model=AppVersionResponse, summary="Проверка версии приложения")
async def check_app_version(
    service: AppVersionServiceDep,
    platform: MobilePlatform = Query(..., description="Платформа: ios или android"),
    version: str = Query(..., description="Текущая версия приложения, например 1.4.0"),
) -> AppVersionResponse:
    """Проверить версию до авторизации и вернуть политику обновления платформы."""
    return await service.check_version(platform, version)
