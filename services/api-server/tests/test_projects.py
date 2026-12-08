"""
Тесты для эндпоинтов проектов.

Паттерн: mock-и на уровне сервиса (ProjectService), чтобы не касаться БД.
"""

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.database import get_db_pool
from app.main import app
from app.redis import get_redis

# --- Shared mock infrastructure ---

mock_pool = MagicMock()
mock_pool.close = AsyncMock()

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
    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)):
        with patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)):
            with TestClient(app) as c:
                yield c
    app.dependency_overrides.clear()


# --- Fixtures: sample data ---

SAMPLE_PROJECT_LIST_ITEM = {
    "id": 1,
    "name": "Современная квартира",
    "type": "design_project",
    "is_active": True,
    "is_published": True,
    "is_idea": False,
    "specialist_id": 5,
    "created_at": "2024-03-01T10:00:00+00:00",
    "thumbnail_url": None,
    "specialist_name": None,
}

SAMPLE_PROJECT_DETAIL = {
    "id": 1,
    "name": "Современная квартира",
    "description": "Проект в стиле минимализм",
    "type": "design_project",
    "is_active": True,
    "is_published": True,
    "is_idea": False,
    "specialist_id": 5,
    "specialist": {
        "id": 5,
        "full_name": "Анна Иванова",
        "role": "designer",
        "avatar": None,
        "avatar_thumbnail": None,
        "is_verified": True,
    },
    "created_at": "2024-03-01T10:00:00+00:00",
    "updated_at": "2024-03-15T12:00:00+00:00",
    "attributes": [
        {"type_id": 1, "type_name": "Стиль", "value": "Минимализм"},
        {"type_id": 2, "type_name": "Площадь", "value": "75 м²"},
    ],
    "products": [
        {
            "id": 10,
            "name": "Диван угловой",
            "sku": "SKU-001",
            "price": 49990.0,
            "old_price": 59990.0,
            "discount_percent": 17,
            "unit": "шт",
            "thumbnail_url": "https://example.com/img/sofa_thumb.jpg",
        }
    ],
    "images": [],
}



# =============================================================
# GET /api/projects/{project_id}
# =============================================================

@patch("app.services.projects.ProjectService.get_project_by_id", new_callable=AsyncMock)
def test_get_project_found(mock_get, client):
    """Существующий проект возвращается со всеми полями"""
    mock_get.return_value = SAMPLE_PROJECT_DETAIL

    response = client.get("/api/projects/1")

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == 1
    assert data["name"] == "Современная квартира"
    assert data["type"] == "design_project"
    assert data["is_active"] is True
    assert data["is_published"] is True
    assert data["description"] == "Проект в стиле минимализм"

    # specialist
    assert data["specialist"] is not None
    assert data["specialist"]["id"] == 5
    assert data["specialist"]["full_name"] == "Анна Иванова"
    assert data["specialist"]["is_verified"] is True

    # attributes
    assert len(data["attributes"]) == 2
    assert data["attributes"][0]["type_name"] == "Стиль"
    assert data["attributes"][0]["value"] == "Минимализм"

    # products
    assert len(data["products"]) == 1
    product = data["products"][0]
    assert product["id"] == 10
    assert product["sku"] == "SKU-001"
    assert product["price"] == 49990.0
    assert product["thumbnail_url"] == "https://example.com/img/sofa_thumb.jpg"


@patch("app.services.projects.ProjectService.get_project_by_id", new_callable=AsyncMock)
def test_get_project_not_found(mock_get, client):
    """Несуществующий проект возвращает 404"""
    from app.services.projects import ProjectNotFound
    mock_get.side_effect = ProjectNotFound("Проект с ID 999 не найден")

    response = client.get("/api/projects/999")

    assert response.status_code == 404
    assert "не найден" in response.json()["detail"]


@patch("app.services.projects.ProjectService.get_project_by_id", new_callable=AsyncMock)
def test_get_project_no_specialist(mock_get, client):
    """Проект без специалиста возвращает specialist=null"""
    project = {
        **SAMPLE_PROJECT_DETAIL,
        "specialist_id": None,
        "specialist": None,
    }
    mock_get.return_value = project

    response = client.get("/api/projects/2")

    assert response.status_code == 200
    assert response.json()["specialist"] is None


@patch("app.services.projects.ProjectService.get_project_by_id", new_callable=AsyncMock)
def test_get_project_no_products_no_attributes(mock_get, client):
    """Проект без атрибутов и товаров возвращает пустые списки"""
    project = {
        **SAMPLE_PROJECT_DETAIL,
        "attributes": [],
        "products": [],
    }
    mock_get.return_value = project

    response = client.get("/api/projects/3")

    assert response.status_code == 200
    assert response.json()["attributes"] == []
    assert response.json()["products"] == []


@patch("app.services.projects.ProjectService.get_project_by_id", new_callable=AsyncMock)
def test_get_project_architectural_solution_type(mock_get, client):
    """Проект с типом architectural_solution возвращается корректно"""
    project = {
        **SAMPLE_PROJECT_DETAIL,
        "type": "architectural_solution",
    }
    mock_get.return_value = project

    response = client.get("/api/projects/4")

    assert response.status_code == 200
    assert response.json()["type"] == "architectural_solution"
