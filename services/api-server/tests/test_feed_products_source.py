"""Источник товаров: режимы, пустая лента, кандидаты из каталога, карточки и позиции."""
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.feed_products import ProductCardRows
from app.services.feed.product_catalog import ProductCatalogCache
from app.services.feed.products_source import ProductsFeedSource

NOW = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)


def row(id, company, *, category=1, nationwide=True, imp=500, views=25, cart=3, quality=50.0, discount=False):
    return dict(id=id, company_id=company, category_id=category, created_at=NOW, priority_rank=None,
                is_nationwide=nationwide, quality_score=quality, impressions_30d=imp, views_30d=views,
                cart_30d=cart, has_discount=discount)


ROWS = [row(7, 2, category=42, discount=True), row(8, 2, category=43),
        row(9, 3, category=11, nationwide=False, discount=True)]


def make_source(products=None, cards=None, subtree=None, room=None, cities=((3, 5),)):
    """subtree/room — {category_id: (ранг, глубина)}, как отдаёт репозиторий."""
    repo = MagicMock()
    repo.list_feed_catalog = AsyncMock(return_value=ROWS if products is None else products)
    repo.list_company_cities = AsyncMock(return_value=[{"company_id": c, "city_id": ci} for c, ci in cities])
    repo.get_product_cards = AsyncMock(return_value=cards or ProductCardRows([], {}, {}, {}))
    repo.room_relevance = AsyncMock(return_value=room if room is not None else {})
    repo.category_relevance = AsyncMock(return_value=subtree if subtree is not None else {})
    # Свой кэш на тест, а не модульный: иначе каталог одного теста утёк бы в другой.
    return ProductsFeedSource(repo, catalog=ProductCatalogCache()), repo, repo


@pytest.mark.asyncio
async def test_recommended_scope_has_no_category_filter_but_keeps_the_city():
    source, _, categories = make_source()
    got = await source.candidates("recommended@city:5", feed_id="1a08-aaa")
    assert {c.id for c in got} == {7, 8, 9}
    categories.category_relevance.assert_not_awaited()
    # Компания 3 не общероссийская и в городе 6 не работает.
    got = await source.candidates("recommended@city:6", feed_id="1a08-aaa")
    assert {c.id for c in got} == {7, 8}


@pytest.mark.asyncio
async def test_category_scope_expands_the_subtree():
    source, _, categories = make_source(subtree={42: (0, 0), 43: (0, 1), 44: (0, 1)})
    got = await source.candidates("category:42", feed_id="1a08-aaa")
    categories.category_relevance.assert_awaited_once_with(42)
    assert {c.id: c.tier for c in got} == {7: (0, 0), 8: (0, 1)}


@pytest.mark.asyncio
async def test_room_scope_takes_its_categories_from_the_repository():
    source, repo, _ = make_source(room={11: (1, 0), 12: (0, 0)})
    got = await source.candidates("room:3@city:5", feed_id="1a08-aaa")
    repo.room_relevance.assert_awaited_once_with(3)
    assert [(c.id, c.tier) for c in got] == [(9, (1, 0))]


@pytest.mark.asyncio
async def test_discount_mark_in_the_scope_keeps_only_discounted_products():
    source, _, _ = make_source(subtree={42: (0, 0), 43: (0, 1)})
    got = await source.candidates("recommended@discount", feed_id="1a08-aaa")
    assert {c.id for c in got} == {7, 9}
    got = await source.candidates("category:42@discount", feed_id="1a08-aaa")
    assert [c.id for c in got] == [7]
    # Город и скидка вместе: компания 3 в городе 6 не работает.
    got = await source.candidates("recommended@discount@city:6", feed_id="1a08-aaa")
    assert [c.id for c in got] == [7]


@pytest.mark.asyncio
async def test_cards_pass_the_discount_mark_of_the_feed_to_the_recheck():
    source, repo, _ = make_source()
    await source.cards([7], 0, kind="category:42@discount@city:1")
    assert repo.get_product_cards.await_args.kwargs == {"discount_only": True}
    await source.cards([7], 0, kind="category:42@city:1")
    assert repo.get_product_cards.await_args.kwargs == {"discount_only": False}


@pytest.mark.asyncio
async def test_unknown_category_is_an_empty_feed_not_an_error():
    """Для клиента «в категории пусто» и «категории нет» — одно и то же."""
    source, repo, _ = make_source(subtree={})
    assert await source.candidates("category:999999", feed_id="1a08-aaa") == []
    repo.list_feed_catalog.assert_not_awaited()


@pytest.mark.asyncio
async def test_broken_scope_raises_value_error_for_the_engine_to_translate():
    source, _, _ = make_source()
    with pytest.raises(ValueError):
        await source.candidates("nonsense:1", feed_id="1a08-aaa")


@pytest.mark.asyncio
async def test_catalog_is_read_from_the_database_once_per_cache_not_per_request():
    source, repo, _ = make_source()
    await source.candidates("recommended", feed_id="1a08-aaa")
    await source.candidates("category:42", feed_id="1a08-bbb")
    assert repo.list_feed_catalog.await_count == 1


@pytest.mark.asyncio
async def test_candidate_author_is_the_company():
    source, _, _ = make_source()
    got = await source.candidates("recommended", feed_id="1a08-aaa")
    seven = next(c for c in got if c.id == 7)
    assert seven.author_key == "company:2"
    assert seven.cart_30d == 3 and seven.quality_score == 50.0


@pytest.mark.asyncio
async def test_score_uses_the_product_formula():
    source, _, _ = make_source()
    candidates = await source.candidates("recommended", feed_id="1a08-aaa")
    scores = source.score(candidates, now=NOW)
    # 0.50 × 50/100 = 0.25 только за заполненность — формула проектов дала бы 0.225.
    assert scores[8] > 0.25


@pytest.mark.asyncio
async def test_score_no_longer_discounts_the_second_product_of_a_company():
    """products_v3: компании разводят круги раскладки, а не уценка балла."""
    source, _, _ = make_source()
    candidates = await source.candidates("recommended", feed_id="1a08-aaa")
    scores = source.score(candidates, now=NOW)
    assert scores[7] == scores[8] == scores[9]


@pytest.mark.asyncio
async def test_arrange_opens_with_one_product_per_company_and_takes_the_whole_scope():
    source, _, _ = make_source()
    candidates = await source.candidates("recommended", feed_id="1a08-aaa")
    ids = source.arrange(candidates, source.score(candidates, now=NOW), "1a08-aaa")
    assert sorted(ids) == [7, 8, 9]
    # Первые два места — по товару компаний 2 и 3, третий — хвост компании 2.
    assert {ids[0], ids[1]} & {9} and ids[2] in (7, 8)


@pytest.mark.asyncio
async def test_arrange_respects_the_max_items_setting():
    source, _, _ = make_source()
    candidates = await source.candidates("recommended", feed_id="1a08-aaa")
    scores = source.score(candidates, now=NOW)
    with patch("app.services.feed.products_source.settings") as s:
        s.FEED_SHUFFLE_WINDOW = 5
        s.FEED_PRODUCTS_MAX_ITEMS = 2
        assert len(source.arrange(candidates, scores, "1a08-aaa")) == 2
        s.FEED_PRODUCTS_MAX_ITEMS = 0
        assert len(source.arrange(candidates, scores, "1a08-aaa")) == 3


@pytest.mark.asyncio
async def test_cards_number_positions_by_place_in_the_snapshot():
    rows = ProductCardRows(
        products=[
            {"id": 9, "group_id": 4, "company_id": 2, "name": "Стол", "created_at": NOW},
            {"id": 7, "group_id": 3, "company_id": 2, "name": "Диван", "created_at": NOW},
        ],
        images={}, attributes={},
        variants_by_group={3: [{"id": 7, "name": "Диван", "thumbnail_url": None,
                                "image_url": None, "variation_attrs": []},
                               {"id": 8, "name": "Диван серый", "thumbnail_url": None,
                                "image_url": None, "variation_attrs": []}]},
    )
    source, _, _ = make_source(cards=rows)
    items = await source.cards([9, 7], 20, kind="recommended")
    assert [(i["id"], i["position"]) for i in items] == [(9, 20), (7, 21)]
    # Сам товар не вариант самого себя.
    sofa = next(i for i in items if i["id"] == 7)
    assert [v["id"] for v in sofa["variants"]] == [8]
    # Короткий блок компании.
    assert sofa["company"]["contacts"] == []


@pytest.mark.asyncio
async def test_zero_smoothing_in_env_does_not_break_the_feed():
    """Формула делит на сглаживание у товара без статистики: 0 из env зажимается до 1."""
    source, _, _ = make_source(products=[row(7, 2, imp=0, views=0, cart=0)])
    with patch("app.services.feed.product_catalog.settings") as s:
        s.ANALYTICS_CTR_MIN_IMPRESSIONS = 0
        s.FEED_CART_MIN_VIEWS = 0
        s.FEED_FRESHNESS_TAU_DAYS = 30
        s.FEED_PRODUCTS_CATALOG_TTL_SECONDS = 300
        got = await source.candidates("recommended", feed_id="1a08-aaa")
    assert [c.id for c in got] == [7]
