"""Второй рубеж доступа к разделу «Платежи» админки.

Обычной admin-сессии здесь мало: раздел показывает чужие деньги — балансы,
ФИО, историю пополнений — и запускает опрос банка. Поэтому поверх cookie
админа требуется отдельный короткоживущий токен, который выдаётся в обмен на
пин-код (settings.PAYMENTS_ADMIN_PIN_HASH) и живёт в Redis 30 минут.

Токен передаётся заголовком X-Payments-Token. Он привязан к id админа, который
его получил: увести токен в чужую вкладку и открыть раздел под другой учёткой
не выйдет — сверка id идёт при каждом запросе.
"""
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from app.config import settings
from app.redis import SafeRedis, get_redis
from app.utils import security
from app.utils.admin_auth import AdminUserDep
from app.utils.logging import get_logger

logger = get_logger("utils.payments_admin_auth")

_TOKEN_PREFIX = "payments_admin:"
_ATTEMPTS_PREFIX = "payments_admin_attempts:"


def token_key(token: str) -> str:
    return f"{_TOKEN_PREFIX}{token}"


def attempts_key(admin_id: int | str) -> str:
    return f"{_ATTEMPTS_PREFIX}{admin_id}"


async def issue_token(redis: SafeRedis, admin_id: int) -> tuple[str, int]:
    """Создаёт токен раздела в Redis и возвращает (токен, ttl в секундах)."""
    token = security.generate_session_token()
    ttl = settings.PAYMENTS_ADMIN_TOKEN_TTL_SECONDS
    await redis.set(token_key(token), str(admin_id), ex=ttl)
    return token, ttl


async def revoke_token(redis: SafeRedis, token: str | None) -> None:
    if token:
        await redis.delete(token_key(token))


async def resolve_token(
    redis: SafeRedis, token: str | None, admin_id: int | None
) -> int:
    """Проверяет токен и возвращает оставшийся TTL. Иначе — 403.

    403, а не 401: admin-сессия жива, не хватает именно доступа к разделу.
    401 фронт трактует как «разлогинили» и увёл бы админа на /login вместо
    экрана пин-кода.
    """
    if not token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Раздел «Платежи» заблокирован — введите пин-код",
        )

    owner = await redis.get(token_key(token))
    if owner is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Доступ к разделу истёк — введите пин-код заново",
        )

    # Токен выдан другому админу: чужой доступ не наследуется.
    if admin_id is not None and str(owner) != str(admin_id):
        logger.warning(
            "Токен раздела платежей предъявлен чужим админом | owner=%s user_id=%s",
            owner, admin_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Токен раздела выдан другому администратору",
        )

    ttl = await redis.ttl(token_key(token))
    return max(0, ttl)


async def require_payments_admin(
    request: Request,
    current_user: AdminUserDep,
    x_payments_token: str | None = Header(None, alias="X-Payments-Token"),
) -> dict:
    """Админ + действующий токен раздела.

    Возвращает пользователя, дополненного полями токена — чтобы роутеры могли
    отдать наружу остаток жизни доступа и не ходить в Redis второй раз.
    """
    redis = await get_redis(request)
    ttl = await resolve_token(redis, x_payments_token, current_user.get("id"))
    return {**current_user, "payments_token": x_payments_token, "payments_token_ttl": ttl}


PaymentsAdminDep = Annotated[dict, Depends(require_payments_admin)]
