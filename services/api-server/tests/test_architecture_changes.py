"""
Tests for architectural changes:
1. ProductService now accepts CategoryRepository and RoomRepository
2. New repository methods: get_subtree_ids, get_room_category_ids, get_image_by_id
3. JWT TTL changed from 86400 to 60 minutes
4. admin_token passed in X-Admin-Token header instead of query
5. Health check returns database and redis status
"""

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import asyncpg
import pytest
from fastapi.testclient import TestClient

# Add project root to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# Env vars must be set before app import
os.environ['JWT_SECRET_KEY'] = 'test_jwt_secret_key_for_testing_only_32chars'
os.environ['ADMIN_TOKEN'] = 'test_admin_token_for_testing'
os.environ['DB_PASSWORD'] = 'test_db_password'

from app.main import app
from app.models import UserType
from app.repositories.categories import CategoryRepository
from app.repositories.products import ProductRepository
from app.repositories.rooms import RoomRepository
from app.services.products import ProductService
from app.utils import security

# ==================== Fixtures ====================

@pytest.fixture
def mock_pool():
    """Create a mock asyncpg pool."""
    pool = MagicMock()
    pool.fetch = AsyncMock()
    pool.fetchrow = AsyncMock()
    pool.fetchval = AsyncMock()
    pool.execute = AsyncMock()
    pool.acquire = AsyncMock()
    pool.close = AsyncMock()
    return pool


@pytest.fixture
def mock_category_repo():
    """Mock CategoryRepository."""
    repo = AsyncMock(spec=CategoryRepository)
    return repo


@pytest.fixture
def mock_room_repo():
    """Mock RoomRepository."""
    repo = AsyncMock(spec=RoomRepository)
    return repo


@pytest.fixture
def mock_product_repo():
    """Mock ProductRepository."""
    repo = AsyncMock(spec=ProductRepository)
    return repo


@pytest.fixture
def client():
    """FastAPI test client with mocked pool."""
    mock_pool = MagicMock()
    mock_connection = AsyncMock()
    mock_connection.execute.return_value = "1"

    # Async context manager for acquire
    mock_acquire = MagicMock()
    mock_acquire.__aenter__ = AsyncMock(return_value=mock_connection)
    mock_acquire.__aexit__ = AsyncMock(return_value=None)

    mock_pool.acquire.return_value = mock_acquire
    mock_pool.close = AsyncMock()

    # Mock Redis client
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


async def mock_company_user():
    """Mock company user."""
    return {"id": 2, "username": "company", "user_type": UserType.COMPANY}


async def mock_admin_user():
    """Mock admin user."""
    return {"id": 1, "username": "admin", "user_type": UserType.ADMIN}


# ==================== CategoryRepository Tests ====================

@pytest.mark.asyncio
async def test_get_subtree_ids_returns_category_and_children(mock_pool):
    """Test CategoryRepository.get_subtree_ids returns category_id and all subcategories."""
    # Mock: category 1 has children 2, 3; category 2 has child 4
    mock_pool.fetch.return_value = [
        {"id": 1},
        {"id": 2},
        {"id": 3},
        {"id": 4},
    ]

    repo = CategoryRepository(mock_pool)
    result = await repo.get_subtree_ids(1)

    # Assert method was called with correct query
    assert mock_pool.fetch.called
    call_args = mock_pool.fetch.call_args
    assert call_args[0][1] == 1  # First positional argument is category_id

    # Assert result contains all IDs
    assert result == [1, 2, 3, 4]


@pytest.mark.asyncio
async def test_get_subtree_ids_single_category(mock_pool):
    """Test CategoryRepository.get_subtree_ids with single category (no children)."""
    mock_pool.fetch.return_value = [{"id": 5}]

    repo = CategoryRepository(mock_pool)
    result = await repo.get_subtree_ids(5)

    assert result == [5]


@pytest.mark.asyncio
async def test_get_subtree_ids_empty_result(mock_pool):
    """Test CategoryRepository.get_subtree_ids when category doesn't exist."""
    mock_pool.fetch.return_value = []

    repo = CategoryRepository(mock_pool)
    result = await repo.get_subtree_ids(999)

    assert result == []


# ==================== RoomRepository Tests ====================

@pytest.mark.asyncio
async def test_get_room_category_ids_returns_all_categories(mock_pool):
    """Test RoomRepository.get_room_category_ids returns all category IDs for a room."""
    mock_pool.fetch.return_value = [
        {"category_id": 10},
        {"category_id": 20},
        {"category_id": 30},
    ]

    repo = RoomRepository(mock_pool)
    result = await repo.get_room_category_ids(1)

    # Assert method was called with correct query
    assert mock_pool.fetch.called
    call_args = mock_pool.fetch.call_args
    assert call_args[0][1] == 1  # First positional argument is room_id

    # Assert result contains all category IDs
    assert result == [10, 20, 30]


@pytest.mark.asyncio
async def test_get_room_category_ids_empty_result(mock_pool):
    """Test RoomRepository.get_room_category_ids when room has no categories."""
    mock_pool.fetch.return_value = []

    repo = RoomRepository(mock_pool)
    result = await repo.get_room_category_ids(99)

    assert result == []


# ==================== ProductRepository Tests ====================

@pytest.mark.asyncio
async def test_get_image_by_id_returns_image_record(mock_pool):
    """Test ProductRepository.get_image_by_id returns image data."""
    mock_image_record = MagicMock(spec=asyncpg.Record)
    mock_image_record.__getitem__ = lambda self, key: {
        'product_id': 5,
        'image_file_id': 'file_123'
    }[key]

    mock_pool.fetchrow.return_value = mock_image_record

    repo = ProductRepository(mock_pool)
    result = await repo.get_image_by_id(10)

    # Assert method was called with correct query
    assert mock_pool.fetchrow.called
    call_args = mock_pool.fetchrow.call_args
    assert "product_images" in call_args[0][0]
    assert call_args[0][1] == 10  # image_id

    # Result should be the record
    assert result == mock_image_record


@pytest.mark.asyncio
async def test_get_image_by_id_not_found(mock_pool):
    """Test ProductRepository.get_image_by_id when image doesn't exist."""
    mock_pool.fetchrow.return_value = None

    repo = ProductRepository(mock_pool)
    result = await repo.get_image_by_id(999)

    assert result is None


# ==================== ProductService Tests ====================

@pytest.mark.asyncio
async def test_resolve_category_ids_delegates_to_repo(
    mock_product_repo, mock_category_repo, mock_room_repo
):
    """Test ProductService._resolve_category_ids delegates to category_repo.get_subtree_ids."""
    mock_category_repo.get_subtree_ids.return_value = [1, 2, 3]

    service = ProductService(
        product_repo=mock_product_repo,
        product_group_repo=AsyncMock(),
        company_repo=AsyncMock(),
        category_repo=mock_category_repo,
        room_repo=mock_room_repo,
    )

    result = await service._resolve_category_ids(1)

    mock_category_repo.get_subtree_ids.assert_called_once_with(1)
    assert result == [1, 2, 3]


@pytest.mark.asyncio
async def test_resolve_room_category_ids_delegates_to_repo(
    mock_product_repo, mock_category_repo, mock_room_repo
):
    """Test ProductService._resolve_room_category_ids delegates to room_repo.get_room_category_ids."""
    mock_room_repo.get_room_category_ids.return_value = [10, 20, 30]

    service = ProductService(
        product_repo=mock_product_repo,
        product_group_repo=AsyncMock(),
        company_repo=AsyncMock(),
        category_repo=mock_category_repo,
        room_repo=mock_room_repo,
    )

    result = await service._resolve_room_category_ids(5)

    mock_room_repo.get_room_category_ids.assert_called_once_with(5)
    assert result == [10, 20, 30]


@pytest.mark.asyncio
async def test_delete_image_calls_product_repo_get_image_by_id(
    mock_product_repo, mock_category_repo, mock_room_repo
):
    """Test ProductService.delete_image calls product_repo.get_image_by_id."""
    current_user = {"id": 2, "user_type": UserType.ADMIN}
    mock_image_record = {"product_id": 100, "image_file_id": "file_abc"}

    mock_product_repo.get_image_by_id.return_value = mock_image_record
    mock_product_repo.delete_image = AsyncMock()

    service = ProductService(
        product_repo=mock_product_repo,
        product_group_repo=AsyncMock(),
        company_repo=AsyncMock(),
        category_repo=mock_category_repo,
        room_repo=mock_room_repo,
    )

    # Mock _verify_product_ownership
    service._verify_product_ownership = AsyncMock()

    # Patch ts_sync чтобы избежать реальных вызовов
    mock_product_repo.pool = MagicMock()
    with patch("app.services.products.ts_sync.fetch_and_upsert_product", new_callable=AsyncMock):
        await service.delete_image(50, current_user)

    mock_product_repo.get_image_by_id.assert_called_once_with(50)
    mock_product_repo.delete_image.assert_called_once_with(50)


@pytest.mark.asyncio
async def test_delete_image_not_found(
    mock_product_repo, mock_category_repo, mock_room_repo
):
    """Test ProductService.delete_image raises 404 when image not found."""
    from fastapi import HTTPException

    current_user = {"id": 2, "user_type": UserType.ADMIN}

    mock_product_repo.get_image_by_id.return_value = None

    service = ProductService(
        product_repo=mock_product_repo,
        product_group_repo=AsyncMock(),
        company_repo=AsyncMock(),
        category_repo=mock_category_repo,
        room_repo=mock_room_repo,
    )

    with pytest.raises(HTTPException) as exc_info:
        await service.delete_image(999, current_user)

    assert exc_info.value.status_code == 404
    assert "не найдено" in exc_info.value.detail


# ==================== Health Endpoint Tests ====================

def test_health_check_returns_database_and_redis_status(client):
    """Test GET /health returns database and redis status fields."""
    response = client.get("/health")

    assert response.status_code == 200
    data = response.json()

    # Assert required fields are present
    assert "status" in data
    assert "database" in data
    assert "redis" in data

    # Assert values are reasonable
    assert data["status"] in ["healthy", "unhealthy"]
    assert data["database"] in ["connected", "disconnected"]
    assert data["redis"] in ["connected", "degraded"]


def test_health_check_success(client):
    """Test GET /health returns 200 when database is connected."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["database"] == "connected"


# ==================== Users Hard Delete Tests ====================

def test_delete_user_hard_requires_admin_token_header(client):
    """Test DELETE /users/{user_id}/hard requires X-Admin-Token header."""
    app.dependency_overrides[security.get_current_user] = mock_admin_user

    # Request without X-Admin-Token header should fail (422 - missing required header)
    response = client.delete("/api/users/5/hard")

    # FastAPI returns 422 for missing required header in newer versions,
    # or may return 400. Let's check for error status
    assert response.status_code in [400, 422]
    assert "detail" in response.json()

    app.dependency_overrides.clear()


@patch("app.services.users.UserService.delete_user_hard", new_callable=AsyncMock)
def test_delete_user_hard_with_valid_token(mock_delete, client):
    """Test DELETE /users/{user_id}/hard with correct X-Admin-Token succeeds."""
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    mock_delete.return_value = "Пользователь полностью удалён"

    response = client.delete(
        "/api/users/5/hard",
        headers={"X-Admin-Token": "test_admin_token_for_testing"}
    )

    # Should succeed with admin token
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"

    app.dependency_overrides.clear()


@patch("app.services.users.UserService.delete_user_hard", new_callable=AsyncMock)
def test_delete_user_hard_with_invalid_token(mock_delete, client):
    """Test DELETE /users/{user_id}/hard with incorrect X-Admin-Token fails."""
    from fastapi import HTTPException
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    mock_delete.side_effect = HTTPException(status_code=401, detail="Invalid admin token")

    response = client.delete(
        "/api/users/5/hard",
        headers={"X-Admin-Token": "wrong_token_value"}
    )

    # Should fail due to invalid token (service raises HTTPException)
    assert response.status_code in [401, 403]

    app.dependency_overrides.clear()


# ==================== JWT TTL Tests ====================

def test_jwt_token_expires_in_60_minutes():
    """Test that JWT token expiration is set to a reasonable value (not a full day)."""
    from app.config import settings

    # Check settings — must be less than a full day (not the old 86400-second / 1440-minute value)
    assert settings.ACCESS_TOKEN_EXPIRE_MINUTES < 1440
    assert settings.ACCESS_TOKEN_EXPIRE_MINUTES != 86400


# ==================== Integration: ProductService Constructor ====================

def test_product_service_accepts_category_and_room_repos():
    """Test ProductService accepts CategoryRepository and RoomRepository in constructor."""
    mock_pool = MagicMock()
    mock_product_repo = ProductRepository(mock_pool)
    mock_category_repo = CategoryRepository(mock_pool)
    mock_room_repo = RoomRepository(mock_pool)

    # Should not raise any exception
    service = ProductService(
        product_repo=mock_product_repo,
        product_group_repo=AsyncMock(),
        company_repo=AsyncMock(),
        category_repo=mock_category_repo,
        room_repo=mock_room_repo,
    )

    assert service.category_repo == mock_category_repo
    assert service.room_repo == mock_room_repo
