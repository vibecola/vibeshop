from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers.internal_room_mcp import get_service, require_admin_token, router


@pytest.fixture
def service() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def client(service: AsyncMock):
    test_app = FastAPI()
    test_app.include_router(router, prefix="/api")
    test_app.dependency_overrides[get_service] = lambda: service
    test_app.dependency_overrides[require_admin_token] = lambda: None
    with TestClient(test_app) as test_client:
        yield test_client


def _change(operation: str) -> dict:
    return {
        "ok": True,
        "operation": operation,
        "room_id": 1,
        "before": [10],
        "after": [20],
        "added": [20],
        "removed": [10],
        "already_present": [],
        "not_present": [],
        "product_impact": {"before": 3, "after": 5, "added": 2, "removed": 0},
        "warnings": [],
        "sync_scheduled": operation != "preview",
    }


def test_catalog_categories_endpoint(client: TestClient, service: AsyncMock):
    service.get_catalog.return_value = {
        "categories": [
            {
                "id": 1,
                "name": "Furniture",
                "parent_id": None,
                "path": "Furniture",
                "is_leaf": True,
                "direct_product_count": 2,
                "subtree_product_count": 5,
                "subcategories": [],
            }
        ]
    }
    response = client.get("/api/internal/mcp/catalog/categories?include_empty=false")
    assert response.status_code == 200
    assert response.json()["categories"][0]["subtree_product_count"] == 5
    service.get_catalog.assert_awaited_once_with(False)


def test_inspect_category_endpoint(client: TestClient, service: AsyncMock):
    category = {
        "id": 2,
        "name": "Beds",
        "parent_id": 1,
        "path": "Furniture / Beds",
        "is_leaf": True,
        "direct_product_count": 4,
        "subtree_product_count": 4,
        "subcategories": [],
    }
    service.inspect_category.return_value = {
        "category": category,
        "attributes": ["Size"],
        "sample_products": [],
        "linked_rooms": [{"id": 1, "name": "Bedroom"}],
    }
    response = client.get("/api/internal/mcp/catalog/categories/2/inspect?sample_limit=5")
    assert response.status_code == 200
    assert response.json()["category"]["path"] == "Furniture / Beds"
    service.inspect_category.assert_awaited_once_with(2, include_descendants=True, sample_limit=5)


def test_category_products_endpoint(client: TestClient, service: AsyncMock):
    service.list_category_products.return_value = {
        "items": [],
        "total": 0,
        "limit": 20,
        "offset": 0,
        "next_offset": None,
    }
    response = client.get("/api/internal/mcp/catalog/categories/2/products?search=bed")
    assert response.status_code == 200
    service.list_category_products.assert_awaited_once_with(
        2, include_descendants=True, limit=20, offset=0, search="bed"
    )


def test_rooms_endpoints(client: TestClient, service: AsyncMock):
    room = {
        "id": 1,
        "name": "Bedroom",
        "sort_order": 0,
        "image_url": None,
        "thumbnail_url": None,
        "categories": [],
        "effective_product_count": 0,
    }
    service.list_rooms.return_value = {"rooms": [room]}
    service.get_room_categories.return_value = {"room": room, "category_ids": []}
    assert client.get("/api/internal/mcp/rooms").status_code == 200
    response = client.get("/api/internal/mcp/rooms/1/categories")
    assert response.status_code == 200
    assert response.json()["room"]["name"] == "Bedroom"


def test_preview_endpoint(client: TestClient, service: AsyncMock):
    payload = _change("set")
    payload["sync_scheduled"] = False
    service.preview_change.return_value = payload
    response = client.post(
        "/api/internal/mcp/rooms/1/categories/preview",
        json={"operation": "set", "category_ids": [20]},
    )
    assert response.status_code == 200
    assert response.json()["sync_scheduled"] is False
    service.preview_change.assert_awaited_once_with(1, "set", [20])


@pytest.mark.parametrize(
    ("method", "operation", "body"),
    [
        ("put", "set", {"category_ids": [20]}),
        ("post", "add", {"category_ids": [20]}),
        ("delete", "remove", {"category_ids": [20]}),
    ],
)
def test_write_endpoints(
    client: TestClient,
    service: AsyncMock,
    method: str,
    operation: str,
    body: dict,
):
    service.apply_change.return_value = _change(operation)
    response = client.request(method, "/api/internal/mcp/rooms/1/categories", json=body)
    assert response.status_code == 200
    assert response.json()["operation"] == operation
    service.apply_change.assert_awaited_once_with(1, operation, [20])


def test_admin_token_is_required():
    test_app = FastAPI()
    test_app.include_router(router, prefix="/api")
    with TestClient(test_app) as client:
        response = client.get("/api/internal/mcp/rooms")
    assert response.status_code == 403
