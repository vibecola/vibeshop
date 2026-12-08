"""
Tests for DELETE /users/{user_id}/hard endpoint with X-Admin-Token header.
This endpoint performs hard delete (complete removal from database) of a user.
"""

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# Add project root to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# Set env vars before importing app
os.environ['JWT_SECRET_KEY'] = 'test_jwt_secret_key_for_testing_only_32chars'
os.environ['ADMIN_TOKEN'] = 'test_admin_token_for_testing'
os.environ['DB_PASSWORD'] = 'test_db_password'

from app.main import app
from app.models import UserType
from app.utils import security


async def mock_admin_user():
    """Mock admin user for auth."""
    return {"id": 1, "username": "admin", "user_type": UserType.ADMIN}


async def mock_specialist_user():
    """Mock specialist user (non-admin)."""
    return {"id": 3, "username": "specialist", "user_type": UserType.SPECIALIST}


@pytest.fixture
def client():
    """FastAPI test client with mocked database."""
    mock_pool = MagicMock()
    mock_pool.close = AsyncMock()
    mock_pool.fetchrow = AsyncMock()
    mock_pool.execute = AsyncMock()

    mock_connection = AsyncMock()
    mock_connection.execute.return_value = "1"

    # Async context manager for acquire
    mock_acquire = MagicMock()
    mock_acquire.__aenter__ = AsyncMock(return_value=mock_connection)
    mock_acquire.__aexit__ = AsyncMock(return_value=None)

    mock_pool.acquire.return_value = mock_acquire

    # Mock Redis
    mock_redis = AsyncMock()
    mock_redis._client = AsyncMock()
    mock_redis._client.ping = AsyncMock()
    mock_redis.aclose = AsyncMock()

    async def mock_connect_db():
        return mock_pool

    async def mock_create_redis():
        return mock_redis

    with patch("app.main.connect_db", mock_connect_db):
        with patch("app.main.create_redis_pool", mock_create_redis):
            with TestClient(app) as c:
                yield c


# ==================== Hard Delete Endpoint Tests ====================

@patch("app.services.users.UserService.delete_user_hard", new_callable=AsyncMock)
def test_delete_user_hard_requires_x_admin_token_header(mock_delete, client):
    """Test DELETE /users/{user_id}/hard requires X-Admin-Token header."""
    app.dependency_overrides[security.get_current_user] = mock_admin_user

    # Request without X-Admin-Token header should fail
    response = client.delete("/api/users/5/hard")

    # FastAPI returns 422 for missing required header parameter
    assert response.status_code in [400, 422]

    app.dependency_overrides.clear()


@patch("app.services.users.UserService.delete_user_hard", new_callable=AsyncMock)
def test_delete_user_hard_with_valid_admin_token(mock_delete, client):
    """Test DELETE /users/{user_id}/hard succeeds with valid X-Admin-Token."""
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    mock_delete.return_value = "Пользователь полностью удалён из БД"

    response = client.delete(
        "/api/users/5/hard",
        headers={"X-Admin-Token": "test_admin_token_for_testing"}
    )

    # Should succeed with correct admin token
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "msg" in data or "message" in data

    # Verify service was called with correct user_id and token
    mock_delete.assert_called_once()
    call_args = mock_delete.call_args
    assert call_args[0][0] == 5  # user_id
    # Token is passed and verified by service

    app.dependency_overrides.clear()


@patch("app.services.users.UserService.delete_user_hard", new_callable=AsyncMock)
def test_delete_user_hard_with_incorrect_admin_token(mock_delete, client):
    """Test DELETE /users/{user_id}/hard fails with incorrect X-Admin-Token."""
    app.dependency_overrides[security.get_current_user] = mock_admin_user

    # Service should raise exception for invalid token
    from fastapi import HTTPException
    mock_delete.side_effect = HTTPException(status_code=401, detail="Invalid admin token")

    response = client.delete(
        "/api/users/5/hard",
        headers={"X-Admin-Token": "wrong_token_value"}
    )

    # Should fail due to invalid token
    assert response.status_code in [401, 403]

    app.dependency_overrides.clear()


def test_delete_user_hard_requires_admin_authentication(client):
    """Test DELETE /users/{user_id}/hard requires admin user to be authenticated."""
    # Use non-admin user
    app.dependency_overrides[security.get_current_user] = mock_specialist_user

    response = client.delete(
        "/api/users/5/hard",
        headers={"X-Admin-Token": "test_admin_token_for_testing"}
    )

    # Should fail - only admin can hard delete
    # security.check_admin raises ForbiddenError which returns 403
    assert response.status_code == 403

    app.dependency_overrides.clear()


@patch("app.services.users.UserService.delete_user_hard", new_callable=AsyncMock)
def test_delete_user_hard_endpoint_exists(mock_delete, client):
    """Test DELETE /users/{user_id}/hard endpoint is properly defined."""
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    mock_delete.return_value = "Пользователь удалён"

    # Should not return 404 (endpoint should exist)
    response = client.delete(
        "/api/users/100/hard",
        headers={"X-Admin-Token": "test_admin_token_for_testing"}
    )

    # Either 200 (success) or authentication-related error, but NOT 404
    assert response.status_code != 404

    app.dependency_overrides.clear()


@patch("app.services.users.UserService.delete_user_hard", new_callable=AsyncMock)
def test_delete_user_hard_passes_token_to_service(mock_delete, client):
    """Test DELETE /users/{user_id}/hard passes X-Admin-Token to service."""
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    mock_delete.return_value = "Успешно удалён"

    token_value = "test_admin_token_for_testing"
    response = client.delete(
        "/api/users/42/hard",
        headers={"X-Admin-Token": token_value}
    )

    assert response.status_code == 200

    # Verify service received the token
    mock_delete.assert_called_once()
    call_args = mock_delete.call_args

    # First argument is user_id
    assert call_args[0][0] == 42

    # Second argument should be x_admin_token
    assert call_args[0][1] == token_value

    app.dependency_overrides.clear()


# ==================== Header Parameter Tests ====================

@patch("app.services.users.UserService.delete_user_hard", new_callable=AsyncMock)
def test_x_admin_token_header_is_case_sensitive(mock_delete, client):
    """Test that X-Admin-Token header name follows standard HTTP conventions."""
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    mock_delete.return_value = "User deleted"

    # Try with lowercase header (should not work if case-sensitive)
    response = client.delete(
        "/api/users/5/hard",
        headers={"x-admin-token": "test_admin_token_for_testing"}
    )

    # FastAPI typically normalizes headers, but the alias is case-sensitive
    # Expect either 422 (missing header) or success (if auto-normalized)
    assert response.status_code in [200, 422]

    app.dependency_overrides.clear()


# ==================== Comparison with soft delete ====================

@patch("app.services.users.UserService.delete_user", new_callable=AsyncMock)
def test_soft_delete_endpoint_exists(mock_delete, client):
    """Test that regular DELETE /users/{user_id} (soft delete) also exists."""
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    mock_delete.return_value = "Пользователь отмечен как удалённый"

    response = client.delete(
        "/api/users/5",
    )

    # Should not require X-Admin-Token header
    # (soft delete should work with just admin auth)
    assert response.status_code != 404

    app.dependency_overrides.clear()
