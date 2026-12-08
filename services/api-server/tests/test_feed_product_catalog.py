"""Каталог ленты товаров в памяти: сборка, отбор раздела, кэш."""
import asyncio
import dataclasses
from collections import Counter
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.feed import product_catalog
from app.services.feed.product_catalog import ProductCatalogCache, build_catalog, select_scope

NOW = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)


def row(id, company, *, category=1, imp=0, views=0, cart=0, quality=50.0, nationwide=True, prio=None,
        discount=False, featured=False):
    return dict(id=id, company_id=company, category_id=category, created_at=NOW, priority_rank=prio,
                is_nationwide=nationwide, quality_score=quality, impressions_30d=imp, views_30d=views,
                cart_30d=cart, has_discount=discount, is_featured=featured)


def rows(company, count, start, **kw):
    return [row(start + i, company, **kw) for i in range(count)]


def catalog(items, cities=()):
    return build_catalog(items, [{"company_id": c, "city_id": city} for c, city in cities],
                         now=NOW, tau_days=45.0, ctr_smoothing=100, cart_smoothing=20)


def by_company(products):
    return Counter(p.company_id for p in products)


# --- сборка -----------------------------------------------------------------

def test_catalog_is_sorted_by_preliminary_score_then_id_desc():
    c = catalog([row(1, 1, quality=10), row(2, 1, quality=90), row(3, 1, quality=90)])
    assert [p.id for p in c.products] == [3, 2, 1]
    assert c.products[0].prelim > c.products[-1].prelim
    assert c.products[0].author_key == "company:1"


def test_zero_smoothing_in_env_does_not_break_the_build():
    """Формула делит на сглаживание у товара без статистики; 0 из env зажимается до 1."""
    got = build_catalog([row(1, 1)], [], now=NOW, tau_days=45.0, ctr_smoothing=0, cart_smoothing=0)
    assert len(got.products) == 1


# --- фильтры ----------------------------------------------------------------

def test_recommended_takes_everything_and_category_filters_to_the_subtree():
    c = catalog([row(1, 1, category=1), row(2, 1, category=2), row(3, 1, category=3)])
    assert {p.id for p in select_scope(c, category_ids=None, city_id=None)} == {1, 2, 3}
    assert {p.id for p in select_scope(c, category_ids=[2, 3], city_id=None)} == {2, 3}
    # Режим, который ни на что не указывает (неизвестная категория) — пустая лента.
    assert select_scope(c, category_ids=[], city_id=None) == []


def test_city_keeps_nationwide_companies_and_those_working_in_the_city():
    c = catalog(
        [row(1, 1, nationwide=True), row(2, 2, nationwide=False), row(3, 3, nationwide=False)],
        cities=[(2, 77)],
    )
    assert {p.id for p in select_scope(c, category_ids=None, city_id=77)} == {1, 2}
    assert {p.id for p in select_scope(c, category_ids=None, city_id=78)} == {1}
    # Без города фильтра нет.
    assert len(select_scope(c, category_ids=None, city_id=None)) == 3


def test_discount_only_keeps_discounted_products_and_combines_with_other_filters():
    c = catalog([row(1, 1, discount=True), row(2, 1), row(3, 1, category=2, discount=True)])
    assert {p.id for p in select_scope(c, category_ids=None, city_id=None, discount_only=True)} == {1, 3}
    assert {p.id for p in select_scope(c, category_ids=[1], city_id=None, discount_only=True)} == {1}
    # Без флага скидка ни на что не влияет.
    assert len(select_scope(c, category_ids=None, city_id=None)) == 3
    # Каталог без колонки (строка до появления поля) читается как «скидки нет».
    old = catalog([{k: v for k, v in row(9, 1).items() if k != "has_discount"}])
    assert select_scope(old, category_ids=None, city_id=None, discount_only=True) == []


def test_whole_scope_is_taken_without_a_pool_ceiling():
    """products_v3: лента идёт до последнего товара раздела, пула в 800 больше нет."""
    items = rows(1, 900, 1, imp=500) + rows(2, 300, 2001)
    got = select_scope(catalog(items), category_ids=None, city_id=None)
    assert by_company(got) == {1: 900, 2: 300}


def test_featured_mark_is_read_from_the_catalog_row():
    c = catalog([row(1, 1, featured=True), row(2, 1)])
    assert {p.id: p.is_featured for p in c.products} == {1: True, 2: False}
    # Строка без колонки (до миграции 217) — «не выбран».
    old = catalog([{k: v for k, v in row(3, 1).items() if k != "is_featured"}])
    assert old.products[0].is_featured is False


# --- кэш --------------------------------------------------------------------

def repo_with(items, cities=()):
    repo = MagicMock()
    repo.list_feed_catalog = AsyncMock(return_value=items)
    repo.list_company_cities = AsyncMock(return_value=[{"company_id": c, "city_id": ci} for c, ci in cities])
    return repo


@pytest.mark.asyncio
async def test_concurrent_first_requests_build_the_catalog_once():
    cache = ProductCatalogCache()
    repo = repo_with([row(1, 1)])
    got = await asyncio.gather(*(cache.get(repo) for _ in range(5)))
    assert repo.list_feed_catalog.await_count == 1
    assert all(c is got[0] for c in got)


@pytest.mark.asyncio
async def test_get_serves_the_current_catalog_and_refresh_replaces_it():
    cache = ProductCatalogCache()
    repo = repo_with([row(1, 1)])
    first = await cache.get(repo)
    assert await cache.get(repo) is first
    repo.list_feed_catalog.return_value = [row(1, 1), row(2, 1)]
    second = await cache.refresh(repo)
    assert second is not first and len(second.products) == 2
    assert await cache.get(repo) is second


@pytest.mark.asyncio
async def test_a_catalog_the_loop_stopped_refreshing_is_rebuilt_on_request():
    cache = ProductCatalogCache()
    repo = repo_with([row(1, 1)])
    stale = dataclasses.replace(await cache.get(repo), built_at=-10_000.0)
    cache._catalog = stale
    with patch.object(product_catalog, "settings") as s:
        s.FEED_PRODUCTS_CATALOG_TTL_SECONDS = 300
        s.FEED_FRESHNESS_TAU_DAYS = 45
        s.ANALYTICS_CTR_MIN_IMPRESSIONS = 100
        s.FEED_CART_MIN_VIEWS = 20
        fresh = await cache.get(repo)
    assert fresh is not stale and repo.list_feed_catalog.await_count == 2
