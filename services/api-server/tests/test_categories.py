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

async def mock_company_user():
    return {"id": 2, "username": "company", "user_type": UserType.COMPANY}

async def mock_public_user():
    return {"id": 3, "username": "user", "user_type": UserType.SPECIALIST}

# --- Tests ---

@patch("app.services.categories.CategoryService.create_category", new_callable=AsyncMock)
def test_create_category_admin(mock_create, client):
    """Admin can create category"""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user

    mock_create.return_value = {
        "id": 10, "name": "Test Cat", "slug": "test-cat", "parent_id": None,
        "created_at": "2023-01-01", "attributes": [],
    }

    response = client.post("/api/categories/", json={"name": "Test Cat", "slug": "test-cat"})

    assert response.status_code == 201
    assert response.json()["id"] == 10

def test_create_category_forbidden(client):
    """Non-admin cannot create category"""
    app.dependency_overrides[security.get_current_user_optional] = mock_company_user
    response = client.post("/api/categories/", json={"name": "Test", "slug": "test"})
    assert response.status_code == 403


# --- Сервисный токен ---
# Стандартизацию дерева и характеристик ведут скриптом, а вход в админскую
# сессию идёт через капчу. Запись обязана пускать X-Service-Token.

_SERVICE_TOKEN = "svc-token-for-tests"


@patch("app.services.categories.CategoryService.create_category", new_callable=AsyncMock)
def test_create_category_with_service_token(mock_create, client):
    mock_create.return_value = {
        "id": 11, "name": "Диваны", "slug": "divany", "parent_id": None,
        "created_at": "2023-01-01", "attributes": [],
    }
    with patch("app.config.settings.SERVICE_TOKEN", _SERVICE_TOKEN):
        response = client.post(
            "/api/categories/",
            json={"name": "Диваны", "slug": "divany"},
            headers={"X-Service-Token": _SERVICE_TOKEN},
        )

    assert response.status_code == 201
    # В журнале скрипт отличим от человека: не «admin:0».
    assert mock_create.await_args.kwargs["actor"] == "service"


@patch("app.services.categories.CategoryService.delete_category", new_callable=AsyncMock)
def test_wrong_service_token_is_refused(mock_delete, client):
    with patch("app.config.settings.SERVICE_TOKEN", _SERVICE_TOKEN):
        response = client.delete("/api/categories/5", headers={"X-Service-Token": "not-the-token"})

    assert response.status_code == 403
    mock_delete.assert_not_called()


@patch("app.services.categories.CategoryService.delete_category", new_callable=AsyncMock)
def test_admin_session_is_signed_by_admin_id(mock_delete, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user
    response = client.delete("/api/categories/5")

    assert response.status_code == 204
    mock_delete.assert_awaited_once_with(5, actor="admin:1")


@patch("app.services.categories.CategoryService.set_attributes", new_callable=AsyncMock)
def test_set_category_attributes_with_service_token(mock_set, client):
    with patch("app.config.settings.SERVICE_TOKEN", _SERVICE_TOKEN):
        response = client.put(
            "/api/categories/171/attributes",
            json={"attributes": []},
            headers={"X-Service-Token": _SERVICE_TOKEN},
        )

    assert response.status_code == 204
    mock_set.assert_awaited_once()


@patch("app.repositories.attributes.AttributeRepository.create", new_callable=AsyncMock)
def test_create_attribute_with_service_token(mock_create, client):
    mock_create.return_value = {
        "id": 7, "name": "Мощность", "value_type": "number", "unit": "Вт",
        "created_at": "2023-01-01",
    }
    with patch("app.config.settings.SERVICE_TOKEN", _SERVICE_TOKEN):
        response = client.post(
            "/api/attributes/",
            json={"name": "Мощность", "value_type": "number", "unit": "Вт"},
            headers={"X-Service-Token": _SERVICE_TOKEN},
        )

    assert response.status_code == 201
    assert response.json()["unit"] == "Вт"


@patch("app.services.categories.CategoryService.get_category_by_id", new_callable=AsyncMock)
def test_get_category_returns_subcategories(mock_get_by_id, client):
    """GET /categories/{id} возвращает категорию вместе с дочерними элементами."""
    mock_get_by_id.return_value = {
        "id": 1,
        "name": "Root",
        "slug": "root",
        "parent_id": None,
        "created_at": "2023-01-01",
        "attributes": [],
        "image_url": "",
        "subcategories": [
            {
                "id": 2,
                "name": "Child",
                "slug": "child",
                "parent_id": 1,
                "created_at": "2023-01-01",
                "attributes": [],
                "image_url": "",
                "subcategories": [],
            }
        ],
    }

    response = client.get("/api/categories/1")
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == 1
    assert "subcategories" in data
    assert len(data["subcategories"]) == 1
    assert data["subcategories"][0]["parent_id"] == 1


@patch("app.services.categories.CategoryService.get_category_tree", new_callable=AsyncMock)
def test_get_categories_public(mock_get_tree, client):
    """Everyone can list categories in tree structure"""
    mock_get_tree.return_value = [
        {
            "id": 1, 
            "name": "Root", 
            "slug": "root", 
            "parent_id": None, 
            "created_at": "2023-01-01", 
            "attributes": [],
            "subcategories": [
                {
                    "id": 2, 
                    "name": "Child", 
                    "slug": "child", 
                    "parent_id": 1, 
                    "created_at": "2023-01-01", 
                    "attributes": [], 
                    "subcategories": []
                }
            ]
        }
    ]

    response = client.get("/api/categories/")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == 1
    assert "slug" not in data[0]
    assert "created_at" not in data[0]
    assert "attributes" not in data[0]
    assert len(data[0]["subcategories"]) == 1
    assert data[0]["subcategories"][0]["id"] == 2
    assert "slug" not in data[0]["subcategories"][0]
    assert "created_at" not in data[0]["subcategories"][0]




