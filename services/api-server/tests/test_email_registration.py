"""
Тесты регистрации по email с подтверждением кодом
(POST /api/auth/register/request и /api/auth/register/confirm).

Сервис RegistrationService мокается на уровне методов — здесь проверяется
контракт роутера (валидация, коды ответов, проброс ошибок, установка cookie).
Бизнес-логику Redis/транзакции покрывать интеграционно отдельно.
"""
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

mock_pool = MagicMock()
mock_pool.close = AsyncMock()
mock_connection = AsyncMock()
mock_connection.execute.return_value = "1"
mock_acquire = MagicMock()
mock_acquire.__aenter__ = AsyncMock(return_value=mock_connection)
mock_acquire.__aexit__ = AsyncMock(return_value=None)
mock_pool.acquire.return_value = mock_acquire


async def mock_connect_db():
    return mock_pool


with patch("app.database.connect_db", mock_connect_db):
    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis
    from app.routers.users import get_session_service

mock_redis = MagicMock()
mock_redis.get = AsyncMock(return_value=None)
mock_redis.set = AsyncMock()
mock_redis.delete = AsyncMock()

mock_session_svc = MagicMock()
mock_session_svc.create_session_pair = AsyncMock(return_value=("acc_token_test", "ref_token_test"))


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda request=None: mock_pool
    app.dependency_overrides[get_redis] = lambda request=None: mock_redis
    app.dependency_overrides[get_session_service] = lambda: mock_session_svc

    with patch("app.main.connect_db", mock_connect_db):
        with TestClient(app) as c:
            yield c

    app.dependency_overrides.clear()


VALID_REQUEST = {
    "email": "new.user@example.com",
    "password": "strongpassword123",
    "invite_code": "valid-code",
    "cap_token": "test_cap_token",
}


# --- Шаг 1: request ---

@patch("app.services.registration.RegistrationService.request_registration", new_callable=AsyncMock)
@patch("app.routers.users.verify_captcha", new_callable=AsyncMock)
def test_register_request_success(mock_captcha, mock_request, client):
    """Успешная отправка кода — аккаунт ещё не создан, возвращается TTL."""
    mock_captcha.return_value = None
    mock_request.return_value = 900

    response = client.post("/api/auth/register/request", json=VALID_REQUEST)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert body["expires_in"] == 900
    mock_request.assert_awaited_once_with(
        "new.user@example.com", "strongpassword123", "valid-code", "test_cap_token"
    )


@patch("app.services.registration.RegistrationService.request_registration", new_callable=AsyncMock)
@patch("app.routers.users.verify_captcha", new_callable=AsyncMock)
def test_register_request_email_taken(mock_captcha, mock_request, client):
    """Почта уже используется — 409."""
    mock_captcha.return_value = None
    mock_request.side_effect = HTTPException(
        status_code=409, detail="Эта почта уже используется другим аккаунтом"
    )

    response = client.post("/api/auth/register/request", json=VALID_REQUEST)
    assert response.status_code == 409


@patch("app.services.registration.RegistrationService.request_registration", new_callable=AsyncMock)
@patch("app.routers.users.verify_captcha", new_callable=AsyncMock)
def test_register_request_invite_used(mock_captcha, mock_request, client):
    """Инвайт-код уже использован — 400."""
    mock_captcha.return_value = None
    mock_request.side_effect = HTTPException(
        status_code=400, detail="Инвайт-код уже был использован"
    )

    response = client.post("/api/auth/register/request", json=VALID_REQUEST)
    assert response.status_code == 400


def test_register_request_invalid_email(client):
    """Некорректный email — 422 на валидации, сервис не вызывается."""
    payload = {**VALID_REQUEST, "email": "not-an-email"}
    response = client.post("/api/auth/register/request", json=payload)
    assert response.status_code == 422


def test_register_request_short_password(client):
    """Пароль короче 8 символов — 422."""
    payload = {**VALID_REQUEST, "password": "short"}
    response = client.post("/api/auth/register/request", json=payload)
    assert response.status_code == 422


# --- Шаг 2: confirm ---

@patch("app.services.registration.RegistrationService.confirm_registration", new_callable=AsyncMock)
def test_register_confirm_success(mock_confirm, client):
    """Верный код — создаётся аккаунт, ставится сессия, 201."""
    mock_confirm.return_value = (42, None, "specialist", "designer")

    payload = {"email": "new.user@example.com", "code": "123456"}
    response = client.post("/api/auth/register/confirm", json=payload)

    assert response.status_code == 201
    body = response.json()
    assert body["id"] == 42
    assert body["user_type"] == "specialist"
    assert body["username"] is None
    # выставлены cookie сессии
    assert "access_token" in response.cookies
    mock_session_svc.create_session_pair.assert_awaited()


@patch("app.services.registration.RegistrationService.confirm_registration", new_callable=AsyncMock)
def test_register_confirm_wrong_code(mock_confirm, client):
    """Неверный код — 400."""
    mock_confirm.side_effect = HTTPException(
        status_code=400, detail="Неверный код подтверждения"
    )
    payload = {"email": "new.user@example.com", "code": "000000"}
    response = client.post("/api/auth/register/confirm", json=payload)
    assert response.status_code == 400


@patch("app.services.registration.RegistrationService.confirm_registration", new_callable=AsyncMock)
def test_register_confirm_expired(mock_confirm, client):
    """Запрос не найден / истёк — 400."""
    mock_confirm.side_effect = HTTPException(
        status_code=400, detail="Запрос на регистрацию не найден или истёк"
    )
    payload = {"email": "new.user@example.com", "code": "123456"}
    response = client.post("/api/auth/register/confirm", json=payload)
    assert response.status_code == 400


@patch("app.services.registration.RegistrationService.confirm_registration", new_callable=AsyncMock)
def test_register_confirm_too_many_attempts(mock_confirm, client):
    """Превышено число попыток — 429."""
    mock_confirm.side_effect = HTTPException(
        status_code=429, detail="Превышено число попыток. Запросите код заново"
    )
    payload = {"email": "new.user@example.com", "code": "123456"}
    response = client.post("/api/auth/register/confirm", json=payload)
    assert response.status_code == 429


def test_register_confirm_invalid_code_format(client):
    """Код не из 6 цифр — 422."""
    payload = {"email": "new.user@example.com", "code": "12ab"}
    response = client.post("/api/auth/register/confirm", json=payload)
    assert response.status_code == 422


# --- Шаг 2 из «Добавить аккаунт»: текущий вход откладывается, а не теряется ---

@pytest.fixture
def slots():
    from app.routers.users import get_account_slot_service

    svc = MagicMock()
    svc.park_active = AsyncMock(return_value="parked_refresh")
    app.dependency_overrides[get_account_slot_service] = lambda: svc
    # Лимит регистрации — 3 в минуту на адрес, а файл обращается к ручке чаще.
    app.state.limiter.reset()
    return svc


@patch("app.services.registration.RegistrationService.confirm_registration", new_callable=AsyncMock)
def test_register_confirm_keep_current_parks_active_login(mock_confirm, client, slots):
    """Регистрация второго аккаунта: прежний вход уходит в `account_slots`."""
    mock_confirm.return_value = (42, None, "specialist", "designer")
    client.cookies.set("access_token", "old_access")
    client.cookies.set("refresh_token", "old_refresh")

    response = client.post(
        "/api/auth/register/confirm",
        json={"email": "new.user@example.com", "code": "123456", "keep_current": True},
    )

    assert response.status_code == 201
    slots.park_active.assert_awaited_once_with("old_access", "old_refresh", None)
    assert response.cookies["account_slots"] == "parked_refresh"
    assert response.cookies["access_token"] == "acc_token_test"


@patch("app.services.registration.RegistrationService.confirm_registration", new_callable=AsyncMock)
def test_register_confirm_without_flag_parks_nothing(mock_confirm, client, slots):
    mock_confirm.return_value = (42, None, "specialist", "designer")

    response = client.post(
        "/api/auth/register/confirm", json={"email": "new.user@example.com", "code": "123456"}
    )

    assert response.status_code == 201
    slots.park_active.assert_not_awaited()
    assert "account_slots" not in response.cookies


@patch("app.services.registration.RegistrationService.confirm_registration", new_callable=AsyncMock)
def test_register_confirm_wrong_code_keeps_current_login(mock_confirm, client, slots):
    """Неверный код не должен выбросить человека из аккаунта, в котором он был."""
    mock_confirm.side_effect = HTTPException(status_code=400, detail="Неверный код подтверждения")

    response = client.post(
        "/api/auth/register/confirm",
        json={"email": "new.user@example.com", "code": "000000", "keep_current": True},
    )

    assert response.status_code == 400
    slots.park_active.assert_not_awaited()
    assert "access_token" not in response.cookies


# --- Сервис: капча на первом запросе vs resend ---

def _make_service():
    from app.services.registration import RegistrationService

    invite_repo = MagicMock()
    invite_repo.get_by_token = AsyncMock(return_value={"id": 1, "is_used": False})
    user_repo = MagicMock()
    user_repo.email_exists = AsyncMock(return_value=False)
    redis = MagicMock()
    redis.set = AsyncMock()
    redis.get = AsyncMock(return_value=None)
    redis.set_nx = AsyncMock(return_value=True)   # слот отправки свободен
    redis.ttl = AsyncMock(return_value=0)
    redis.incr = AsyncMock(return_value=1)        # первая попытка ввода кода
    redis.expire = AsyncMock()
    redis.delete = AsyncMock()
    return RegistrationService(invite_repo, user_repo, redis), redis


@pytest.mark.asyncio
@patch("app.services.mail.send_email_confirm", new_callable=AsyncMock)
@patch("app.services.registration.verify_captcha", new_callable=AsyncMock)
async def test_request_first_checks_captcha(mock_captcha, mock_mail):
    """Первичный запрос (нет pending) обязан пройти капчу."""
    service, redis = _make_service()
    redis.get.return_value = None

    ttl = await service.request_registration("a@b.com", "password123", "code", "captok")

    assert ttl == service.TTL_SECONDS
    mock_captcha.assert_awaited_once_with("captok")
    redis.set.assert_awaited_once()


@pytest.mark.asyncio
@patch("app.services.mail.send_email_confirm", new_callable=AsyncMock)
@patch("app.services.registration.verify_captcha", new_callable=AsyncMock)
async def test_request_resend_skips_captcha(mock_captcha, mock_mail):
    """Повторная отправка (pending уже есть) капчу не требует."""
    service, redis = _make_service()
    redis.get.return_value = '{"attempts": 0}'

    await service.request_registration("a@b.com", "password123", "code", None)

    mock_captcha.assert_not_awaited()
    redis.set.assert_awaited_once()


# --- Сервис: антиспам писем и атомарный лимит попыток ---

@pytest.mark.asyncio
@patch("app.services.mail.send_email_confirm", new_callable=AsyncMock)
@patch("app.services.registration.verify_captcha", new_callable=AsyncMock)
async def test_request_claims_send_slot_atomically(mock_captcha, mock_mail):
    """Слот отправки занимается через SET NX — пара ttl+set обходится гонкой."""
    service, redis = _make_service()

    await service.request_registration("a@b.com", "password123", "code", "captok")

    redis.set_nx.assert_awaited_once()
    assert redis.set_nx.await_args.args[0] == "pending_registration:cooldown:a@b.com"
    assert redis.set_nx.await_args.kwargs["ex"] == 60


@pytest.mark.asyncio
@patch("app.services.mail.send_email_confirm", new_callable=AsyncMock)
@patch("app.services.registration.verify_captcha", new_callable=AsyncMock)
async def test_request_throttled_when_slot_taken(mock_captcha, mock_mail):
    """Повтор внутри окна — 429, без Argon2 и без письма."""
    service, redis = _make_service()
    redis.set_nx.return_value = False
    redis.ttl.return_value = 42

    with pytest.raises(HTTPException) as exc:
        await service.request_registration("a@b.com", "password123", "code", "captok")

    assert exc.value.status_code == 429
    assert exc.value.headers["Retry-After"] == "42"
    redis.set.assert_not_awaited()
    mock_mail.assert_not_awaited()


def _pending(code="123456"):
    import json

    from app.utils import security
    return json.dumps({
        "email": "a@b.com", "password_hash": "x",
        "invite_code": "code", "code_hash": security.hash_token(code),
    })


@pytest.mark.asyncio
async def test_confirm_wrong_code_counts_attempt_atomically():
    service, redis = _make_service()
    redis.get.return_value = _pending()

    with pytest.raises(HTTPException) as exc:
        await service.confirm_registration("a@b.com", "000000")

    assert exc.value.status_code == 400
    # INCR отдельного ключа вместо перезаписи JSON
    redis.incr.assert_awaited_once_with("pending_registration:attempts:a@b.com")
    redis.set.assert_not_awaited()


@pytest.mark.asyncio
async def test_confirm_exhausted_attempts_burns_request():
    """Сверх лимита запрос сжигается целиком — даже с верным кодом."""
    service, redis = _make_service()
    redis.get.return_value = _pending()
    redis.incr.return_value = service.MAX_ATTEMPTS + 1

    with pytest.raises(HTTPException) as exc:
        await service.confirm_registration("a@b.com", "123456")

    assert exc.value.status_code == 429
    redis.delete.assert_awaited_once_with(
        "pending_registration:a@b.com", "pending_registration:attempts:a@b.com"
    )


@pytest.mark.asyncio
async def test_confirm_returns_503_when_counter_unavailable():
    """Redis лёг — считать попытки нечем, значит проверять код нельзя."""
    service, redis = _make_service()
    redis.get.return_value = _pending()
    redis.incr.return_value = None

    with pytest.raises(HTTPException) as exc:
        await service.confirm_registration("a@b.com", "123456")

    assert exc.value.status_code == 503
