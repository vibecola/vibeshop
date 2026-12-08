"""Фоновые проходы: полный пересчёт заполненности, показы/открытия из аналитики."""
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.feed import ProjectFacts
from app.services.feed.loops import refresh_project_quality, refresh_project_stats


@pytest.mark.asyncio
async def test_refresh_quality_writes_every_project():
    repo = MagicMock()
    repo.list_all_project_facts = AsyncMock(return_value=[
        (1, ProjectFacts(600, 6, 4, 1, 1, 3)),
        (2, ProjectFacts(0, 0, 0, 0, 0, 0)),
    ])
    repo.upsert_quality = AsyncMock()
    with patch("app.services.feed.loops.FeedRepository", return_value=repo):
        written = await refresh_project_quality(MagicMock())
    assert written == 2
    first = repo.upsert_quality.await_args_list[0].args
    assert first[:3] == ("project", 1, 100.0)
    second = repo.upsert_quality.await_args_list[1].args
    assert second[:3] == ("project", 2, 0.0)


@pytest.mark.asyncio
async def test_refresh_stats_zeroes_objects_missing_from_analytics():
    repo = MagicMock()
    repo.list_public_project_ids = AsyncMock(return_value=[1, 2, 3])
    repo.upsert_stats_many = AsyncMock()
    top = AsyncMock(return_value=[
        {"entity_id": 1, "metrics": {"card_impressions": 120, "views": 7}},
        {"entity_id": 3, "metrics": {"card_impressions": 5, "views": 0}},
    ])
    with patch("app.services.feed.loops.FeedRepository", return_value=repo), \
         patch("app.services.feed.loops.analytics_client.top", top):
        written = await refresh_project_stats(MagicMock(), today=datetime(2026, 9, 10, tzinfo=UTC).date())
    assert written == 3
    rows = repo.upsert_stats_many.await_args.args[1]
    assert sorted(rows) == [(1, 120, 7, 0), (2, 0, 0, 0), (3, 5, 0, 0)]
    kwargs = top.await_args.kwargs
    assert kwargs["entity_type"] == "project" and kwargs["entity_ids"] == [1, 2, 3]
    assert kwargs["date_to"] == "2026-09-10" and kwargs["date_from"] == "2026-08-12"
    assert kwargs["sort"] == "card_impressions" and kwargs["limit"] == 3


@pytest.mark.asyncio
async def test_refresh_stats_with_no_projects_skips_analytics():
    repo = MagicMock()
    repo.list_public_project_ids = AsyncMock(return_value=[])
    repo.upsert_stats_many = AsyncMock()
    top = AsyncMock()
    with patch("app.services.feed.loops.FeedRepository", return_value=repo), \
         patch("app.services.feed.loops.analytics_client.top", top):
        assert await refresh_project_stats(MagicMock()) == 0
    top.assert_not_awaited()


@pytest.mark.asyncio
async def test_refresh_stats_analytics_failure_propagates_for_loop_to_log():
    repo = MagicMock()
    repo.list_public_project_ids = AsyncMock(return_value=[1])
    with patch("app.services.feed.loops.FeedRepository", return_value=repo), \
         patch("app.services.feed.loops.analytics_client.top", AsyncMock(side_effect=RuntimeError("down"))):
        with pytest.raises(RuntimeError):
            await refresh_project_stats(MagicMock())
