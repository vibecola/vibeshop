import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# Add service directory to sys.path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# Env vars set in conftest.py

from app.main import app
from app.redis import SafeRedis


def _make_mock_redis(ping_result=True):
    mock_redis_client = AsyncMock()
    mock_redis_client.ping = AsyncMock(return_value=ping_result)
    mock_safe_redis = MagicMock(spec=SafeRedis)
    mock_safe_redis._client = mock_redis_client
    mock_safe_redis.aclose = AsyncMock()
    return mock_safe_redis


def _make_healthy_pool():
    mock_pool = MagicMock()
    mock_connection = AsyncMock()
    mock_connection.execute.return_value = "1"

    mock_acquire = MagicMock()
    mock_acquire.__aenter__ = AsyncMock(return_value=mock_connection)
    mock_acquire.__aexit__ = AsyncMock(return_value=None)

    mock_pool.acquire.return_value = mock_acquire
    mock_pool.close = AsyncMock()
    return mock_pool


def _make_unhealthy_pool():
    mock_pool = MagicMock()

    mock_acquire = MagicMock()
    mock_acquire.__aenter__ = AsyncMock(side_effect=Exception("DB Connection Failed"))
    mock_acquire.__aexit__ = AsyncMock(return_value=None)

    mock_pool.acquire.return_value = mock_acquire
    mock_pool.close = AsyncMock()
    return mock_pool


@pytest.fixture
def client_healthy():
    # Inject mocks directly into app.state — no lifespan needed.
    # Using TestClient without context manager skips lifespan and avoids
    # background tasks (cleanup loops) that block event-loop shutdown.
    app.state.pool = _make_healthy_pool()
    app.state.redis = _make_mock_redis(ping_result=True)
    yield TestClient(app)
    # Cleanup app.state so tests don't bleed into each other
    del app.state.pool
    del app.state.redis


@pytest.fixture
def client_unhealthy():
    app.state.pool = _make_unhealthy_pool()
    app.state.redis = _make_mock_redis(ping_result=True)
    yield TestClient(app)
    del app.state.pool
    del app.state.redis

def test_health_check_success(client_healthy):
    response = client_healthy.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["database"] == "connected"

def test_health_check_failure(client_unhealthy):
    response = client_unhealthy.get("/health")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "unhealthy"
    assert data["database"] == "disconnected"
    assert data["database"] == "disconnected"
    # Error detail removed in production for security


def test_health_check_includes_redis_status(client_healthy):
    """Test that health check returns redis status field."""
    response = client_healthy.get("/health")
    assert response.status_code == 200
    data = response.json()

    # Must include redis field
    assert "redis" in data
    # redis can be "connected" or "degraded"
    assert data["redis"] in ["connected", "degraded"]


def test_health_check_includes_database_status(client_healthy):
    """Test that health check returns database status field."""
    response = client_healthy.get("/health")
    assert response.status_code == 200
    data = response.json()

    # Must include database field
    assert "database" in data
    # database can be "connected" or "disconnected"
    assert data["database"] in ["connected", "disconnected"]


def test_health_check_s3_configured(client_healthy):
    """S3-ключ задан — статус configured (без сетевого пинга)."""
    with patch("app.main.app_settings") as mock_settings:
        mock_settings.S3_ACCESS_KEY = "test-access-key"
        response = client_healthy.get("/health")

    assert response.status_code == 200
    data = response.json()
    assert "s3" in data
    assert data["s3"] == "configured"


def test_health_check_s3_unconfigured(client_healthy):
    """S3-ключ не задан — статус unconfigured, HTTP 200 (БД жива)."""
    with patch("app.main.app_settings") as mock_settings:
        mock_settings.S3_ACCESS_KEY = ""
        response = client_healthy.get("/health")

    assert response.status_code == 200
    data = response.json()
    assert "s3" in data
    assert data["s3"] == "unconfigured"
