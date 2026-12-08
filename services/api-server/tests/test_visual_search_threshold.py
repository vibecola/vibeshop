from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.models.visual_search import VisualSearchThresholdUpdateRequest
from app.repositories.visual_search import (
    FIND_SIMILAR_SQL,
    GET_SIMILARITY_THRESHOLD_SQL,
    UPSERT_SIMILARITY_THRESHOLD_SQL,
    VisualSearchRepository,
)
from app.routers.admin import get_visual_search_admin_service, router
from app.services.visual_search import VisualSearchService
from app.utils.admin_auth import require_admin


def test_find_similar_sql_filters_by_similarity_before_limit():
    assert "CROSS JOIN mydb.visual_search_settings vss" in FIND_SIMILAR_SQL
    assert "vss.similarity_threshold_percent::double precision / 100.0" in FIND_SIMILAR_SQL
    assert "LIMIT $3" in FIND_SIMILAR_SQL


@pytest.mark.asyncio
async def test_repository_reads_similarity_threshold_with_audit_fields():
    updated_at = datetime.now(UTC)
    pool = AsyncMock()
    pool.fetchrow.return_value = {
        "similarity_threshold_percent": Decimal("67.50"),
        "updated_by": 12,
        "updated_at": updated_at,
    }
    repo = VisualSearchRepository(pool)

    result = await repo.get_similarity_threshold()

    assert result == {
        "similarity_threshold_percent": Decimal("67.50"),
        "updated_by": 12,
        "updated_at": updated_at,
    }
    pool.fetchrow.assert_awaited_once_with(GET_SIMILARITY_THRESHOLD_SQL)


@pytest.mark.asyncio
async def test_repository_updates_similarity_threshold():
    pool = AsyncMock()
    pool.fetchrow.return_value = {
        "similarity_threshold_percent": Decimal("72.25"),
        "updated_by": 8,
        "updated_at": datetime.now(UTC),
    }
    repo = VisualSearchRepository(pool)

    result = await repo.update_similarity_threshold(
        similarity_threshold_percent=72.25,
        updated_by=8,
    )

    assert float(result["similarity_threshold_percent"]) == 72.25
    pool.fetchrow.assert_awaited_once_with(
        UPSERT_SIMILARITY_THRESHOLD_SQL,
        72.25,
        8,
    )


@pytest.mark.parametrize("value", [-0.01, 100.01])
def test_threshold_request_rejects_out_of_range_values(value):
    with pytest.raises(ValidationError):
        VisualSearchThresholdUpdateRequest(similarity_threshold_percent=value)


@pytest.fixture
def admin_threshold_app():
    application = FastAPI()
    service = AsyncMock(spec=VisualSearchService)
    service.get_similarity_threshold.return_value = {
        "similarity_threshold_percent": 65.0,
        "updated_by": 3,
        "updated_at": None,
    }
    service.update_similarity_threshold.return_value = {
        "similarity_threshold_percent": 71.5,
        "updated_by": 9,
        "updated_at": None,
    }
    application.include_router(router)
    application.dependency_overrides[get_visual_search_admin_service] = lambda: service
    application.dependency_overrides[require_admin] = lambda: {
        "id": 9,
        "user_type": "admin",
    }
    return application, service


@pytest.mark.asyncio
async def test_admin_can_get_and_update_similarity_threshold(admin_threshold_app):
    application, service = admin_threshold_app
    async with AsyncClient(
        transport=ASGITransport(app=application),
        base_url="http://test",
    ) as client:
        get_response = await client.get("/admin/visual-search/similarity-threshold")
        put_response = await client.put(
            "/admin/visual-search/similarity-threshold",
            json={"similarity_threshold_percent": 71.5},
        )

    assert get_response.status_code == 200
    assert get_response.json()["similarity_threshold_percent"] == 65.0
    assert put_response.status_code == 200
    assert put_response.json()["similarity_threshold_percent"] == 71.5
    service.update_similarity_threshold.assert_awaited_once_with(
        similarity_threshold_percent=71.5,
        admin_id=9,
    )


def test_migration_creates_singleton_threshold_setting():
    sql = Path("migrations/128_visual_search_similarity_threshold.sql").read_text(
        encoding="utf-8"
    )
    assert "CREATE TABLE mydb.visual_search_settings" in sql
    assert "CHECK (similarity_threshold_percent BETWEEN 0 AND 100)" in sql
    assert "VALUES (TRUE, 0)" in sql
