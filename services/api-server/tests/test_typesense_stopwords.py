from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.exceptions import TypesensePushError
from app.models.typesense_stopwords import (
    TypesenseStopwordSet,
    TypesenseStopwordSyncResponse,
    TypesenseStopwordUpsert,
)
from app.routers import admin
from app.services.typesense_stopwords import TypesenseStopwordService
from app.utils.admin_auth import require_admin


def _client_with_stopwords() -> Mock:
    client = Mock()
    client.stopwords = MagicMock()
    client.stopwords.retrieve.return_value = {
        "stopwords": [
            {"id": "ru-common", "stopwords": ["i", "v"], "locale": "ru"}
        ]
    }
    client.stopwords.upsert.return_value = {
        "id": "ru-common",
        "stopwords": ["i", "v"],
        "locale": "ru",
    }
    client.stopwords["ru-common"].delete.return_value = {"id": "ru-common"}
    return client


def _repo_with_synced_row() -> AsyncMock:
    repo = AsyncMock()
    repo.list_all.return_value = [
        {
            "name": "ru-common",
            "value": {"stopwords": ["и", "в"], "locale": "ru"},
            "typesense_value": {
                "stopwords": ["i", "v"],
                "locale": "ru",
            },
        }
    ]
    repo.get.return_value = repo.list_all.return_value[0]
    repo.upsert.return_value = repo.list_all.return_value[0]
    repo.mark_synced.return_value = True
    repo.delete.return_value = True
    return repo


@pytest.mark.asyncio
async def test_list_preserves_db_words_and_compares_typesense_snapshot():
    repo = _repo_with_synced_row()
    service = TypesenseStopwordService(
        repo, client_factory=lambda: _client_with_stopwords()
    )

    rows = await service.list_all(source="both")

    assert rows[0].stopwords == ["и", "в"]
    assert rows[0].in_db is True
    assert rows[0].in_typesense is True
    assert rows[0].values_match is True


@pytest.mark.asyncio
async def test_upsert_stores_original_then_records_normalized_snapshot():
    repo = _repo_with_synced_row()
    client = _client_with_stopwords()
    service = TypesenseStopwordService(repo, client_factory=lambda: client)
    value = {"stopwords": ["и", "в"], "locale": "ru"}

    result = await service.upsert("ru-common", value, updated_by=7)

    assert result.stopwords == ["и", "в"]
    assert result.values_match is True
    repo.upsert.assert_awaited_once_with("ru-common", value, updated_by=7)
    repo.mark_synced.assert_awaited_once_with(
        "ru-common",
        value,
        {"stopwords": ["i", "v"], "locale": "ru"},
    )


@pytest.mark.asyncio
async def test_upsert_keeps_db_value_when_typesense_push_fails():
    repo = _repo_with_synced_row()
    client = _client_with_stopwords()
    client.stopwords.upsert.side_effect = RuntimeError("offline")
    service = TypesenseStopwordService(repo, client_factory=lambda: client)

    with pytest.raises(TypesensePushError):
        await service.upsert(
            "ru-common",
            {"stopwords": ["и"], "locale": "ru"},
            updated_by=7,
        )

    repo.upsert.assert_awaited_once()
    repo.mark_synced.assert_not_awaited()


@pytest.mark.asyncio
async def test_sync_db_to_typesense_updates_and_deletes_missing():
    repo = _repo_with_synced_row()
    repo.list_all.return_value[0]["typesense_value"] = None
    client = _client_with_stopwords()
    client.stopwords.retrieve.return_value["stopwords"].append(
        {"id": "ts-only", "stopwords": ["the"], "locale": "en"}
    )
    service = TypesenseStopwordService(repo, client_factory=lambda: client)

    result = await service.sync(source="db", delete_missing=True)

    assert result.total_upserted == 1
    assert result.total_deleted == 1
    repo.mark_synced.assert_awaited_once()
    client.stopwords["ts-only"].delete.assert_called_once_with()


@pytest.mark.asyncio
async def test_sync_typesense_to_db_imports_and_deletes_missing():
    repo = _repo_with_synced_row()
    repo.list_all.return_value.append(
        {
            "name": "db-only",
            "value": {"stopwords": ["ли"]},
            "typesense_value": None,
        }
    )
    client = _client_with_stopwords()
    repo.list_all.return_value[0]["typesense_value"] = None
    service = TypesenseStopwordService(repo, client_factory=lambda: client)

    result = await service.sync(source="typesense", delete_missing=True)

    assert result.total_upserted == 1
    assert result.total_deleted == 1
    repo.upsert.assert_awaited_once_with(
        "ru-common",
        {"stopwords": ["i", "v"], "locale": "ru"},
        updated_by=None,
        typesense_value={"stopwords": ["i", "v"], "locale": "ru"},
    )
    repo.delete.assert_awaited_once_with("db-only")


def test_stopword_payload_validation_and_iso_locale():
    payload = TypesenseStopwordUpsert(
        stopwords=["  и ", "в"], locale="ru"
    )
    assert payload.stopwords == ["и", "в"]
    assert TypesenseStopwordUpsert(stopwords=["the"], locale="en").locale == "en"

    with pytest.raises(ValueError):
        TypesenseStopwordUpsert(stopwords=["и", " и "])


@pytest.fixture
def api():
    app = FastAPI()
    app.include_router(admin.router)
    service = AsyncMock()
    row = TypesenseStopwordSet(
        id="ru-common",
        stopwords=["и", "в"],
        locale="ru",
        in_db=True,
        in_typesense=True,
        values_match=True,
    )
    service.list_all.return_value = [row]
    service.get.return_value = row
    service.upsert.return_value = row
    service.delete.return_value = True
    service.sync.return_value = TypesenseStopwordSyncResponse(
        source="db", results=[]
    )
    app.dependency_overrides[admin.get_typesense_stopword_service] = lambda: service
    app.dependency_overrides[require_admin] = lambda: {
        "id": 1,
        "user_type": "admin",
    }
    return app, service


@pytest.mark.asyncio
async def test_admin_stopword_routes_cover_crud_and_sync(api):
    app, service = api
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        listed = await client.get("/admin/typesense/stopwords?source=both")
        fetched = await client.get("/admin/typesense/stopwords/ru-common")
        saved = await client.put(
            "/admin/typesense/stopwords/ru-common",
            json={"stopwords": ["и", "в"], "locale": "ru"},
        )
        synced = await client.post(
            "/admin/typesense/stopwords/sync",
            json={"source": "db", "delete_missing": True},
        )
        deleted = await client.delete("/admin/typesense/stopwords/ru-common")

    assert listed.status_code == 200
    assert fetched.status_code == 200
    assert saved.status_code == 200
    assert synced.status_code == 200
    assert deleted.json() == {"deleted": "ru-common"}
    service.list_all.assert_awaited_once_with(source="both")
    service.upsert.assert_awaited_once_with(
        "ru-common",
        {"stopwords": ["и", "в"], "locale": "ru"},
        updated_by=1,
    )
    service.sync.assert_awaited_once_with(source="db", delete_missing=True)


@pytest.mark.asyncio
async def test_admin_stopword_route_requires_admin():
    app = FastAPI()
    app.include_router(admin.router)
    app.dependency_overrides[admin.get_typesense_stopword_service] = (
        lambda: AsyncMock()
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/admin/typesense/stopwords")

    assert response.status_code == 401


def test_stopword_migration_has_original_and_normalized_values():
    sql = Path("migrations/149_typesense_stopwords.sql").read_text(
        encoding="utf-8"
    )
    assert "CREATE TABLE mydb.typesense_stopwords" in sql
    assert "value            jsonb NOT NULL" in sql
    assert "typesense_value  jsonb" in sql