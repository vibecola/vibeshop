import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.config import settings
from app.models import RoomReorderItem, RoomUpdate
from app.services.rooms import RoomService


@pytest.fixture
def deps():
    room_repo = AsyncMock()
    room_repo.pool = MagicMock()
    category_repo = AsyncMock()
    redis = AsyncMock()
    redis.get.return_value = None
    service = RoomService(room_repo, category_repo, redis)
    return service, room_repo, redis


@pytest.mark.asyncio
async def test_get_all_returns_cached_rooms(deps):
    service, room_repo, redis = deps
    rooms = [{"id": 1, "name": "Спальня", "sort_order": 0, "categories": []}]
    redis.get.return_value = json.dumps(rooms, ensure_ascii=False)

    assert await service.get_all() == rooms
    redis.get.assert_awaited_once_with(settings.ROOMS_CACHE_PREFIX)
    room_repo.get_all_with_categories.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_all_caches_database_result_for_two_hours(deps):
    service, room_repo, redis = deps
    rooms = [{"id": 1, "name": "Спальня", "sort_order": 0, "categories": []}]
    room_repo.get_all_with_categories.return_value = rooms

    assert await service.get_all() == rooms
    redis.set.assert_awaited_once_with(
        settings.ROOMS_CACHE_PREFIX,
        json.dumps(rooms, ensure_ascii=False, default=str),
        ex=settings.ROOMS_CACHE_TTL,
    )
    assert settings.ROOMS_CACHE_TTL == 60 * 60 * 2


@pytest.mark.asyncio
async def test_get_by_id_returns_cached_room(deps):
    service, room_repo, redis = deps
    room = {"id": 7, "name": "Кухня", "sort_order": 1}
    redis.get.return_value = json.dumps(room, ensure_ascii=False)

    assert await service.get_by_id(7) == room
    redis.get.assert_awaited_once_with(f"{settings.ROOM_CACHE_PREFIX}:7")
    room_repo.get_by_id.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_invalidates_list_and_room_cache(deps):
    service, room_repo, redis = deps
    update = RoomUpdate(name="Новая кухня")
    room_repo.update.return_value = {"id": 7, "name": "Новая кухня", "sort_order": 1}

    await service.update(7, update)

    redis.delete.assert_awaited_once_with(
        settings.ROOMS_CACHE_PREFIX, f"{settings.ROOM_CACHE_PREFIX}:7"
    )


@pytest.mark.asyncio
async def test_reorder_invalidates_all_changed_room_keys(deps):
    service, _, redis = deps
    items = [RoomReorderItem(id=2, sort_order=0), RoomReorderItem(id=5, sort_order=1)]

    await service.reorder(items)

    redis.delete.assert_awaited_once_with(
        settings.ROOMS_CACHE_PREFIX,
        f"{settings.ROOM_CACHE_PREFIX}:2",
        f"{settings.ROOM_CACHE_PREFIX}:5",
    )


@pytest.mark.asyncio
async def test_set_categories_invalidates_room_cache(deps):
    service, room_repo, redis = deps
    room_repo.get_by_id.return_value = {"id": 7, "name": "Кухня", "sort_order": 1}
    room_repo.get_room_category_ids.return_value = []

    await service.set_categories(7, [])

    redis.delete.assert_awaited_once_with(
        settings.ROOMS_CACHE_PREFIX, f"{settings.ROOM_CACHE_PREFIX}:7"
    )
