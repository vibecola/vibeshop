from unittest.mock import AsyncMock, MagicMock

import pytest

from app.exceptions import ValidationError
from app.services.room_mcp import RoomMcpService


@pytest.fixture
def deps():
    room_repo = AsyncMock()
    category_repo = MagicMock()
    mcp_repo = AsyncMock()
    redis = AsyncMock()
    redis.get.return_value = None
    service = RoomMcpService(room_repo, category_repo, mcp_repo, redis)
    return service, room_repo, mcp_repo


@pytest.mark.asyncio
async def test_catalog_builds_paths_and_subtree(deps):
    service, _, mcp_repo = deps
    mcp_repo.get_catalog_rows.return_value = [
        {
            "id": 1,
            "name": "Furniture",
            "parent_id": None,
            "sort_order": 0,
            "direct_product_count": 0,
            "subtree_product_count": 5,
        },
        {
            "id": 2,
            "name": "Beds",
            "parent_id": 1,
            "sort_order": 0,
            "direct_product_count": 5,
            "subtree_product_count": 5,
        },
    ]
    result = await service.get_catalog()
    root = result["categories"][0]
    assert root["path"] == "Furniture"
    assert root["is_leaf"] is False
    assert root["subcategories"][0]["path"] == "Furniture / Beds"


@pytest.mark.asyncio
async def test_preview_add_returns_normalized_diff_and_exact_impact(deps):
    service, room_repo, mcp_repo = deps
    room_repo.get_by_id.return_value = {"id": 1, "name": "Bedroom"}
    room_repo.get_room_category_ids.return_value = [10]
    mcp_repo.get_category_states.return_value = [
        {"id": 10, "name": "Beds", "is_verified": True},
        {"id": 20, "name": "Lamps", "is_verified": True},
    ]
    mcp_repo.find_ancestor_conflicts.return_value = []
    mcp_repo.get_product_impact.return_value = {"before": 10, "after": 14, "added": 5, "removed": 1}
    mcp_repo.get_linked_rooms.return_value = []
    result = await service.preview_change(1, "add", [10, 20, 20])
    assert result["after"] == [10, 20]
    assert result["added"] == [20]
    assert result["already_present"] == [10]
    assert result["product_impact"]["removed"] == 1


@pytest.mark.asyncio
async def test_preview_rejects_ancestor_conflict(deps):
    service, room_repo, mcp_repo = deps
    room_repo.get_by_id.return_value = {"id": 1, "name": "Bedroom"}
    room_repo.get_room_category_ids.return_value = []
    mcp_repo.get_category_states.return_value = [
        {"id": item, "name": str(item), "is_verified": True}
        for item in (10, 20)
    ]
    mcp_repo.find_ancestor_conflicts.return_value = [
        {"category_id": 20, "ancestor_id": 10, "ancestor_name": "Furniture"}
    ]
    with pytest.raises(ValidationError):
        await service.preview_change(1, "set", [10, 20])


@pytest.mark.asyncio
async def test_apply_uses_room_service_set_for_remove_and_schedules_sync(deps):
    service, _, _ = deps
    service.preview_change = AsyncMock(
        return_value={
            "operation": "remove",
            "room_id": 1,
            "before": [10, 20],
            "after": [10],
            "sync_scheduled": False,
        }
    )
    service.room_service = AsyncMock()
    result = await service.apply_change(1, "remove", [20])
    service.room_service.set_categories.assert_awaited_once_with(1, [10])
    assert result["sync_scheduled"] is True
