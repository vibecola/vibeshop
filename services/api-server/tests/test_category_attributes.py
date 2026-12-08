import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# Setup paths
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# Set env vars
os.environ['JWT_SECRET_KEY'] = 'test_jwt_secret_key_for_testing_only_32chars'
os.environ['ADMIN_TOKEN'] = 'test_admin_token_for_testing'

from app.database import get_db_pool
from app.main import app
from app.models import UserType
from app.redis import get_redis
from app.repositories.categories import CategoryRepository
from app.services.categories import CategoryService
from app.utils import security

# --- Fixtures ---
mock_pool = MagicMock()
mock_pool.close = AsyncMock()

async def mock_connect_db():
    return mock_pool

mock_redis = AsyncMock()
mock_redis.get = AsyncMock(return_value=None)
mock_redis.set = AsyncMock()
mock_redis.delete = AsyncMock()
mock_redis.smembers = AsyncMock(return_value=set())
mock_redis.srem = AsyncMock()
mock_redis.sadd = AsyncMock()
mock_redis.close = AsyncMock()

mock_redis.pipeline = AsyncMock(return_value=None)

@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    with patch("app.main.connect_db", mock_connect_db):
        with patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)):
             with TestClient(app) as c:
                yield c
    app.dependency_overrides.clear()

async def mock_admin_user():
    return {"id": 1, "username": "admin", "user_type": UserType.ADMIN}

async def mock_user_user():
    return {"id": 2, "username": "user", "user_type": UserType.SPECIALIST}

# --- Tests ---

@patch("app.services.categories.CategoryService.add_attribute", new_callable=AsyncMock)
def test_add_attribute_to_category_admin(mock_add, client):
    """Admin can link attribute to category"""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user
    
    response = client.post("/api/categories/1/attributes/10?sort_order=5")
    
    assert response.status_code == 201
    assert response.json()["status"] == "success"
    mock_add.assert_awaited_once_with(1, 10, 5)

def test_add_attribute_to_category_forbidden(client):
    """Non-admin cannot link attribute"""
    app.dependency_overrides[security.get_current_user_optional] = mock_user_user
    response = client.post("/api/categories/1/attributes/10")
    assert response.status_code == 403

@patch("app.services.categories.CategoryService.remove_attribute", new_callable=AsyncMock)
def test_remove_attribute_from_category_admin(mock_remove, client):
    """Admin can unlink attribute from category"""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user
    
    response = client.delete("/api/categories/1/attributes/10")
    
    assert response.status_code == 204
    mock_remove.assert_awaited_once_with(1, 10)

def test_remove_attribute_from_category_forbidden(client):
    """Non-admin cannot unlink attribute"""
    app.dependency_overrides[security.get_current_user_optional] = mock_user_user
    response = client.delete("/api/categories/1/attributes/10")
    assert response.status_code == 403

@patch("app.services.categories.CategoryService.update_attribute_sorting", new_callable=AsyncMock)
def test_update_attribute_sorting_admin(mock_update, client):
    """Admin can update attribute sort order"""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user
    
    response = client.patch("/api/categories/1/attributes/10", json={"sort_order": 99})
    
    assert response.status_code == 200
    assert response.json()["status"] == "success"
    mock_update.assert_awaited_once_with(1, 10, 99)

def test_update_attribute_sorting_forbidden(client):
    """Non-admin cannot update sort order"""
    app.dependency_overrides[security.get_current_user_optional] = mock_user_user
    response = client.patch("/api/categories/1/attributes/10", json={"sort_order": 99})
    assert response.status_code == 403

@patch("app.services.categories.CategoryService.update_attribute_sorting", new_callable=AsyncMock)
def test_update_attribute_values_not_found(mock_update, client):
    """Update returns 404 if link not found"""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user
    mock_update.return_value = False # Service returns False if not found
    
    response = client.patch("/api/categories/1/attributes/999", json={"sort_order": 5})
    
    assert response.status_code == 404
    assert response.json()["detail"] == "Связь категории и атрибута не найдена"

# --- Cache Invalidation Integration Test (Service Layer) ---
# Testing if Service calls cache invalidation


@pytest.mark.asyncio
async def test_service_invalidates_cache_on_add_attribute():
    repo = MagicMock(spec=CategoryRepository)
    repo.add_attribute = AsyncMock()
    
    # Mock redis instance 
    redis = AsyncMock()
    redis.smembers = AsyncMock(return_value=[b'filter_key:1'])
    redis.delete = AsyncMock()

    service = CategoryService(repo, redis)
    
    await service.add_attribute(category_id=1, attribute_id=10, sort_order=1)
    
    # Check if invalidation was called
    # Option 1: Mock internal _invalidate or check redis calls
    # We check redis calls because we want to verify side effects
    
    # check invalidate_filters_cache(category_id) called -> deletes key
    # Also invalidate_catalog_cache called -> deletes catalog keys
    
    assert redis.delete.call_count >= 2 # At least filters key and catalog keys
    # Exact verification might be brittle if implementation details change, 
    # but we expect delete calls.
