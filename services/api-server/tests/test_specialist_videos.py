"""Видео специалиста в публичной карточке GET /specialists/{ref}."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.database import get_db_pool
from app.main import app
from app.repositories.specialists import SpecialistRepository
from app.utils.short_code import build_share_url

SPECIALIST = {
    "id": 7,
    "user_id": 42,
    "owner_deleted_at": None,
    "role": "expert",
    "full_name": "Анна Иванова",
    "experience_years": 5,
    "is_active": True,
    "is_verified": True,
    "is_published": True,
}

VIDEO_ROW = {
    "id": 31,
    "title": "Кухня в сталинке",
    "description": "Обзор проекта",
    "poster_url": "https://storage.example/video-posts/31/poster_1.webp",
    "duration_seconds": 42,
    "width": 1080,
    "height": 1920,
    "created_at": datetime(2026, 10, 1, 12, 0, tzinfo=UTC),
}


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: MagicMock()
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.pop(get_db_pool, None)


def _get_card(client, videos=None, specialist=None):
    with (
        patch.object(SpecialistRepository, "get_by_id", AsyncMock(return_value=dict(specialist or SPECIALIST))),
        patch.object(SpecialistRepository, "get_published_videos", AsyncMock(return_value=videos or [])) as fetch,
    ):
        return client.get("/api/specialists/7"), fetch


def test_card_lists_specialist_videos(client):
    response, fetch = _get_card(client, videos=[VIDEO_ROW])

    assert response.status_code == 200
    video = response.json()["videos"][0]
    assert video["id"] == 31
    assert video["title"] == "Кухня в сталинке"
    assert video["poster_url"] == VIDEO_ROW["poster_url"]
    assert video["duration_seconds"] == 42
    assert (video["width"], video["height"]) == (1080, 1920)
    assert video["share_url"] == build_share_url("video", 31)
    fetch.assert_awaited_once_with(7)


def test_card_without_videos_returns_empty_list(client):
    response, _ = _get_card(client)

    assert response.status_code == 200
    assert response.json()["videos"] == []


def test_card_never_exposes_hls_address(client):
    """Манифест выдаёт только /video-posts/{id}/playlist: там встанет преролл."""
    row = {**VIDEO_ROW, "hls_master_url": "https://storage.example/video-posts/31/hls/master.m3u8"}

    response, _ = _get_card(client, videos=[row])

    assert "hls" not in response.text


def test_deleted_owner_card_does_not_read_videos(client):
    deleted = {**SPECIALIST, "owner_deleted_at": datetime(2026, 10, 1, tzinfo=UTC)}

    response, fetch = _get_card(client, specialist=deleted)

    assert response.status_code == 404
    fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_query_takes_only_this_specialists_public_videos():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[VIDEO_ROW])

    rows = await SpecialistRepository(pool).get_published_videos(7)

    assert rows == [VIDEO_ROW]
    sql, specialist_id = pool.fetch.await_args.args
    assert specialist_id == 7
    # id компаний и специалистов из разных последовательностей: без типа в
    # карточку попали бы чужие ролики.
    assert "author_type = 'specialist'" in sql
    assert "author_id = $1" in sql
    assert "v.status = 'ready' AND v.is_verified AND v.is_active" in sql
    assert "deleted_at IS NULL" in sql
    assert "hls_master_url" not in sql
