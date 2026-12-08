"""Репозиторий ленты: фильтры публичности в SQL, порядок карточек по списку id, upsert."""
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.feed import ProjectFacts
from app.repositories.feed import FeedRepository
from app.services.feed.quality import recompute_project_quality


def make_pool(fetch=None, fetchrow=None):
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=fetch or [])
    pool.fetchrow = AsyncMock(return_value=fetchrow)
    pool.execute = AsyncMock()
    pool.executemany = AsyncMock()
    return pool


@pytest.mark.asyncio
async def test_candidates_sql_filters_public_only():
    pool = make_pool()
    await FeedRepository(pool).list_project_candidates(project_type="design_project", is_idea=False)
    sql = pool.fetch.await_args.args[0]
    assert "i.deleted_at IS NULL" in sql
    assert "i.is_active" in sql and "i.is_published" in sql
    assert "created_by_admin" in sql and "is_verified" in sql
    assert "mydb.feed_object_stats" in sql
    assert pool.fetch.await_args.args[1:] == ("design_project", False)


@pytest.mark.asyncio
async def test_candidates_for_ideas_ignore_type():
    pool = make_pool()
    await FeedRepository(pool).list_project_candidates(project_type=None, is_idea=True)
    assert pool.fetch.await_args.args[1:] == (None, True)


@pytest.mark.asyncio
async def test_cards_keep_requested_order_and_drop_unknown():
    rows = [
        {"id": 2, "name": "B", "images": [], "attributes": [], "product_count": 0},
        {"id": 5, "name": "E", "images": [], "attributes": [], "product_count": 0},
    ]
    pool = make_pool(fetch=rows)
    cards = await FeedRepository(pool).get_project_cards([5, 9, 2])
    assert [c["id"] for c in cards] == [5, 2]
    assert pool.fetch.await_args.args[1] == [5, 9, 2]


@pytest.mark.asyncio
async def test_cards_sql_filters_public_only():
    """Карточка ушедшего с публикации проекта не должна доскроллиться до клиента
    в рамках TTL снимка — предикат тот же, что у кандидатов."""
    pool = make_pool()
    await FeedRepository(pool).get_project_cards([5])
    sql = pool.fetch.await_args.args[0]
    assert "i.deleted_at IS NULL" in sql
    assert "i.is_active" in sql and "i.is_published" in sql
    assert "created_by_admin" in sql and "is_verified" in sql
    assert "mydb.users u" in sql
    assert "u.deleted_at IS NULL" in sql


@pytest.mark.asyncio
async def test_cards_with_empty_ids_skip_db():
    pool = make_pool()
    assert await FeedRepository(pool).get_project_cards([]) == []
    pool.fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_public_ids_sql_matches_the_candidates_guard():
    """Оба запроса отвечают на один вопрос «публичен ли проект» и обязаны сходиться:
    удалённый пользователь специалиста исключает проект в обоих."""
    pool = make_pool()
    await FeedRepository(pool).list_public_project_ids()
    sql = pool.fetch.await_args.args[0]
    assert "i.deleted_at IS NULL" in sql
    assert "mydb.users u" in sql
    assert "u.deleted_at IS NULL" in sql
    assert "s.deleted_at IS NULL" in sql


@pytest.mark.asyncio
async def test_all_project_facts_skips_deleted_projects_and_products():
    pool = make_pool(fetch=[
        {"id": 4, "description_len": 0, "image_count": 0, "attribute_count": 0,
         "technology_count": 0, "plan_count": 0, "product_count": 0},
    ])
    facts = await FeedRepository(pool).list_all_project_facts()
    assert facts == [(4, ProjectFacts(0, 0, 0, 0, 0, 0))]
    sql = pool.fetch.await_args.args[0]
    assert "i.deleted_at IS NULL" in sql
    assert "pr.deleted_at IS NULL" in sql


@pytest.mark.asyncio
async def test_facts_row_maps_to_dataclass():
    row = {"id": 7, "description_len": 120, "image_count": 3, "attribute_count": 1,
           "technology_count": 0, "plan_count": 1, "product_count": 2}
    pool = make_pool(fetchrow=row)
    facts = await FeedRepository(pool).get_project_facts(7)
    assert facts == ProjectFacts(120, 3, 1, 0, 1, 2)


@pytest.mark.asyncio
async def test_facts_missing_project_is_none():
    pool = make_pool(fetchrow=None)
    assert await FeedRepository(pool).get_project_facts(404) is None


@pytest.mark.asyncio
async def test_upsert_quality_uses_on_conflict():
    pool = make_pool()
    await FeedRepository(pool).upsert_quality("project", 7, 42.5, {"images": 15.0}, 1)
    sql = pool.execute.await_args.args[0]
    assert "ON CONFLICT (entity_type, entity_id)" in sql
    assert pool.execute.await_args.args[1:4] == ("project", 7, 42.5)


@pytest.mark.asyncio
async def test_upsert_stats_many_is_one_executemany():
    pool = make_pool()
    await FeedRepository(pool).upsert_stats_many("project", [(1, 10, 2, 0), (2, 0, 0, 0)])
    pool.executemany.assert_awaited_once()
    assert pool.executemany.await_args.args[1] == [("project", 1, 10, 2, 0), ("project", 2, 0, 0, 0)]


@pytest.mark.asyncio
async def test_upsert_stats_many_empty_skips_db():
    pool = make_pool()
    await FeedRepository(pool).upsert_stats_many("project", [])
    pool.executemany.assert_not_awaited()


@pytest.mark.asyncio
async def test_recompute_project_quality_writes_score():
    row = {"id": 7, "description_len": 600, "image_count": 6, "attribute_count": 4,
           "technology_count": 1, "plan_count": 1, "product_count": 3}
    pool = make_pool(fetchrow=row)
    await recompute_project_quality(pool, 7)
    args = pool.execute.await_args.args
    assert args[1:4] == ("project", 7, 100.0)


@pytest.mark.asyncio
async def test_recompute_project_quality_skips_missing():
    pool = make_pool(fetchrow=None)
    await recompute_project_quality(pool, 7)
    pool.execute.assert_not_awaited()
