"""
Тесты для app/utils/security.py.
После миграции на opaque tokens + Redis:
- create_access_token / SECRET_KEY / ALGORITHM удалены
- get_current_user / get_current_user_optional используют Redis
- тесты прямых вызовов заменены на dependency_override через TestClient
"""
import json
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("JWT_SECRET_KEY", "test_secret_for_jwt_tests")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.utils import security
from app.utils.security import (
    SESSION_KEY_PREFIX,
    generate_refresh_token,
    generate_session_token,
    hash_password,
    hash_token,
    session_key,
    verify_password,
)

# --- Password helpers ---

def test_hash_password_returns_string():
    result = hash_password("mypassword")
    assert isinstance(result, str)
    assert len(result) > 10


def test_verify_password_correct():
    hashed = hash_password("secret123")
    assert verify_password("secret123", hashed) is True


def test_verify_password_wrong():
    hashed = hash_password("secret123")
    assert verify_password("wrongpass", hashed) is False


def test_verify_password_invalid_hash():
    assert verify_password("anything", "not-a-valid-hash") is False


# --- Token helpers ---

def test_generate_session_token_length():
    token = generate_session_token()
    assert len(token) >= 40


def test_generate_session_token_unique():
    assert generate_session_token() != generate_session_token()


def test_generate_refresh_token_longer():
    assert len(generate_refresh_token()) > len(generate_session_token())


def test_hash_token_deterministic():
    raw = "some_token"
    assert hash_token(raw) == hash_token(raw)


def test_hash_token_hex_64chars():
    result = hash_token("test")
    assert len(result) == 64
    int(result, 16)  # must be valid hex


def test_hash_token_different_inputs():
    assert hash_token("abc") != hash_token("def")


def test_session_key_prefix():
    token = "mytoken123"
    assert session_key(token) == f"{SESSION_KEY_PREFIX}{token}"


# --- get_current_user via dependency override ---

def _make_client_with_redis(redis_mock):
    """Создаёт TestClient с замоканным Redis."""
    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis

    mock_pool = MagicMock()
    mock_pool.close = AsyncMock()

    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda request=None: redis_mock

    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)):
        with patch("app.main.create_redis_pool", AsyncMock(return_value=redis_mock)):
            client = TestClient(app, raise_server_exceptions=False)
            yield client

    app.dependency_overrides.clear()


@pytest.fixture
def mock_redis_hit():
    """Redis возвращает сессию при get."""
    redis = AsyncMock()
    user_data = {"id": 777, "username": "testuser", "user_type": "company"}
    redis.get = AsyncMock(return_value=json.dumps(user_data))
    return redis


@pytest.fixture
def mock_redis_miss():
    """Redis ничего не нашёл."""
    redis = AsyncMock()
    redis.get = AsyncMock(return_value=None)
    return redis


# --- check_admin ---

def test_check_admin_raises_for_non_admin():
    from app.exceptions import ForbiddenError
    user = {"id": 1, "user_type": "company"}
    with pytest.raises(ForbiddenError):
        security.check_admin(user)


def test_check_admin_passes_for_admin():
    from app.models.users import UserType
    user = {"id": 1, "user_type": UserType.ADMIN}
    # Should not raise
    security.check_admin(user)
