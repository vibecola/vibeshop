"""Матрица уведомлений аккаунта (NEC-618)."""

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends

from app.database import get_db_pool
from app.models.notification_settings import NotificationSettingsResponse, NotificationSettingUpdate
from app.repositories.notification_settings import NotificationSettingsRepository
from app.repositories.push_subscriptions import PushSubscriptionRepository
from app.services.notification_settings import NotificationSettingsService
from app.utils import security

router = APIRouter(prefix="/users/me/notification-settings", tags=["Notifications"])


def get_notification_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> NotificationSettingsService:
    return NotificationSettingsService(NotificationSettingsRepository(pool), PushSubscriptionRepository(pool))


ServiceDep = Annotated[NotificationSettingsService, Depends(get_notification_service)]


@router.get("", response_model=NotificationSettingsResponse)
async def get_settings(service: ServiceDep, current_user: dict = Depends(security.get_current_user)):
    return await service.get(current_user)


@router.put("", response_model=NotificationSettingsResponse)
async def set_setting(
    body: NotificationSettingUpdate,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.set_cell(current_user, body)
