"""Настройка уведомлений и управление устройством мобильной сессии."""

from datetime import UTC, datetime
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response

from app.clients import notifications
from app.database import get_db_pool
from app.models.app_notifications import (
    DeviceRegistration,
    InstallationCredential,
    InstallationRegistration,
    PreferenceResponse,
    PreferenceUpdate,
)
from app.repositories.oauth_sessions import OAuthSessionRepository
from app.routers.oauth import get_mobile_session, get_mobile_session_optional
from app.services.mobile_notifications import (
    NotificationSession,
    get_active_notification_session,
)
from app.utils.rate_limit import limiter
from generated import notifications_pb2 as pb

router = APIRouter(prefix="/mobile", tags=["Mobile Notifications"])


async def _observe_request() -> datetime:
    return datetime.now(UTC)


async def _get_notification_session(
    observed_at: Annotated[datetime, Depends(_observe_request)],
    session: Annotated[dict, Depends(get_mobile_session)],
    pool: Annotated[asyncpg.Pool, Depends(get_db_pool)],
) -> NotificationSession:
    return await get_active_notification_session(OAuthSessionRepository(pool), session, observed_at)


Session = Annotated[NotificationSession, Depends(_get_notification_session)]


def _preference_data(preference: pb.Preference) -> PreferenceResponse:
    return PreferenceResponse(
        enabled=preference.enabled,
        updated_at=preference.updated_at or None,
        categories=dict(preference.categories),
    )


@router.get("/notifications/preference")
async def get_preference(session: Session) -> PreferenceResponse:
    preference = await notifications.call("GetPreference", pb.Account(account_id=session.account_id))
    return _preference_data(preference)


@router.patch("/notifications/preference")
async def set_preference(data: PreferenceUpdate, session: Session) -> PreferenceResponse:
    updated_at = session.observed_at.isoformat()
    if data.categories:
        preference = await notifications.call(
            "UpdatePreferences",
            pb.UpdatePreferencesRequest(
                account_id=session.account_id,
                enabled=data.enabled,
                updated_at=updated_at,
                categories=data.categories,
            ),
        )
    else:
        preference = await notifications.call(
            "SetPreference",
            pb.SetPreferenceRequest(account_id=session.account_id, enabled=data.enabled, updated_at=updated_at),
        )
    return _preference_data(preference)


@router.put("/notifications/devices", status_code=204)
async def upsert_device(data: DeviceRegistration, session: Session) -> Response:
    await notifications.call(
        "UpsertDevice",
        pb.UpsertDeviceRequest(
            account_id=session.account_id,
            installation_id=session.device_id,
            platform=session.platform,
            environment=data.environment,
            token=data.token,
            os_allowed=data.os_allowed,
            registered_at=session.observed_at.isoformat(),
            login_generation=session.login_generation,
        ),
    )
    return Response(status_code=204)


@router.delete("/notifications/devices", status_code=204)
async def remove_device(session: Session) -> Response:
    await notifications.call(
        "RemoveDevice",
        pb.RemoveDeviceRequest(
            account_id=session.account_id,
            installation_id=session.device_id,
            revoked_at=session.observed_at.isoformat(),
        ),
    )
    return Response(status_code=204)


@router.put(
    "/push/token",
    status_code=201,
    response_model=InstallationCredential,
    responses={
        204: {"description": "Устройство обновлено"},
        409: {
            "description": "Конфликт регистрации",
            "headers": {
                "X-Error-Code": {
                    "schema": {
                        "type": "string",
                        "enum": [
                            "push_token_in_use",
                            "registration_stale",
                            "registration_key_mismatch",
                            "registration_key_confirmed",
                        ],
                    }
                }
            },
        },
    },
)
@limiter.limit("120/minute")
async def register_installation(
    request: Request,
    response: Response,
    observed_at: Annotated[datetime, Depends(_observe_request)],
    session: Annotated[dict | None, Depends(get_mobile_session_optional)],
    pool: Annotated[asyncpg.Pool, Depends(get_db_pool)],
    data: InstallationRegistration | None = None,
    installation_token: Annotated[str, Header(alias="X-Push-Installation-Token", max_length=43)] = "",
) -> InstallationCredential | Response:
    if "authorization" in request.headers and session is None:
        raise HTTPException(401, "Мобильная сессия завершена")
    data = data or InstallationRegistration()
    if not installation_token and (data.provider is None or data.enabled is None):
        raise HTTPException(422, "Для первой регистрации укажите provider и enabled")
    registration_key = ""
    if data.registration_key is not None:
        registration_key = data.registration_key.get_secret_value()
        if installation_token or len(registration_key) != 43:
            raise HTTPException(422, "Ключ регистрации из 43 символов используется только при первой регистрации")
    platform = {"apns": "ios", "fcm": "android"}.get(data.provider, "") if data.provider else ""
    account_id = login_generation = 0
    session_device_id = ""
    if session is not None:
        active = await get_active_notification_session(OAuthSessionRepository(pool), session, observed_at)
        if platform and active.platform != platform:
            raise HTTPException(403, "Платформа не соответствует мобильной сессии")
        account_id, login_generation = active.account_id, active.login_generation
        session_device_id, platform = active.device_id, active.platform
    if data.environment == "sandbox" and platform == "android":
        raise HTTPException(400, "Sandbox доступен только для iOS")
    result = await notifications.call(
        "RegisterInstallation",
        pb.RegisterInstallationRequest(
            session_device_id=session_device_id,
            installation_token=installation_token,
            registration_key=registration_key,
            platform=platform,
            environment=data.environment,
            token=data.token,
            os_allowed=data.enabled,
            consent=data.consent,
            account_id=account_id,
            login_generation=login_generation,
            registered_at=observed_at.isoformat(),
        ),
    )
    if not result.installation_token:
        return Response(status_code=204)
    response.headers["Cache-Control"] = "no-store"
    return InstallationCredential(installation_token=result.installation_token)
