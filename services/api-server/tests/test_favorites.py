import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault('JWT_SECRET_KEY', 'test_key')
os.environ.setdefault('ADMIN_TOKEN', 'test_token')

from app.database import get_db_pool
from app.main import app
from app.models import UserType
from app.utils import security

mock_pool = MagicMock()
mock_pool.close = AsyncMock()


async def mock_connect_db():
    return mock_pool


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    with patch("app.main.connect_db", mock_connect_db):
        with TestClient(app) as c:
            yield c
    app.dependency_overrides.clear()


SPECIALIST_USER = {"id": 10, "username": "specialist1", "user_type": UserType.SPECIALIST}
COMPANY_USER = {"id": 20, "username": "company1", "user_type": UserType.COMPANY}
MOCK_SPECIALIST = {"id": 5, "user_id": 10, "is_active": True}
MOCK_PRODUCT_ITEM = {
    "id": 1,
    "name": "Диван угловой",
    "sku": "SKU-001",
    "price": 50000,
    "old_price": None,
    "discount_percent": None,
    "unit": "шт",
    "product_group_id": 3,
    "added_at": "2026-03-14T12:00:00+00:00",
    "thumbnail_url": None,
}


# ==== POST /api/favorites/{product_id} ====

@patch("app.repositories.favorites.FavoritesRepository.add", new_callable=AsyncMock)
@patch("app.repositories.favorites.FavoritesRepository.product_exists", new_callable=AsyncMock)
@patch("app.repositories.specialists.SpecialistRepository.get_by_user_id", new_callable=AsyncMock)
def test_add_to_favorites_success(mock_get_specialist, mock_product_exists, mock_add, client):
    """Специалист добавляет товар в избранное."""
    app.dependency_overrides[security.get_current_user] = lambda: SPECIALIST_USER
    mock_get_specialist.return_value = MOCK_SPECIALIST
    mock_product_exists.return_value = True
    mock_add.return_value = True

    response = client.post("/api/favorites/1")
    assert response.status_code == 200
    assert "добавлен" in response.json()["detail"]


@patch("app.repositories.favorites.FavoritesRepository.add", new_callable=AsyncMock)
@patch("app.repositories.favorites.FavoritesRepository.product_exists", new_callable=AsyncMock)
@patch("app.repositories.specialists.SpecialistRepository.get_by_user_id", new_callable=AsyncMock)
def test_add_to_favorites_already_exists(mock_get_specialist, mock_product_exists, mock_add, client):
    """Если товар уже в избранном — возвращаем 200 с соответствующим сообщением."""
    app.dependency_overrides[security.get_current_user] = lambda: SPECIALIST_USER
    mock_get_specialist.return_value = MOCK_SPECIALIST
    mock_product_exists.return_value = True
    mock_add.return_value = False  # ON CONFLICT → не вставлено

    response = client.post("/api/favorites/1")
    assert response.status_code == 200
    assert "уже" in response.json()["detail"]


@patch("app.repositories.favorites.FavoritesRepository.product_exists", new_callable=AsyncMock)
@patch("app.repositories.specialists.SpecialistRepository.get_by_user_id", new_callable=AsyncMock)
def test_add_to_favorites_product_not_found(mock_get_specialist, mock_product_exists, client):
    """Товар не найден — 404."""
    app.dependency_overrides[security.get_current_user] = lambda: SPECIALIST_USER
    mock_get_specialist.return_value = MOCK_SPECIALIST
    mock_product_exists.return_value = False

    response = client.post("/api/favorites/999")
    assert response.status_code == 404


def test_add_to_favorites_company_forbidden(client):
    """Пользователь компании не может добавлять в избранное — 403."""
    app.dependency_overrides[security.get_current_user] = lambda: COMPANY_USER
    response = client.post("/api/favorites/1")
    assert response.status_code == 403


def test_add_to_favorites_unauthorized(client):
    """Анонимный пользователь — 401."""
    from fastapi import HTTPException
    def raise_401():
        raise HTTPException(status_code=401, detail="Не авторизован")
    app.dependency_overrides[security.get_current_user] = raise_401
    response = client.post("/api/favorites/1")
    assert response.status_code == 401


# ==== DELETE /api/favorites/{product_id} ====

@patch("app.repositories.favorites.FavoritesRepository.remove", new_callable=AsyncMock)
@patch("app.repositories.specialists.SpecialistRepository.get_by_user_id", new_callable=AsyncMock)
def test_remove_from_favorites_success(mock_get_specialist, mock_remove, client):
    """Специалист убирает товар из избранного — 204."""
    app.dependency_overrides[security.get_current_user] = lambda: SPECIALIST_USER
    mock_get_specialist.return_value = MOCK_SPECIALIST
    mock_remove.return_value = True

    response = client.delete("/api/favorites/1")
    assert response.status_code == 204


@patch("app.repositories.favorites.FavoritesRepository.remove", new_callable=AsyncMock)
@patch("app.repositories.specialists.SpecialistRepository.get_by_user_id", new_callable=AsyncMock)
def test_remove_from_favorites_not_in_list(mock_get_specialist, mock_remove, client):
    """Товара нет в избранном — 404."""
    app.dependency_overrides[security.get_current_user] = lambda: SPECIALIST_USER
    mock_get_specialist.return_value = MOCK_SPECIALIST
    mock_remove.return_value = False

    response = client.delete("/api/favorites/1")
    assert response.status_code == 404


def test_remove_from_favorites_company_forbidden(client):
    """Пользователь компании — 403."""
    app.dependency_overrides[security.get_current_user] = lambda: COMPANY_USER
    response = client.delete("/api/favorites/1")
    assert response.status_code == 403


# ==== GET /api/favorites/ ====

@patch("app.repositories.favorites.FavoritesRepository.list_favorites", new_callable=AsyncMock)
@patch("app.repositories.specialists.SpecialistRepository.get_by_user_id", new_callable=AsyncMock)
def test_list_favorites_success(mock_get_specialist, mock_list, client):
    """Список избранного с пагинацией."""
    app.dependency_overrides[security.get_current_user] = lambda: SPECIALIST_USER
    mock_get_specialist.return_value = MOCK_SPECIALIST
    mock_list.return_value = ([MOCK_PRODUCT_ITEM], 1)

    response = client.get("/api/favorites/")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["page"] == 1
    assert data["pages"] == 1
    assert len(data["items"]) == 1
    assert data["items"][0]["name"] == "Диван угловой"


@patch("app.repositories.favorites.FavoritesRepository.list_favorites", new_callable=AsyncMock)
@patch("app.repositories.specialists.SpecialistRepository.get_by_user_id", new_callable=AsyncMock)
def test_list_favorites_empty(mock_get_specialist, mock_list, client):
    """Пустой список избранного."""
    app.dependency_overrides[security.get_current_user] = lambda: SPECIALIST_USER
    mock_get_specialist.return_value = MOCK_SPECIALIST
    mock_list.return_value = ([], 0)

    response = client.get("/api/favorites/")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 0
    assert data["items"] == []


@patch("app.repositories.favorites.FavoritesRepository.list_favorites", new_callable=AsyncMock)
@patch("app.repositories.specialists.SpecialistRepository.get_by_user_id", new_callable=AsyncMock)
def test_list_favorites_pagination(mock_get_specialist, mock_list, client):
    """Параметры пагинации передаются корректно."""
    app.dependency_overrides[security.get_current_user] = lambda: SPECIALIST_USER
    mock_get_specialist.return_value = MOCK_SPECIALIST
    mock_list.return_value = ([], 50)

    response = client.get("/api/favorites/?page=3&page_size=10")
    assert response.status_code == 200
    data = response.json()
    assert data["page"] == 3
    assert data["page_size"] == 10
    assert data["pages"] == 5  # 50 / 10

    # Проверяем, что репозиторий вызван с правильными offset/limit
    mock_list.assert_called_once_with(specialist_id=5, limit=10, offset=20, search=None)


def test_list_favorites_company_forbidden(client):
    """Пользователь компании — 403."""
    app.dependency_overrides[security.get_current_user] = lambda: COMPANY_USER
    response = client.get("/api/favorites/")
    assert response.status_code == 403
