"""Матрица уведомлений: что показываем аккаунту и что он может переключить."""

from fastapi import HTTPException

from app.config import settings
from app.models.notification_settings import (
    DEFAULT_ENABLED,
    EVENT_TITLES,
    EVENTS_BY_ROLE,
    NotificationEventState,
    NotificationSettingsResponse,
    NotificationSettingUpdate,
)
from app.repositories.notification_settings import NotificationSettingsRepository
from app.repositories.push_subscriptions import PushSubscriptionRepository


class NotificationSettingsService:
    def __init__(self, repo: NotificationSettingsRepository, push_repo: PushSubscriptionRepository):
        self.repo = repo
        self.push_repo = push_repo

    async def get(self, user: dict) -> NotificationSettingsResponse:
        saved = await self.repo.saved_cells(user["id"])
        events = []
        for event in EVENTS_BY_ROLE.get(user["user_type"], ()):
            default = DEFAULT_ENABLED[event]
            events.append(
                NotificationEventState(
                    event=event,
                    title=EVENT_TITLES[event],
                    push=saved.get((event.value, "push"), default),
                    email=saved.get((event.value, "email"), default),
                )
            )
        devices = await self.push_repo.list_for_user(user["id"])
        return NotificationSettingsResponse(
            events=events, devices_count=len(devices), push_available=settings.push_enabled
        )

    async def set_cell(self, user: dict, body: NotificationSettingUpdate) -> NotificationSettingsResponse:
        if body.event not in EVENTS_BY_ROLE.get(user["user_type"], ()):
            raise HTTPException(status_code=422, detail="Это событие недоступно для вашей роли")
        await self.repo.set_cell(user["id"], body.event.value, body.channel.value, body.enabled)
        return await self.get(user)
