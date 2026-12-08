"""
OAuth endpoints for the mobile application.

The mobile client stores only our access_token/refresh_token pair and talks to
the API through Authorization: Bearer.
"""
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.database import get_db_pool
from app.models.oauth import (
    EmailLoginInitResponse,
    EmailLoginRequest,
    EmailLoginVerifyRequest,
    MobileAccountDeletionResponse,
    MobileUserInfo,
    OAuthLoginResponse,
    OAuthRefreshRequest,
    OAuthRefreshResponse,
    VKAuthRequest,
)
from app.redis import get_redis
from app.repositories.oauth_identities import OAuthIdentityRepository
from app.repositories.oauth_sessions import OAuthSessionRepository
from app.services import app_activity
from app.services.oauth import OAuthService
from app.utils.hmac_auth import verify_hmac_signature
from app.utils.logging import get_logger
from app.utils.rate_limit import RATE_LIMIT_AUTH, limiter

logger = get_logger("routers.oauth")

router = APIRouter(tags=["OAuth (Mobile)"])
_bearer = HTTPBearer(auto_error=False)
_SUPPORTED_PROVIDERS = {"vk", "yandex"}


def get_oauth_service(
    request: Request,
    pool: asyncpg.Pool = Depends(get_db_pool),
    redis=Depends(get_redis),
) -> OAuthService:
    return OAuthService(
        vk_client_ios=request.app.state.vk_client_ios,
        vk_client_android=request.app.state.vk_client_android,
        yandex_client=request.app.state.yandex_client,
        oauth_repo=OAuthIdentityRepository(pool),
        oauth_session_repo=OAuthSessionRepository(pool),
        redis=redis,
    )


OAuthServiceDep = Annotated[OAuthService, Depends(get_oauth_service)]


async def get_mobile_user(
    request: Request,
    service: OAuthServiceDep,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict:
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    user = await service.get_current_mobile_user(credentials.credentials)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    # Аккаунт запоминается для middleware присутствия (services/app_activity):
    # оно видит только заголовки, а «вошёл ли человек» знает лишь эта зависимость.
    app_activity.remember_account(request, user.get("oauth_account_id"))
    return user


async def get_mobile_session(
    request: Request,
    service: OAuthServiceDep,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict:
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    session = await service.get_current_mobile_session(credentials.credentials)
    if not session:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    app_activity.remember_account(request, session.get("oauth_account_id"))
    return session


async def get_mobile_session_optional(
    request: Request,
    service: OAuthServiceDep,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict | None:
    """То же, что get_mobile_session, но без 401 — для публичных ручек.

    Нужна там, где авторизация меняет вес события, а не право его совершить:
    приём аналитики принимает и анонимов, просто их просмотры не двигают ленту.
    Протухший токен здесь тоже не ошибка — это фоновая отправка накопленных
    событий, и требовать от неё свежей сессии значило бы терять статистику.
    """
    if not credentials:
        return None
    session = await service.get_current_mobile_session(credentials.credentials) or None
    if session:
        app_activity.remember_account(request, session.get("oauth_account_id"))
    return session


@router.post("/auth/refresh", response_model=OAuthRefreshResponse)
@limiter.limit("30/minute")
async def refresh_mobile_tokens(
    request: Request,
    body: OAuthRefreshRequest,
    service: OAuthServiceDep,
):
    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    result = await service.refresh_mobile_tokens(
        refresh_token=body.refresh_token,
        ip=ip,
        user_agent=user_agent,
    )
    return OAuthRefreshResponse(
        access_token=result["access_token"],
        refresh_token=result["refresh_token"],
    )


@router.get("/auth/me", response_model=MobileUserInfo)
async def auth_me(current_user: dict = Depends(get_mobile_user)):
    return MobileUserInfo(**current_user)


@router.post("/auth/logout")
async def logout_mobile(
    service: OAuthServiceDep,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
):
    if credentials:
        await service.logout(access_token=credentials.credentials)
    return {"status": "success", "message": "Logged out"}


@router.delete(
    "/auth/me",
    response_model=MobileAccountDeletionResponse,
    summary="Удаление аккаунта мобильного пользователя",
    description=(
        "Удаляет аккаунт текущего пользователя (soft delete). Аккаунт сразу "
        "отключается: все сессии завершаются, токены провайдера отзываются.\n\n"
        "Перс. данные хранятся ещё 30 дней — в этот срок повторный вход тем же "
        "способом (VK/Yandex/логин+пароль) восстанавливает аккаунт. По истечении "
        "грейс-периода данные обезличиваются без возможности восстановления.\n\n"
        "Заказы и платежи сохраняются в обезличенном виде (требование учёта)."
    ),
)
async def delete_mobile_account(
    service: OAuthServiceDep,
    session: dict = Depends(get_mobile_session),
):
    deleted_at = await service.delete_mobile_account(session["oauth_account_id"])
    return MobileAccountDeletionResponse(deleted_at=deleted_at.isoformat())



@router.post(
    "/auth/email",
    response_model=EmailLoginInitResponse,
    summary="Инициировать вход по email-коду",
    description=(
        "Принимает email и отправляет письмо с 6-значным кодом для входа. "
        "Возвращает `session_id`, которым клиент подтверждает код "
        "(`POST /auth/email/verify`). Аккаунт создаётся только после подтверждения."
    ),
)
@limiter.limit(RATE_LIMIT_AUTH)
async def request_email_login(
    request: Request,
    body: EmailLoginRequest,
    service: OAuthServiceDep,
    _: None = Depends(verify_hmac_signature),
):
    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    result = await service.request_email_login(
        email=body.email,
        device_id=body.device_id,
        platform=body.platform,
        ip=ip,
        user_agent=user_agent,
    )
    return EmailLoginInitResponse(**result)


@router.post(
    "/auth/email/verify",
    response_model=OAuthLoginResponse,
    summary="Подтвердить код входа по email",
    description=(
        "Принимает `session_id` из инициации и код из письма. При совпадении "
        "сразу возвращает пару токенов и данные пользователя. `400` при "
        "неверном коде, `404` если запрос не найден/истёк, `429` при "
        "превышении числа попыток, `503` если счётчик попыток недоступен "
        "(код не проверяется без работающего лимита) — клиенту стоит "
        "повторить запрос."
    ),
)
@limiter.limit(RATE_LIMIT_AUTH)
async def verify_email_login(
    request: Request,
    body: EmailLoginVerifyRequest,
    service: OAuthServiceDep,
    _: None = Depends(verify_hmac_signature),
):
    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    result = await service.verify_email_code(
        session_id=body.session_id, code=body.code, ip=ip, user_agent=user_agent,
    )
    return OAuthLoginResponse(
        access_token=result["access_token"],
        refresh_token=result["refresh_token"],
        user=MobileUserInfo(**result["user"]),
        is_new=result["is_new"],
    )


@router.post("/auth/{provider}", response_model=OAuthLoginResponse)
@limiter.limit(RATE_LIMIT_AUTH)
async def login_by_provider(
    request: Request,
    provider: str,
    body: VKAuthRequest,
    service: OAuthServiceDep,
):
    if provider not in _SUPPORTED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail=f"OAuth provider '{provider}' is not supported yet.",
        )

    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    login_method = service.login_vk if provider == "vk" else service.login_yandex
    result = await login_method(
        code=body.code,
        code_verifier=body.code_verifier,
        device_id=body.device_id,
        redirect_uri=body.redirect_uri,
        state=body.state,
        platform=body.platform,
        ip=ip,
        user_agent=user_agent,
    )

    return OAuthLoginResponse(
        access_token=result["access_token"],
        refresh_token=result["refresh_token"],
        user=MobileUserInfo(**result["user"]),
        is_new=result["is_new"],
    )
