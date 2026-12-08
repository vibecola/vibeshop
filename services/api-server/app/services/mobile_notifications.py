"""Проверка мобильной сессии для настроек и регистрации пушей."""

from dataclasses import dataclass
from datetime import datetime

from fastapi import HTTPException

from app.repositories.oauth_sessions import OAuthSessionRepository


@dataclass(frozen=True)
class NotificationSession:
    account_id: int
    device_id: str
    platform: str
    observed_at: datetime
    login_generation: int


async def get_active_notification_session(
    sessions: OAuthSessionRepository,
    session: dict,
    observed_at: datetime,
) -> NotificationSession:
    account_id = session.get("oauth_account_id")
    device_id = session.get("device_id")
    platform = session.get("platform")
    refresh_hash = session.get("refresh_token_hash")
    if not (
        isinstance(account_id, int)
        and account_id > 0
        and isinstance(device_id, str)
        and device_id
        and platform in ("ios", "android")
        and isinstance(refresh_hash, str)
        and refresh_hash
    ):
        raise HTTPException(status_code=401, detail="Мобильная сессия завершена")

    login_generation = await sessions.get_active_login_generation(refresh_hash, account_id, device_id)
    if login_generation is None:
        raise HTTPException(status_code=401, detail="Мобильная сессия завершена")

    return NotificationSession(account_id, device_id, platform, observed_at, login_generation)
