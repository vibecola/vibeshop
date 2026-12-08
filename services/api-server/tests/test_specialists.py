"""
Тесты для эндпоинтов специалистов и специализаций.

Паттерн: mock-и на уровне сервиса (SpecialistService), чтобы не касаться БД.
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

SAMPLE_SPECIALIST_LIST_ITEM = {
    "id": 1,
    "role": "expert",
    "full_name": "Анна Иванова",
    "about": "Опытный дизайнер интерьеров",
    "experience_years": 5,
    "avatar": None,
    "is_verified": True,
    "created_at": "2024-01-15T10:00:00+00:00",
}

SAMPLE_SPECIALIST_DETAIL = {
    "id": 1,
    "user_id": 42,
    "company_id": None,
    "role": "expert",
    "full_name": "Анна Иванова",
    "about": "Опытный дизайнер интерьеров",
    "experience_years": 5,
    "phone_number": "+7-900-000-0000",
    "email": "anna@example.com",
    "avatar": None,
    "is_active": True,
    "is_verified": True,
    "created_at": "2024-01-15T10:00:00+00:00",
    "updated_at": "2024-06-01T12:00:00+00:00",
    "specializations": [
        {"id": 1, "name": "Дизайн интерьера", "role": "expert", "description": None},
    ],
    "education": [
        {
            "id": 1,
            "specialist_id": 1,
            "institution": "МГУ",
            "degree": "бакалавр",
            "graduation_year": 2018,
            "created_at": "2024-01-15T10:00:00+00:00",
        }
    ],
}

SAMPLE_SPECIALIZATIONS = [
    {"id": 1, "name": "Дизайн интерьера", "role": "expert", "description": None},
    {"id": 5, "name": "Сантехник",         "role": "expert",   "description": None},
]


# =============================================================
# GET /api/specialists/
# =============================================================

@patch("app.services.specialists.SpecialistService.list_specialists", new_callable=AsyncMock)
def test_list_specialists_default_pagination(mock_list, client):
    """Список специалистов возвращает корректную структуру пагинации"""
    mock_list.return_value = {
        "items": [SAMPLE_SPECIALIST_LIST_ITEM],
        "total": 1,
        "page": 1,
        "page_size": 20,
    }

    response = client.get("/api/specialists/")

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["page"] == 1
    assert data["page_size"] == 20
    assert len(data["items"]) == 1
    assert data["items"][0]["id"] == 1
    assert data["items"][0]["full_name"] == "Анна Иванова"
    assert data["items"][0]["role"] == "expert"


@patch("app.services.specialists.SpecialistService.list_specialists", new_callable=AsyncMock)
def test_list_specialists_with_role_filter(mock_list, client):
    """Фильтр role передаётся в сервис корректно"""
    mock_list.return_value = {
        "items": [SAMPLE_SPECIALIST_LIST_ITEM],
        "total": 1,
        "page": 1,
        "page_size": 20,
    }

    response = client.get("/api/specialists/?role=expert")

    assert response.status_code == 200
    mock_list.assert_called_once_with(
        page=1,
        page_size=20,
        role="expert",
        specialization_id=None,
        city_id=None,
    )


@patch("app.services.specialists.SpecialistService.list_specialists", new_callable=AsyncMock)
def test_list_specialists_with_specialization_filter(mock_list, client):
    """Фильтр specialization_id передаётся в сервис корректно"""
    mock_list.return_value = {
        "items": [],
        "total": 0,
        "page": 1,
        "page_size": 20,
    }

    response = client.get("/api/specialists/?specialization_id=3")

    assert response.status_code == 200
    mock_list.assert_called_once_with(
        page=1,
        page_size=20,
        role=None,
        specialization_id=3,
        city_id=None,
    )


@patch("app.services.specialists.SpecialistService.list_specialists", new_callable=AsyncMock)
def test_list_specialists_custom_pagination(mock_list, client):
    """Кастомные page / page_size передаются корректно"""
    mock_list.return_value = {
        "items": [],
        "total": 0,
        "page": 3,
        "page_size": 10,
    }

    response = client.get("/api/specialists/?page=3&page_size=10")

    assert response.status_code == 200
    mock_list.assert_called_once_with(
        page=3,
        page_size=10,
        role=None,
        specialization_id=None,
        city_id=None,
    )


def test_list_specialists_invalid_role(client):
    """Неверное значение role возвращает 422"""
    response = client.get("/api/specialists/?role=invalid_role")
    assert response.status_code == 422


def test_list_specialists_page_size_exceeds_max(client):
    """page_size > 100 возвращает 422"""
    response = client.get("/api/specialists/?page_size=200")
    assert response.status_code == 422


def test_list_specialists_page_zero(client):
    """page=0 возвращает 422"""
    response = client.get("/api/specialists/?page=0")
    assert response.status_code == 422


# =============================================================
# GET /api/specialists/{id}
# =============================================================

@patch("app.services.specialists.SpecialistService.get_specialist_by_id", new_callable=AsyncMock)
def test_get_specialist_found(mock_get, client):
    """Существующий специалист возвращается со всеми полями и специализациями"""
    mock_get.return_value = SAMPLE_SPECIALIST_DETAIL

    response = client.get("/api/specialists/1")

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == 1
    assert data["full_name"] == "Анна Иванова"
    assert data["role"] == "expert"
    assert data["phone_number"] == "+7-900-000-0000"
    assert len(data["specializations"]) == 1
    assert data["specializations"][0]["name"] == "Дизайн интерьера"


@patch("app.services.specialists.SpecialistService.get_specialist_by_id", new_callable=AsyncMock)
def test_get_specialist_not_found(mock_get, client):
    """Несуществующий специалист возвращает 404"""
    mock_get.return_value = None

    response = client.get("/api/specialists/999")

    assert response.status_code == 404
    assert "не найден" in response.json()["detail"]


@patch("app.services.specialists.SpecialistService.get_specialist_by_id", new_callable=AsyncMock)
def test_get_specialist_no_specializations(mock_get, client):
    """Специалист без специализаций возвращает пустой список"""
    specialist = {**SAMPLE_SPECIALIST_DETAIL, "specializations": []}
    mock_get.return_value = specialist

    response = client.get("/api/specialists/2")

    assert response.status_code == 200
    assert response.json()["specializations"] == []


# =============================================================
# GET /api/specializations/
# =============================================================

@patch("app.services.specialists.SpecialistService.list_specializations", new_callable=AsyncMock)
def test_list_specializations_all(mock_list, client):
    """Все специализации возвращаются без пагинации"""
    mock_list.return_value = SAMPLE_SPECIALIZATIONS

    response = client.get("/api/specializations/")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    assert data[0]["name"] == "Дизайн интерьера"
    assert data[1]["name"] == "Сантехник"
    mock_list.assert_called_once_with(role=None)


@patch("app.services.specialists.SpecialistService.list_specializations", new_callable=AsyncMock)
def test_list_specializations_filter_by_role(mock_list, client):
    """Фильтр по role=expert отдаёт только дизайнерские специализации"""
    mock_list.return_value = [SAMPLE_SPECIALIZATIONS[0]]

    response = client.get("/api/specializations/?role=expert")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["role"] == "expert"
    mock_list.assert_called_once_with(role="expert")


@patch("app.services.specialists.SpecialistService.list_specializations", new_callable=AsyncMock)
def test_list_specializations_empty(mock_list, client):
    """Пустой список возвращается без ошибок"""
    mock_list.return_value = []

    response = client.get("/api/specializations/?role=expert")

    assert response.status_code == 200
    assert response.json() == []


def test_list_specializations_invalid_role(client):
    """Неверное значение role возвращает 422"""
    response = client.get("/api/specializations/?role=unknown")
    assert response.status_code == 422


# =============================================================
# POST /api/specialists/me/contacts
# =============================================================

from app.utils import security


@patch("app.services.specialists.SpecialistService.add_my_contacts", new_callable=AsyncMock)
def test_add_my_contacts_success(mock_add, client):
    """Специалист может добавить себе контакты"""
    app.dependency_overrides[security.get_current_user] = lambda: {"id": 42}
    
    mock_add.return_value = [{"id": 1, "specialist_id": 42, "name": "Телефон", "value": "+79998887766", "created_at": "2024-01-15T10:00:00+00:00"}]
    payload = {"contacts": [{"name": "Телефон", "value": "+79998887766"}]}
    
    response = client.post("/api/specialists/me/contacts", json=payload)
    
    app.dependency_overrides.pop(security.get_current_user, None)
    
    assert response.status_code == 201
    data = response.json()
    assert len(data) == 1
    assert data[0]["value"] == "+79998887766"
    mock_add.assert_called_once_with(42, [{"name": "Телефон", "value": "+79998887766"}])
