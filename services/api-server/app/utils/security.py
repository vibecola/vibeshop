import asyncio
import hashlib
import json
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyCookie, OAuth2PasswordBearer

from app.exceptions import ForbiddenError
from app.models.users import UserType
from app.utils import request_context

# --- Password Hashing ---

ph = PasswordHasher(
    time_cost=1,
    memory_cost=32768,
    parallelism=2,
)


def hash_password(password: str) -> str:
    return ph.hash(password)


async def hash_password_async(password: str) -> str:
    """Хеширует пароль в пуле потоков, чтобы Argon2 (CPU-bound, ~десятки-сотни мс)
    не блокировал event loop единственного воркера."""
    return await asyncio.to_thread(hash_password, password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return ph.verify(hashed_password, plain_password)
    except (InvalidHashError, VerifyMismatchError):
        return False


async def verify_password_async(plain_password: str, hashed_password: str) -> bool:
    return await asyncio.to_thread(verify_password, plain_password, hashed_password)


# --- Token Helpers ---

def generate_session_token() -> str:
    """Генерирует opaque access token для Redis."""
    return secrets.token_urlsafe(32)


def generate_refresh_token() -> str:
    """Генерирует opaque refresh token для хранения в БД."""
    return secrets.token_urlsafe(64)


def hash_token(raw: str) -> str:
    """SHA-256 хеш токена (hex). Хранить в БД только хеш."""
    return hashlib.sha256(raw.encode()).hexdigest()


# --- Cookie schemes ---

access_cookie_scheme = APIKeyCookie(name="access_token", auto_error=False)
refresh_cookie_scheme = APIKeyCookie(name="refresh_token", auto_error=False)

# OAuth2 scheme для Swagger UI (форма логин/пароль)
swagger_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/swagger", auto_error=False)

# Redis ключ для сессии
SESSION_KEY_PREFIX = "session:"

# Обратный индекс: access-токены одной цепочки ротаций (token family). Нужен
# при обнаружении reuse refresh-токена: сама цепочка отзывается в БД, а
# access-токены её не знают — они непрозрачные и лежат в Redis по одному.
#
# Индекс именно по цепочке, а не по человеку: отзыв обязан снимать украденное
# устройство, а не все, что у человека есть. См. migrations/162.
SESSION_FAMILY_PREFIX = "session_family:"


def session_key(token: str) -> str:
    return f"{SESSION_KEY_PREFIX}{token}"


def session_family_key(family_id) -> str:
    return f"{SESSION_FAMILY_PREFIX}{family_id}"


# --- Dependencies ---

def _resolve_token(
    cookie_token: str | None,
    bearer_token: str | None,
) -> str | None:
    """Cookie приоритетнее, Bearer — fallback (для Swagger UI)."""
    return cookie_token or bearer_token


def _remember_client(request: Request) -> None:
    """Адрес и клиент запроса — в контекст, для журнала действий.

    Именно здесь, а не в middleware: AccessLogMiddleware обёрнут вокруг
    ProxyHeadersMiddleware и до обработчика видит адрес nginx. В зависимости
    прокси-заголовки уже разобраны, и `request.client` — настоящий клиент.
    """
    request_context.set_client(
        request.client.host if request.client else None,
        request.headers.get("user-agent"),
    )


async def get_current_user(
    request: Request,
    cookie_token: str | None = Depends(access_cookie_scheme),
    bearer_token: str | None = Depends(swagger_oauth2_scheme),
) -> dict:
    """
    Проверяет access_token через Redis.
    Принимает токен из cookie (приоритет) или Authorization header (Swagger).
    Возвращает данные пользователя или 401.
    """
    token = _resolve_token(cookie_token, bearer_token)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Не авторизован")

    from app.redis import get_redis
    redis = await get_redis(request)
    raw = await redis.get(session_key(token))

    if raw is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Не авторизован")

    user = json.loads(raw)
    # Кладём в контекст запроса: слои ниже (клиент хранилища, журнал действий)
    # знают, кто инициировал операцию, не получая пользователя параметром.
    request_context.set_actor(user)
    _remember_client(request)
    return user


async def get_current_user_optional(
    request: Request,
    cookie_token: str | None = Depends(access_cookie_scheme),
    bearer_token: str | None = Depends(swagger_oauth2_scheme),
) -> dict | None:
    """
    Проверяет access_token через Redis.
    Принимает токен из cookie (приоритет) или Authorization header (Swagger).
    Возвращает данные пользователя или None (без исключения).
    """
    token = _resolve_token(cookie_token, bearer_token)
    if not token:
        return None

    from app.redis import get_redis
    redis = await get_redis(request)
    raw = await redis.get(session_key(token))

    if raw is None:
        return None

    user = json.loads(raw)
    request_context.set_actor(user)
    _remember_client(request)
    return user


def check_admin(user: dict, action: str = "выполнять это действие"):
    if user.get("user_type") != UserType.ADMIN:
        raise ForbiddenError(f"Только администраторы могут {action}")


# --- Backward-compat stubs (JWT era, kept so existing callers don't crash) ---

def create_access_token(data: dict, expires_delta=None) -> str:
    """
    Stub для обратной совместимости. Генерирует opaque session token.
    Реальная логика хранения сессии в Redis — в SessionService.
    """
    return generate_session_token()


SECRET_KEY: str = ""
ALGORITHM: str = "HS256"

# Старая схема cookie (для обратной совместимости импортов)
oauth2_scheme = APIKeyCookie(name="access_token", auto_error=False)
oauth2_scheme_optional = APIKeyCookie(name="access_token", auto_error=False)
