from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.exceptions import SegmentNotFound
from app.models.specialists import SegmentReorderItem, SegmentUpdate
from app.repositories.specialists import SpecialistRepository
from app.routers.specialists import get_specialist_service, router
from app.services.specialists import SpecialistService
from app.utils import security
from app.utils.slug import generate_unique_slug


@pytest.fixture
def segment_api():
    service = MagicMock(spec=SpecialistService)
    service.update_segment = AsyncMock(
        return_value={"id": 3, "slug": "premium-plyus", "name": "Премиум плюс"}
    )

    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_specialist_service] = lambda: service
    application.dependency_overrides[security.get_current_user] = lambda: {
        "id": 1,
        "user_type": "admin",
    }

    with TestClient(application) as client:
        yield client, service, application


def test_admin_can_update_segment(segment_api):
    client, service, _ = segment_api

    response = client.patch(
        "/specialists/segments/3",
        json={"name": "Премиум плюс"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "id": 3,
        "slug": "premium-plyus",
        "name": "Премиум плюс",
        "sort_order": 0,
    }
    service.update_segment.assert_awaited_once_with(
        3,
        SegmentUpdate(name="Премиум плюс"),
    )


def test_non_admin_cannot_update_segment(segment_api):
    client, service, application = segment_api
    application.dependency_overrides[security.get_current_user] = lambda: {
        "id": 2,
        "user_type": "specialist",
    }

    response = client.patch(
        "/specialists/segments/3",
        json={"name": "Премиум плюс"},
    )

    assert response.status_code == 403
    service.update_segment.assert_not_awaited()


def test_update_segment_returns_not_found(segment_api):
    client, service, _ = segment_api
    service.update_segment.side_effect = SegmentNotFound("Сегмент с ID 999 не найден")

    response = client.patch(
        "/specialists/segments/999",
        json={"name": "Премиум плюс"},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Сегмент с ID 999 не найден"}


@pytest.mark.parametrize("payload", [{}, {"name": ""}, {"name": "x" * 121}])
def test_update_segment_validates_name(segment_api, payload):
    client, service, _ = segment_api

    response = client.patch("/specialists/segments/3", json=payload)

    assert response.status_code == 422
    service.update_segment.assert_not_awaited()


@pytest.mark.asyncio
async def test_service_updates_segment_and_schedules_typesense_sync():
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_segment_by_id = AsyncMock(
        return_value={"id": 3, "slug": "premium", "name": "Премиум"}
    )
    repo.get_specialist_ids_by_segment = AsyncMock(return_value=[7, 8])
    repo.update_segment = AsyncMock(
        return_value={"id": 3, "slug": "premium-plyus", "name": "Премиум плюс"}
    )
    service = SpecialistService(repo)
    scheduled = []

    def capture_task(coroutine):
        scheduled.append(coroutine)
        coroutine.close()
        return MagicMock()

    with (
        patch(
            "app.services.specialists.generate_unique_slug",
            new=AsyncMock(return_value="premium-plyus"),
        ) as generate_slug,
        patch("app.services.specialists.ts_sync.schedule", side_effect=capture_task),
    ):
        result = await service.update_segment(3, SegmentUpdate(name="Премиум плюс"))

    assert result == {"id": 3, "slug": "premium-plyus", "name": "Премиум плюс"}
    generate_slug.assert_awaited_once_with(
        repo.pool,
        "segments",
        "Премиум плюс",
        exclude_id=3,
    )
    repo.update_segment.assert_awaited_once_with(
        3,
        slug="premium-plyus",
        name="Премиум плюс",
    )
    assert len(scheduled) == 1


@pytest.mark.asyncio
async def test_service_preserves_slug_when_name_is_unchanged():
    existing = {"id": 3, "slug": "premium", "name": "Премиум"}
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_segment_by_id = AsyncMock(return_value=existing)
    repo.update_segment = AsyncMock()
    repo.get_specialist_ids_by_segment = AsyncMock()
    service = SpecialistService(repo)

    with patch(
        "app.services.specialists.generate_unique_slug",
        new_callable=AsyncMock,
    ) as generate_slug:
        result = await service.update_segment(3, SegmentUpdate(name="Премиум"))

    assert result == existing
    generate_slug.assert_not_awaited()
    repo.update_segment.assert_not_awaited()
    repo.get_specialist_ids_by_segment.assert_not_awaited()


@pytest.mark.asyncio
async def test_service_rejects_missing_segment():
    repo = MagicMock()
    repo.get_segment_by_id = AsyncMock(return_value=None)
    service = SpecialistService(repo)

    with pytest.raises(SegmentNotFound, match="Сегмент с ID 999 не найден"):
        await service.update_segment(999, SegmentUpdate(name="Премиум плюс"))


@pytest.mark.asyncio
async def test_repository_updates_segment_with_parameterized_query():
    pool = MagicMock()
    pool.fetchrow = AsyncMock(
        return_value={"id": 3, "slug": "premium-plyus", "name": "Премиум плюс"}
    )
    repo = SpecialistRepository(pool)

    result = await repo.update_segment(
        3,
        slug="premium-plyus",
        name="Премиум плюс",
    )

    query, *params = pool.fetchrow.await_args.args
    assert "UPDATE mydb.segments" in query
    assert "slug = $1" in query
    assert "name = $2" in query
    assert "WHERE id = $3" in query
    assert params == ["premium-plyus", "Премиум плюс", 3]
    assert result == {"id": 3, "slug": "premium-plyus", "name": "Премиум плюс"}


@pytest.mark.asyncio
async def test_generate_unique_slug_excludes_current_record():
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=None)

    result = await generate_unique_slug(
        pool,
        "segments",
        "Premium",
        exclude_id=3,
    )

    query, *params = pool.fetchval.await_args.args
    assert "id <> $2" in query
    assert params == ["premium", 3]
    assert result == "premium"


def test_admin_can_reorder_segments(segment_api):
    client, service, _ = segment_api

    response = client.patch(
        "/specialists/segments/reorder",
        json=[
            {"id": 3, "sort_order": 0},
            {"id": 1, "sort_order": 1},
        ],
    )

    assert response.status_code == 204
    service.reorder_segments.assert_awaited_once_with(
        [
            SegmentReorderItem(id=3, sort_order=0),
            SegmentReorderItem(id=1, sort_order=1),
        ]
    )


@pytest.mark.asyncio
async def test_service_reorders_segments():
    repo = MagicMock()
    repo.reorder_segments = AsyncMock()
    service = SpecialistService(repo)

    await service.reorder_segments(
        [
            SegmentReorderItem(id=3, sort_order=0),
            SegmentReorderItem(id=1, sort_order=1),
        ]
    )

    repo.reorder_segments.assert_awaited_once_with(
        [
            {"id": 3, "sort_order": 0},
            {"id": 1, "sort_order": 1},
        ]
    )


@pytest.mark.asyncio
async def test_repository_lists_segments_by_sort_order():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])
    repo = SpecialistRepository(pool)

    assert await repo.list_segments() == []

    query = pool.fetch.await_args.args[0]
    assert "SELECT id, slug, name, sort_order" in query
    assert "ORDER BY sort_order, name, id" in query


@pytest.mark.asyncio
async def test_repository_creates_segment_at_end_by_default():
    pool = MagicMock()
    pool.fetchrow = AsyncMock(
        return_value={"id": 4, "slug": "premium", "name": "Premium", "sort_order": 3}
    )
    repo = SpecialistRepository(pool)

    result = await repo.create_segment("premium", "Premium")

    query, *params = pool.fetchrow.await_args.args
    assert "COALESCE(MAX(sort_order), -1) + 1" in query
    assert params == ["premium", "Premium", None]
    assert result["sort_order"] == 3


@pytest.mark.asyncio
async def test_repository_update_specialist_returns_segments():
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value={"id": 7, "full_name": "Expert"})
    pool.fetch = AsyncMock(
        side_effect=[
            [],
            [{"id": 3, "slug": "premium", "name": "Premium", "sort_order": 0}],
        ]
    )
    repo = SpecialistRepository(pool)

    result = await repo.update_specialist(7, {"full_name": "Expert"})

    assert result["segments"] == [
        {"id": 3, "slug": "premium", "name": "Premium", "sort_order": 0}
    ]
