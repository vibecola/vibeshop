from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.typesense_synonyms import TypesenseSynonymSyncResponse
from app.services.typesense_synonyms import TypesenseSynonymService


@pytest.fixture
def admin_client():
    from fastapi.testclient import TestClient

    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis
    from app.routers.admin import get_typesense_synonym_service
    from app.utils.security import get_current_user_optional

    pool = MagicMock()
    pool.close = AsyncMock()
    redis = AsyncMock()
    redis.aclose = AsyncMock()
    service = AsyncMock(spec=TypesenseSynonymService)

    async def admin_user(request=None):
        return {"id": 7, "username": "admin", "user_type": "admin"}

    app.dependency_overrides[get_db_pool] = lambda: pool
    app.dependency_overrides[get_redis] = lambda: redis
    app.dependency_overrides[get_typesense_synonym_service] = lambda: service
    app.dependency_overrides[get_current_user_optional] = admin_user

    with (
        patch("app.main.connect_db", AsyncMock(return_value=pool)),
        patch("app.main.create_redis_pool", AsyncMock(return_value=redis)),
        TestClient(app) as client,
    ):
        yield client, service

    app.dependency_overrides.clear()


def test_put_synonym(admin_client):
    client, service = admin_client
    service.upsert.return_value = {
        "collection": "products",
        "name": "sofa",
        "value": {"synonyms": ["диван", "софа"]},
    }

    response = client.put(
        "/api/admin/typesense/synonyms/products/sofa",
        json={"value": {"synonyms": ["диван", "софа"]}},
    )

    assert response.status_code == 200
    service.upsert.assert_awaited_once_with(
        "products",
        "sofa",
        {"synonyms": ["диван", "софа"]},
        updated_by=7,
    )


def test_sync_passes_explicit_source_of_truth(admin_client):
    client, service = admin_client
    service.sync.return_value = TypesenseSynonymSyncResponse(
        collection="products", source="typesense", results=[]
    )

    response = client.post(
        "/api/admin/typesense/synonyms/products/sync",
        json={"source": "typesense", "delete_missing": True},
    )

    assert response.status_code == 200
    service.sync.assert_awaited_once_with(
        "products", source="typesense", delete_missing=True
    )


def test_unknown_collection_returns_422(admin_client):
    client, service = admin_client

    response = client.get("/api/admin/typesense/synonyms/unknown")

    assert response.status_code == 422
    service.list_synonyms.assert_not_awaited()


def test_invalid_single_multi_way_synonym_returns_422(admin_client):
    client, service = admin_client

    response = client.put(
        "/api/admin/typesense/synonyms/products/sofa",
        json={"value": {"synonyms": ["диван"]}},
    )

    assert response.status_code == 422
    service.upsert.assert_not_awaited()


def test_put_external_synonym_set_item(admin_client):
    client, service = admin_client
    service.upsert_set_item.return_value = {
        "collection": "products",
        "name": "furniture",
        "value": {"synonyms": ["table", "desk"]},
        "in_db": False,
        "in_typesense": True,
        "typesense_set": "shared-set",
    }

    response = client.put(
        "/api/admin/typesense/synonym-sets/shared-set/items/furniture",
        json={"value": {"synonyms": ["table", "desk"]}},
    )

    assert response.status_code == 200
    service.upsert_set_item.assert_awaited_once_with(
        "shared-set", "furniture", {"synonyms": ["table", "desk"]}
    )


def test_bind_external_synonym_set_to_collection(admin_client):
    client, service = admin_client
    service.set_collection_link.return_value = ["existing-set", "shared-set"]

    response = client.post(
        "/api/admin/typesense/synonym-sets/shared-set/collections/products"
    )

    assert response.status_code == 200
    assert response.json()["linked"] is True
    service.set_collection_link.assert_awaited_once_with(
        "shared-set", "products", linked=True
    )


def test_unbind_external_synonym_set_from_collection(admin_client):
    client, service = admin_client
    service.set_collection_link.return_value = ["existing-set"]

    response = client.delete(
        "/api/admin/typesense/synonym-sets/shared-set/collections/products"
    )

    assert response.status_code == 200
    assert response.json()["linked"] is False
    service.set_collection_link.assert_awaited_once_with(
        "shared-set", "products", linked=False
    )
