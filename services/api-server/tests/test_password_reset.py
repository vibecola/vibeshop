"""
РўРµСЃС‚С‹ РґР»СЏ С„СѓРЅРєС†РёРѕРЅР°Р»Р° СЃР±СЂРѕСЃР° РїР°СЂРѕР»СЏ С‡РµСЂРµР· admin-С‚РѕРєРµРЅ.
"""
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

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
    from app.utils.admin_auth import require_admin


ADMIN_USER = {"id": 1, "username": "admin", "user_type": "admin"}
REGULAR_USER = {"id": 2, "username": "user1", "user_type": "specialist"}

SAMPLE_TOKEN_UUID = str(uuid.uuid4())
NOW = datetime.now(UTC)
TOKEN_ROW = {
    "id": 10,
    "token": uuid.UUID(SAMPLE_TOKEN_UUID),
    "user_id": 2,
    "created_at": NOW,
    "expires_at": NOW + timedelta(hours=24),
    "used_at": None,
    "is_used": False,
}
USER_ROW = {
    "id": 2,
    "username": "user1",
    "password_hash": "hashed_old",
    "user_type": "specialist",
    "is_active": True,
    "deleted_at": None,
}


@pytest.fixture
def client():
    mock_redis = MagicMock()
    mock_redis.get = AsyncMock(return_value=None)
    mock_redis.set = AsyncMock()
    mock_redis.delete = AsyncMock()
    mock_redis.set_nx = AsyncMock(return_value=True)  # слот отправки письма свободен
    mock_redis.ttl = AsyncMock(return_value=0)

    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis

    with patch("app.main.connect_db", mock_connect_db):
        with TestClient(app) as c:
            yield c

    app.dependency_overrides.clear()


# ─── Admin: СЃРѕР·РґР°РЅРёРµ С‚РѕРєРµРЅР° ───────────────────────────────────────────────────

@patch("app.repositories.users.UserRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.password_reset.PasswordResetRepository.get_pending_token_for_user", new_callable=AsyncMock)
@patch("app.repositories.password_reset.PasswordResetRepository.create_token", new_callable=AsyncMock)
def test_admin_create_token_success(mock_create, mock_get_pending, mock_get_user, client):
    mock_get_user.return_value = USER_ROW
    mock_get_pending.return_value = None
    mock_create.return_value = {
        "token": uuid.UUID(SAMPLE_TOKEN_UUID),
        "user_id": 2,
        "created_at": NOW,
        "expires_at": NOW + timedelta(hours=24),
        "is_used": False,
    }

    app.dependency_overrides[require_admin] = lambda: ADMIN_USER
    resp = client.post("/api/admin/users/2/password-reset-token")
    app.dependency_overrides.pop(require_admin, None)

    assert resp.status_code == 200
    body = resp.json()
    assert "token" in body
    assert body["user_id"] == 2


def test_admin_create_token_forbidden_for_non_admin(client):
    app.dependency_overrides[require_admin] = lambda: REGULAR_USER
    resp = client.post("/api/admin/users/2/password-reset-token")
    app.dependency_overrides.pop(require_admin, None)

    assert resp.status_code == 403


@patch("app.repositories.users.UserRepository.get_by_id", new_callable=AsyncMock)
def test_admin_create_token_user_not_found(mock_get_user, client):
    from app.exceptions import UserNotFound
    mock_get_user.side_effect = UserNotFound("РџРѕР»СЊР·РѕРІР°С‚РµР»СЊ РЅРµ РЅР°Р№РґРµРЅ")

    app.dependency_overrides[require_admin] = lambda: ADMIN_USER
    resp = client.post("/api/admin/users/999/password-reset-token")
    app.dependency_overrides.pop(require_admin, None)

    assert resp.status_code == 404


# ─── User: СЃР±СЂРѕСЃ РїР°СЂРѕР»СЏ ────────────────────────────────────────────────────────

@patch("app.repositories.users.UserRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.users.UserRepository.update_password", new_callable=AsyncMock)
@patch("app.repositories.password_reset.PasswordResetRepository.get_by_token", new_callable=AsyncMock)
@patch("app.repositories.password_reset.PasswordResetRepository.mark_used", new_callable=AsyncMock)
@patch("app.utils.security.verify_password_async", new_callable=AsyncMock)
def test_reset_password_success(
    mock_verify, mock_mark_used, mock_get_token, mock_update_pwd, mock_get_user, client
):
    mock_get_token.return_value = TOKEN_ROW
    mock_get_user.return_value = USER_ROW
    mock_verify.return_value = True
    mock_update_pwd.return_value = None
    mock_mark_used.return_value = None

    resp = client.post("/api/auth/reset-password", json={
        "token": SAMPLE_TOKEN_UUID,
        "new_password": "NewPass456!",
        "confirm_new_password": "NewPass456!",
    })

    assert resp.status_code == 200
    assert resp.json()["status"] == "success"


@patch("app.repositories.password_reset.PasswordResetRepository.get_by_token", new_callable=AsyncMock)
def test_reset_password_token_not_found(mock_get_token, client):
    mock_get_token.return_value = None

    resp = client.post("/api/auth/reset-password", json={
        "token": str(uuid.uuid4()),
        "new_password": "NewPass456!",
        "confirm_new_password": "NewPass456!",
    })

    assert resp.status_code == 404


@patch("app.repositories.password_reset.PasswordResetRepository.get_by_token", new_callable=AsyncMock)
def test_reset_password_token_already_used(mock_get_token, client):
    used_row = {**TOKEN_ROW, "is_used": True}
    mock_get_token.return_value = used_row

    resp = client.post("/api/auth/reset-password", json={
        "token": SAMPLE_TOKEN_UUID,
        "new_password": "NewPass456!",
        "confirm_new_password": "NewPass456!",
    })

    assert resp.status_code == 400
    assert "использован" in resp.json()["detail"]


@patch("app.repositories.password_reset.PasswordResetRepository.get_by_token", new_callable=AsyncMock)
def test_reset_password_token_expired(mock_get_token, client):
    expired_row = {
        **TOKEN_ROW,
        "expires_at": NOW - timedelta(hours=1),
    }
    mock_get_token.return_value = expired_row

    resp = client.post("/api/auth/reset-password", json={
        "token": SAMPLE_TOKEN_UUID,
        "new_password": "NewPass456!",
        "confirm_new_password": "NewPass456!",
    })

    assert resp.status_code == 400
    assert "истёк" in resp.json()["detail"]


def test_reset_password_passwords_dont_match(client):
    resp = client.post("/api/auth/reset-password", json={
        "token": SAMPLE_TOKEN_UUID,
        "new_password": "NewPass456!",
        "confirm_new_password": "DifferentPass!",
    })

    assert resp.status_code == 400
    assert "совпадают" in resp.json()["detail"]


@patch("app.repositories.users.UserRepository.update_password", new_callable=AsyncMock)
@patch("app.repositories.password_reset.PasswordResetRepository.get_by_token", new_callable=AsyncMock)
@patch("app.repositories.password_reset.PasswordResetRepository.mark_used", new_callable=AsyncMock)
def test_reset_password_does_not_require_old_password(mock_mark_used, mock_get_token, mock_update_pwd, client):
    mock_get_token.return_value = TOKEN_ROW
    mock_update_pwd.return_value = None
    mock_mark_used.return_value = None

    resp = client.post("/api/auth/reset-password", json={
        "token": SAMPLE_TOKEN_UUID,
        "new_password": "NewPass456!",
        "confirm_new_password": "NewPass456!",
    })

    assert resp.status_code == 200
    assert resp.json()["status"] == "success"


# ─── User: публичный запрос ссылки восстановления (forgot-password) ──────────

USER_ROW_WITH_EMAIL = {**USER_ROW, "email": "user1@example.com"}


@patch("app.services.password_reset.verify_captcha", new_callable=AsyncMock)
@patch("app.services.mail.send_password_reset", new_callable=AsyncMock)
@patch("app.repositories.users.UserRepository.get_by_username_or_email", new_callable=AsyncMock)
@patch("app.repositories.password_reset.PasswordResetRepository.get_pending_token_for_user", new_callable=AsyncMock)
@patch("app.repositories.password_reset.PasswordResetRepository.create_token", new_callable=AsyncMock)
def test_forgot_password_sends_link_for_existing_user(
    mock_create, mock_get_pending, mock_get_user, mock_send, mock_captcha, client
):
    mock_get_user.return_value = USER_ROW_WITH_EMAIL
    mock_get_pending.return_value = None
    mock_create.return_value = {"token": uuid.UUID(SAMPLE_TOKEN_UUID), "user_id": 2}

    resp = client.post("/api/auth/forgot-password", json={
        "email": "user1@example.com",
        "cap_token": "tok",
    })

    assert resp.status_code == 200
    assert resp.json()["status"] == "success"
    mock_create.assert_awaited_once()
    mock_send.assert_awaited_once()


@patch("app.services.password_reset.verify_captcha", new_callable=AsyncMock)
@patch("app.services.mail.send_password_reset", new_callable=AsyncMock)
@patch("app.repositories.users.UserRepository.get_by_username_or_email", new_callable=AsyncMock)
@patch("app.repositories.password_reset.PasswordResetRepository.create_token", new_callable=AsyncMock)
def test_forgot_password_silent_for_unknown_email(
    mock_create, mock_get_user, mock_send, mock_captcha, client
):
    mock_get_user.return_value = None

    resp = client.post("/api/auth/forgot-password", json={
        "email": "nobody@example.com",
        "cap_token": "tok",
    })

    # Тот же ответ, что и для существующего адреса — без enumeration.
    assert resp.status_code == 200
    assert resp.json()["status"] == "success"
    mock_create.assert_not_awaited()
    mock_send.assert_not_awaited()


@patch("app.services.password_reset.verify_captcha", new_callable=AsyncMock)
@patch("app.services.mail.send_password_reset", new_callable=AsyncMock)
@patch("app.repositories.users.UserRepository.get_by_username_or_email", new_callable=AsyncMock)
def test_forgot_password_throttled_silently(mock_get_user, mock_send, mock_captcha, client):
    """Повтор внутри окна: письмо не уходит, но ответ прежний — 429 выдал бы,
    что адрес зарегистрирован, ради чего ручка и молчит про existence."""
    app.dependency_overrides[get_redis]().set_nx.return_value = False

    resp = client.post("/api/auth/forgot-password", json={
        "email": "user1@example.com",
        "cap_token": "tok",
    })

    assert resp.status_code == 200
    assert resp.json()["status"] == "success"
    mock_send.assert_not_awaited()
    mock_get_user.assert_not_awaited()  # до БД дело не доходит


@patch("app.services.password_reset.verify_captcha", new_callable=AsyncMock)
def test_forgot_password_rejects_invalid_email(mock_captcha, client):
    resp = client.post("/api/auth/forgot-password", json={
        "email": "not-an-email",
        "cap_token": "tok",
    })

    assert resp.status_code == 422


# --- Единообразие ответа: код, тело и время не зависят от того, найден ли адрес ---

@pytest.fixture(autouse=True)
def _forgot_password_env():
    """Пол в 0.35 с честен на проде, но умножается на число тестов в файле.

    Плюс снимаем IP-лимит: все запросы файла идут с одного testclient, пятый
    подряд ловил бы 429 и ронял тесты по порядку их выполнения, а не по сути.
    """
    from app.config import settings
    from app.utils.rate_limit import limiter

    was_enabled = limiter.enabled
    limiter.enabled = False
    try:
        with patch.object(settings, "PASSWORD_RESET_MIN_DURATION_SECONDS", 0.05):
            yield
    finally:
        limiter.enabled = was_enabled


@patch("app.services.password_reset.verify_captcha", new_callable=AsyncMock)
@patch("app.services.mail.send_password_reset", new_callable=AsyncMock)
@patch("app.repositories.users.UserRepository.get_by_username_or_email", new_callable=AsyncMock)
@patch(
    "app.repositories.password_reset.PasswordResetRepository.get_pending_token_for_user",
    new_callable=AsyncMock,
)
@patch(
    "app.repositories.password_reset.PasswordResetRepository.create_token",
    new_callable=AsyncMock,
)
def test_forgot_password_response_identical_for_known_and_unknown(
    mock_create, mock_get_pending, mock_get_user, mock_send, mock_captcha, client
):
    """Тело ответа обязано совпадать побайтово: любая разница в тексте — тот же
    enumeration, что и разница в HTTP-коде."""
    mock_get_pending.return_value = None
    mock_create.return_value = {"token": uuid.UUID(SAMPLE_TOKEN_UUID), "user_id": 2}

    mock_get_user.return_value = USER_ROW_WITH_EMAIL
    known = client.post("/api/auth/forgot-password", json={
        "email": "user1@example.com", "cap_token": "tok",
    })

    app.dependency_overrides[get_redis]().set_nx.return_value = True
    mock_get_user.return_value = None
    unknown = client.post("/api/auth/forgot-password", json={
        "email": "nobody@example.com", "cap_token": "tok",
    })

    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()


@patch("app.services.password_reset.verify_captcha", new_callable=AsyncMock)
@patch("app.services.mail.send_password_reset", new_callable=AsyncMock)
@patch("app.repositories.users.UserRepository.get_by_username_or_email", new_callable=AsyncMock)
def test_forgot_password_holds_timing_floor_on_early_exit(
    mock_get_user, mock_send, mock_captcha, client
):
    """Самая короткая ветка (неизвестный адрес) всё равно тянется до пола —
    иначе время ответа выдаёт, зарегистрирован адрес или нет."""
    import time

    mock_get_user.return_value = None

    started = time.perf_counter()
    resp = client.post("/api/auth/forgot-password", json={
        "email": "nobody@example.com", "cap_token": "tok",
    })
    elapsed = time.perf_counter() - started

    assert resp.status_code == 200
    assert elapsed >= 0.05
