import asyncio
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# Setup paths
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.database import get_db_pool
from app.exceptions import NotFoundError, ValidationError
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

async def mock_regular_user():
    return {"id": 2, "username": "user", "user_type": UserType.SPECIALIST}

# --- Tests ---

@patch("app.services.rooms.RoomService.create", new_callable=AsyncMock)
def test_create_room_admin(mock_create, client):
    """Admin can create room"""
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    mock_create.return_value = {"id": 1, "name": "Living Room", "sort_order": 0, "categories": []}

    response = client.post("/api/rooms/", json={"name": "Living Room"})
    assert response.status_code == 201
    assert response.json()["name"] == "Living Room"

def test_create_room_forbidden(client):
    """Regular user cannot create room"""
    app.dependency_overrides[security.get_current_user] = mock_regular_user
    response = client.post("/api/rooms/", json={"name": "Test"})
    assert response.status_code == 403

@patch("app.services.rooms.RoomService.get_all", new_callable=AsyncMock)
def test_get_rooms(mock_get_all, client):
    """Public can list rooms"""
    mock_get_all.return_value = [
        {"id": 1, "name": "Room 1", "sort_order": 0},
        {"id": 2, "name": "Room 2", "sort_order": 1}
    ]
    response = client.get("/api/rooms/")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    assert data[0]["categories"] == []

@patch("app.services.rooms.RoomService.get_by_id", new_callable=AsyncMock)
def test_get_room_by_id(mock_get, client):
    """Public can get room by id"""
    mock_get.return_value = {"id": 1, "name": "Room 1", "sort_order": 0, "categories": []}
    response = client.get("/api/rooms/1")
    assert response.status_code == 200
    assert response.json()["id"] == 1

@patch("app.services.rooms.RoomService.update", new_callable=AsyncMock)
def test_update_room_admin(mock_update, client):
    """Admin can update room"""
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    mock_update.return_value = {"id": 1, "name": "Updated", "sort_order": 0, "categories": []}

    response = client.patch("/api/rooms/1", json={"name": "Updated"})
    assert response.status_code == 200
    assert response.json()["name"] == "Updated"

@patch("app.services.rooms.RoomService.delete", new_callable=AsyncMock)
def test_delete_room_admin(mock_delete, client):
    """Admin can delete room"""
    app.dependency_overrides[security.get_current_user] = mock_admin_user
    mock_delete.return_value = None

    response = client.delete("/api/rooms/1")
    assert response.status_code == 204

@patch("app.services.rooms.RoomService.add_category", new_callable=AsyncMock)
def test_add_category_to_room_admin(mock_add, client):
    """Admin can add category to room"""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user
    
    response = client.post("/api/rooms/1/categories/2")
    assert response.status_code == 201
    assert response.json()["ok"] is True

@patch("app.services.rooms.RoomService.remove_category", new_callable=AsyncMock)
def test_remove_category_from_room_admin(mock_remove, client):
    """Admin can remove category from room"""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user

    response = client.delete("/api/rooms/1/categories/2")
    assert response.status_code == 204

@patch("app.services.rooms.RoomService.add_category", new_callable=AsyncMock)
def test_add_category_not_found(mock_add, client):
    """Adding category to non-existent room returns 404"""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user
    mock_add.side_effect = NotFoundError("Room not found")

    response = client.post("/api/rooms/999/categories/2")
    assert response.status_code == 404


# --- Приоритет категорий внутри комнаты (NEC-486) ---

@patch("app.services.rooms.RoomService.reorder_categories", new_callable=AsyncMock)
def test_reorder_room_categories_admin(mock_reorder, client):
    """Admin can set category priority inside a room"""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user

    response = client.patch(
        "/api/rooms/1/categories/reorder",
        json=[{"category_id": 5, "sort_order": 1}, {"category_id": 7, "sort_order": 2}],
    )
    assert response.status_code == 204
    room_id, items = mock_reorder.call_args.args
    assert room_id == 1
    assert [(i.category_id, i.sort_order) for i in items] == [(5, 1), (7, 2)]


def test_reorder_room_categories_forbidden(client):
    """Non-admin cannot reorder room categories"""
    app.dependency_overrides[security.get_current_user_optional] = mock_regular_user

    response = client.patch(
        "/api/rooms/1/categories/reorder",
        json=[{"category_id": 5, "sort_order": 1}],
    )
    assert response.status_code == 403


@patch("app.services.rooms.RoomService.reorder_categories", new_callable=AsyncMock)
def test_reorder_room_categories_unlinked(mock_reorder, client):
    """Category that is not linked to the room gives 400"""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user
    mock_reorder.side_effect = ValidationError("Категории не привязаны к комнате: id=9")

    response = client.patch(
        "/api/rooms/1/categories/reorder",
        json=[{"category_id": 9, "sort_order": 1}],
    )
    assert response.status_code == 400


# --- Состав комнаты правит скрипт проходки по дереву (X-Service-Token) ---

@patch("app.services.rooms.RoomService.add_categories_batch", new_callable=AsyncMock)
def test_add_categories_batch_service_token(mock_add, client):
    """Сервисный токен пускает к составу комнаты без сессии"""
    from app.config import settings

    with patch.object(settings, "SERVICE_TOKEN", "svc-token"):
        response = client.post(
            "/api/rooms/2/categories",
            json={"category_ids": [397, 476]},
            headers={"X-Service-Token": "svc-token"},
        )
    assert response.status_code == 200
    mock_add.assert_awaited_once_with(2, [397, 476])


@patch("app.services.rooms.RoomService.remove_categories_batch", new_callable=AsyncMock)
def test_remove_categories_batch_wrong_service_token(mock_remove, client):
    """Неверный сервисный токен — отказ, до сессии дело не доходит"""
    from app.config import settings

    with patch.object(settings, "SERVICE_TOKEN", "svc-token"):
        response = client.request(
            "DELETE",
            "/api/rooms/2/categories",
            json={"category_ids": [60]},
            headers={"X-Service-Token": "wrong"},
        )
    assert response.status_code == 403
    mock_remove.assert_not_called()


@patch("app.services.rooms.RoomService.add_category", new_callable=AsyncMock)
def test_add_category_to_room_non_admin_forbidden(mock_add, client):
    """Сессия не-админа к составу комнаты не пускает"""
    app.dependency_overrides[security.get_current_user_optional] = mock_regular_user

    response = client.post("/api/rooms/1/categories/2")
    assert response.status_code == 403
    mock_add.assert_not_called()


@patch("app.services.rooms.RoomService.add_categories_batch", new_callable=AsyncMock)
def test_add_categories_batch_anonymous(mock_add, client):
    """Без сессии и токена — 401"""
    app.dependency_overrides[security.get_current_user_optional] = lambda: None

    response = client.post("/api/rooms/1/categories", json={"category_ids": [2]})
    assert response.status_code == 401
    mock_add.assert_not_called()


@pytest.mark.asyncio
async def test_service_reorder_categories_validates_membership():
    """Service rejects ids that are not linked and never writes"""
    from app.models import RoomCategoryReorderItem
    from app.services.rooms import RoomService

    repo = AsyncMock()
    repo.get_by_id.return_value = {"id": 1, "name": "Кухня"}
    repo.get_room_category_ids.return_value = [5, 7]
    service = RoomService(repo, AsyncMock(), mock_redis)

    with pytest.raises(ValidationError):
        await service.reorder_categories(1, [RoomCategoryReorderItem(category_id=9, sort_order=1)])
    repo.reorder_categories.assert_not_called()

    with patch(
        "app.services.rooms.resync_room_category_products", new_callable=AsyncMock
    ):
        await service.reorder_categories(
            1,
            [RoomCategoryReorderItem(category_id=7, sort_order=1),
             RoomCategoryReorderItem(category_id=5, sort_order=2)],
        )
    repo.reorder_categories.assert_awaited_once_with(
        1, [{"category_id": 7, "sort_order": 1}, {"category_id": 5, "sort_order": 2}]
    )


@pytest.mark.asyncio
async def test_service_reorder_categories_resyncs_products():
    """Приоритет входит в room_rank_* товаров — без ресинка выдача не изменится."""
    from app.models import RoomCategoryReorderItem
    from app.services.rooms import RoomService

    repo = AsyncMock()
    repo.get_by_id.return_value = {"id": 1, "name": "Кухня"}
    repo.get_room_category_ids.return_value = [5, 7]
    service = RoomService(repo, AsyncMock(), mock_redis)

    with patch(
        "app.services.rooms.resync_room_category_products", new_callable=AsyncMock
    ) as mock_resync:
        await service.reorder_categories(
            1,
            [RoomCategoryReorderItem(category_id=7, sort_order=1),
             RoomCategoryReorderItem(category_id=5, sort_order=2)],
        )
        await asyncio.sleep(0)  # ресинк уходит в create_task

    mock_resync.assert_called_once_with(repo.pool, [7, 5])


def test_room_response_exposes_product_sort_by():
    """Клиент получает готовое sort_by и не собирает имя поля сам."""
    from app.models import RoomListResponse, RoomResponse

    assert RoomResponse(id=3, name="Кухня").product_sort_by == "room_rank_3:asc, feed_rank:asc"
    assert RoomListResponse(id=3, name="Кухня").product_sort_by == "room_rank_3:asc, feed_rank:asc"


@pytest.mark.asyncio
async def test_service_reorder_categories_room_not_found():
    from app.models import RoomCategoryReorderItem
    from app.services.rooms import RoomService

    repo = AsyncMock()
    repo.get_by_id.return_value = None
    service = RoomService(repo, AsyncMock(), mock_redis)

    with pytest.raises(NotFoundError):
        await service.reorder_categories(999, [RoomCategoryReorderItem(category_id=1, sort_order=1)])
