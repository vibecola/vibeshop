"""SQL каталога ленты, карточек и фактов: фильтры и форма строк."""
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.feed_products import ProductFeedRepository


def repo_with(rows):
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=rows)
    pool.fetchrow = AsyncMock(return_value=rows[0] if rows else None)
    pool.execute = AsyncMock()
    pool.executemany = AsyncMock()
    return ProductFeedRepository(pool), pool


@pytest.mark.asyncio
async def test_catalog_sql_cuts_what_cannot_be_shown():
    repo, pool = repo_with([])
    await repo.list_feed_catalog()
    sql = pool.fetch.await_args.args[0]
    # Публичность товара и компании.
    assert "p.is_published" in sql and "c.is_published" in sql and "c.is_verified" in sql
    assert "p.deleted_at IS NULL" in sql and "pg.deleted_at IS NULL" in sql
    # Без фото не показываем, непокупаемое не показываем.
    assert "FROM mydb.product_images" in sql and "EXISTS" in sql
    assert "p.quantity IS NULL OR p.quantity > 0" in sql
    # Категория товара тоже должна быть верифицирована (visibility.product_is_public).
    assert "cat.is_verified" in sql and "mydb.categories cat" in sql
    # Признаки из таблицы ленты и всё, по чему отбор фильтрует в памяти.
    assert "fs.entity_type = 'product'" in sql and "cart_30d" in sql
    assert "pg.category_id" in sql and "c.is_nationwide" in sql
    # Скидка — то же правило, что has_discount в документе Typesense (indexer.build_product_doc).
    assert "p.old_price > COALESCE(p.price, 0)" in sql and "AS has_discount" in sql
    # Каталог — узкие строки: описания и картинки в памяти не нужны.
    assert "p.*" not in sql and "description" not in sql
    # Отбор больше не в SQL: ни квот, ни сида, ни параметров.
    assert "row_number()" not in sql and "md5(" not in sql and "$1" not in sql


@pytest.mark.asyncio
async def test_catalog_rows_keep_every_feature_the_pool_needs():
    rows = [{"id": 5, "created_at": "2026-09-01", "company_id": 2, "category_id": 7, "priority_rank": 1,
             "is_nationwide": True, "quality_score": 42.0, "impressions_30d": 10, "views_30d": 3,
             "cart_30d": 1}]
    repo, _ = repo_with(rows)
    got = await repo.list_feed_catalog()
    assert got[0]["cart_30d"] == 1 and got[0]["category_id"] == 7 and got[0]["is_nationwide"] is True


@pytest.mark.asyncio
async def test_company_cities_come_from_the_binding_table():
    repo, pool = repo_with([{"company_id": 2, "city_id": 77}])
    got = await repo.list_company_cities()
    assert got == [{"company_id": 2, "city_id": 77}]
    assert "mydb.city_company" in pool.fetch.await_args.args[0]


@pytest.mark.asyncio
async def test_room_categories_include_the_whole_subtree():
    """Комната привязана к «Мебели», а товар лежит в «Мебель/Диваны».

    Typesense фильтровал по массиву предков товара, то есть поддерево
    включалось само; в SQL его нужно раскрыть рекурсивно, иначе листинг
    комнаты потеряет товары вложенных категорий.
    """
    repo, pool = repo_with([{"id": 1, "rank": 0, "depth": 0}, {"id": 2, "rank": 0, "depth": 1}])
    got = await repo.room_relevance(4)
    sql = pool.fetch.await_args.args[0]
    assert "RECURSIVE" in sql and "mydb.room_categories" in sql
    # Ранг — ручной порядок категорий комнаты, как в выдаче категорий комнаты.
    assert "rc.sort_order" in sql
    assert pool.fetch.await_args.args[1] == 4
    assert got == {1: (0, 0), 2: (0, 1)}


@pytest.mark.asyncio
async def test_category_relevance_is_the_depth_below_the_open_category():
    repo, pool = repo_with([{"id": 42, "rank": 0, "depth": 0}, {"id": 43, "rank": 0, "depth": 1}])
    got = await repo.category_relevance(42)
    assert "RECURSIVE" in pool.fetch.await_args.args[0]
    assert pool.fetch.await_args.args[1] == 42
    assert got == {42: (0, 0), 43: (0, 1)}


@pytest.mark.asyncio
async def test_catalog_carries_the_companys_featured_mark():
    repo, pool = repo_with([])
    await repo.list_feed_catalog()
    assert "feed_featured_at IS NOT NULL" in pool.fetch.await_args.args[0]


@pytest.mark.asyncio
async def test_facts_count_everything_the_formula_needs():
    row = {"id": 5, "description_len": 100, "image_count": 3, "attribute_count": 16,
           "has_brand": True, "about_len": 50, "equipment_len": 0, "warranty_len": 0,
           "extra_info_len": 12, "has_price": True}
    repo, pool = repo_with([row])
    facts = await repo.get_product_facts(5)
    assert facts is not None
    assert facts.image_count == 3 and facts.has_brand is True and facts.has_price is True
    assert facts.about_len == 50 and facts.equipment_len == 0 and facts.extra_info_len == 12
    assert pool.fetchrow.await_args.args[1] == 5
    sql = pool.fetchrow.await_args.args[0]
    # Пробелы — пустое поле, как trim().isNotEmpty в приложении: иначе поле из
    # одного пробела гасило бы описание, которое приложение ещё показывает.
    for column in ("description", "about_product", "equipment", "warranty", "extra_info"):
        assert f"length(btrim(COALESCE(p.{column}, '')))" in sql


@pytest.mark.asyncio
async def test_company_facts_are_scoped_to_the_company():
    repo, pool = repo_with([{"id": 1, "description_len": 0, "image_count": 1, "attribute_count": 0,
                             "has_brand": False, "about_len": 0, "equipment_len": 0,
                             "warranty_len": 0, "extra_info_len": 0, "has_price": True}])
    got = await repo.list_company_product_facts(9)
    assert got[0][0] == 1
    assert pool.fetch.await_args.args[1] == 9
    assert "pg.company_id = $1" in pool.fetch.await_args.args[0]


@pytest.mark.asyncio
async def test_public_ids_use_the_same_publicity_as_candidates():
    repo, pool = repo_with([{"id": 1}, {"id": 2}])
    assert await repo.list_public_product_ids() == [1, 2]
    sql = pool.fetch.await_args.args[0]
    assert "p.is_published" in sql and "c.is_verified" in sql and "p.deleted_at IS NULL" in sql
    assert "cat.is_verified" in sql


@pytest.mark.asyncio
async def test_stats_upsert_writes_cart_as_the_fourth_value():
    repo, pool = repo_with([])
    await repo.upsert_stats_many("product", [(5, 100, 10, 2)])
    sql, rows = pool.executemany.await_args.args
    assert "cart_30d" in sql
    assert rows == [("product", 5, 100, 10, 2)]


@pytest.mark.asyncio
async def test_cards_are_fetched_in_four_queries_and_grouped():
    products = [{"id": 7, "group_id": 3, "company_id": 2}, {"id": 9, "group_id": 4, "company_id": 2}]
    images = [{"product_id": 7, "id": 1, "image_url": "a.jpg"}]
    attrs = [{"product_id": 9, "id": 5, "attribute_name": "Цвет"}]
    variants = [{"group_id": 3, "id": 8, "name": "серый"}]
    pool = MagicMock()
    pool.fetch = AsyncMock(side_effect=[products, images, attrs, variants])
    repo = ProductFeedRepository(pool)

    rows = await repo.get_product_cards([9, 7])

    assert pool.fetch.await_count == 4
    # Порядок страницы задаёт список id, а не база.
    assert [p["id"] for p in rows.products] == [9, 7]
    assert rows.images[7][0]["image_url"] == "a.jpg" and 9 not in rows.images
    assert rows.attributes[9][0]["attribute_name"] == "Цвет"
    assert rows.variants_by_group[3][0]["id"] == 8
    # Варианты запрашиваются по группам страницы.
    assert sorted(pool.fetch.await_args_list[3].args[1]) == [3, 4]


@pytest.mark.asyncio
async def test_cards_recheck_stock_and_photos_not_only_publicity():
    """Каталог в памяти обновляется по интервалу, снимок живёт два часа: товар,
    кончившийся на складе за это время, отсекается при сборке карточек."""
    pool = MagicMock()
    pool.fetch = AsyncMock(side_effect=[[], [], [], []])
    await ProductFeedRepository(pool).get_product_cards([7])
    sql = pool.fetch.await_args_list[0].args[0]
    assert "p.quantity IS NULL OR p.quantity > 0" in sql
    assert "FROM mydb.product_images" in sql and "EXISTS" in sql


@pytest.mark.asyncio
async def test_cards_recheck_the_discount_only_for_a_discount_feed():
    """Скидку могли снять после снимка: в ленте «со скидкой» такой товар выпадает
    со страницы, в обычной — остаётся."""
    pool = MagicMock()
    pool.fetch = AsyncMock(side_effect=[[], [], [], [], [], [], [], []])
    repo = ProductFeedRepository(pool)
    await repo.get_product_cards([7], discount_only=True)
    assert "p.old_price > COALESCE(p.price, 0)" in pool.fetch.await_args_list[0].args[0]
    await repo.get_product_cards([7])
    # Колонка скидки компании old_price упоминает; фильтра по акции быть не должно.
    assert "p.old_price > COALESCE(p.price, 0)" not in pool.fetch.await_args_list[4].args[0]


@pytest.mark.asyncio
async def test_cards_skip_products_that_stopped_being_public():
    pool = MagicMock()
    pool.fetch = AsyncMock(side_effect=[[{"id": 7, "group_id": 3, "company_id": 2}], [], [], []])
    repo = ProductFeedRepository(pool)
    rows = await repo.get_product_cards([7, 8])
    # Товар 8 сняли с публикации между снимком и запросом страницы — его просто нет.
    assert [p["id"] for p in rows.products] == [7]


@pytest.mark.asyncio
async def test_cards_of_an_empty_page_touch_no_database():
    pool = MagicMock()
    pool.fetch = AsyncMock()
    rows = await ProductFeedRepository(pool).get_product_cards([])
    assert pool.fetch.await_count == 0
    assert rows.products == []
