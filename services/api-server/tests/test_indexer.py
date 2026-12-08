"""Тесты для функции product_to_doc в app/typesense/indexer.py."""

from decimal import Decimal

from app.typesense.indexer import (
    article_to_doc,
    product_to_doc,
    project_to_doc,
    specialist_to_doc,
)
from app.typesense.sync import (
    _CATEGORY_PRODUCTS_QUERY,
    _COMPANY_PRODUCTS_QUERY,
    _PRODUCT_QUERY,
    _PROJECT_QUERY,
    _SUBTREE_PRODUCTS_QUERY,
)
from app.utils.short_code import build_share_url, encode_id


def test_article_to_doc_does_not_include_body_text():
    doc = article_to_doc({
        "id": 1,
        "title": "Статья",
        "content": {
            "blocks": [{"type": "paragraph", "data": {"text": "Текст статьи"}}],
        },
    })

    assert "body_text" not in doc


def test_article_to_doc_does_not_include_specialist_avatar_thumbnail():
    doc = article_to_doc({
        "id": 1,
        "title": "Статья",
        "specialist_id": 42,
        "specialist_name": "Анна Смирнова",
        "specialist_avatar_thumbnail": "https://cdn.example/avatar_thumb.webp",
    })

    assert "specialist_avatar_thumbnail" not in doc


def _base_row(**kwargs):
    defaults = {
        "id": 1,
        "name": "Диван",
        "description": None,
        "sku": None,
        "price": 10000.0,
        "old_price": None,
        "is_published": True,
        "is_verified": True,
        "comp_is_published": True,
        "category_is_verified": True,
        "search_attributes": {},
        "created_at": None,
        "category_id": 12,
        "category_name": "Диваны",
        "category_ancestor_ids": None,
        "parent_category_name": None,
        "company_id": None,
        "company_name": None,
        "company_priority_rank": None,
        "image_url": None,
        "city_ids": [],
    }
    defaults.update(kwargs)
    return defaults


def test_category_ids_single_level():
    doc = product_to_doc(_base_row(category_id=1, category_ancestor_ids=[1]))
    assert doc["category_ids"] == [1]


def test_category_ids_no_ancestor_data_falls_back_to_self():
    """Если category_ancestor_ids не пришёл из БД — берём только саму категорию."""
    doc = product_to_doc(_base_row(category_id=5, category_ancestor_ids=None))
    assert doc["category_ids"] == [5]


def test_category_ids_three_levels():
    doc = product_to_doc(_base_row(
        category_id=12, category_ancestor_ids=[12, 5, 1]
    ))
    assert doc["category_ids"] == [1, 5, 12]


def test_category_ids_five_levels():
    """Регрессия: дерево глубже трёх уровней должно давать всех предков до корня,
    а не только деда (см. баг с «Инженерные системы → ... → Лампы накаливания»)."""
    doc = product_to_doc(_base_row(
        category_id=50, category_ancestor_ids=[50, 40, 30, 20, 10]
    ))
    assert doc["category_ids"] == [10, 20, 30, 40, 50]


def test_category_ids_deduplicated():
    doc = product_to_doc(_base_row(
        category_id=5, category_ancestor_ids=[5, 5, 1]
    ))
    assert doc["category_ids"] == [1, 5]


def test_no_legacy_category_fields():
    doc = product_to_doc(_base_row(
        category_id=12, category_ancestor_ids=[12, 5, 1]
    ))
    assert "parent_category_id" not in doc
    assert "parent_category_name" not in doc
    assert "category_ancestor_ids" not in doc


def test_product_doc_includes_company_name():
    doc = product_to_doc(_base_row(company_id=7, company_name="BuildShop"))

    assert doc["company_id"] == 7
    assert doc["company_name"] == "BuildShop"


def test_company_priority_rank_indexed():
    doc = product_to_doc(_base_row(company_id=7, company_priority_rank=4))
    assert doc["company_priority_rank"] == 4


def test_company_priority_rank_omitted_when_null():
    """Поле optional — у компаний без ранга его в документе быть не должно."""
    doc = product_to_doc(_base_row(company_id=7, company_priority_rank=None))
    assert "company_priority_rank" not in doc


def test_feed_rank_indexed_as_float():
    """SQL отдаёт Decimal — в документ должен уйти float, поле объявлено как float."""
    doc = product_to_doc(_base_row(company_id=7, feed_rank=Decimal("2.2")))
    assert doc["feed_rank"] == 2.2
    assert isinstance(doc["feed_rank"], float)


def test_feed_rank_omitted_when_missing():
    """Поле optional: запросы без feed_rank не должны ронять индексацию."""
    doc = product_to_doc(_base_row(company_id=7))
    assert "feed_rank" not in doc


# --- Приоритет категорий внутри комнаты (NEC-486) ---

def test_room_priorities_build_ranks_and_room_ids():
    """room_ids собирается из ключей room_priorities, ранг = feed_rank × штраф."""
    doc = product_to_doc(_base_row(
        feed_rank=Decimal("2.0"),
        room_priorities={"1": 1, "4": 0},
    ))
    assert doc["room_ids"] == [1, 4]
    assert doc["room_rank_1"] == 4.0   # 2.0 × (1 + 1×1.0)
    assert doc["room_rank_4"] == 2.0   # приоритет 0 → множитель 1.0


def test_room_priorities_accept_json_string():
    """Без jsonb-кодека asyncpg отдаёт строку — индексация не должна падать."""
    doc = product_to_doc(_base_row(feed_rank=1.0, room_priorities='{"3": 2}'))
    assert doc["room_ids"] == [3]
    assert doc["room_rank_3"] == 3.0


def test_room_priorities_preserve_feed_rank_order_within_one_category():
    """Товары одной категории сохраняют относительный порядок feed_rank."""
    first = product_to_doc(_base_row(feed_rank=1.1, room_priorities={"1": 3}))
    second = product_to_doc(_base_row(feed_rank=2.2, room_priorities={"1": 3}))
    assert first["room_rank_1"] < second["room_rank_1"]


def test_room_priorities_boost_keeps_feed_mixed():
    """Приоритет не выносит категорию отдельным блоком: самый свежий товар
    обычной категории всё равно опережает глубокий хвост приоритетной."""
    priority_tail = product_to_doc(_base_row(feed_rank=50.0, room_priorities={"1": 0}))
    ordinary_fresh = product_to_doc(_base_row(feed_rank=1.1, room_priorities={"1": 5}))
    assert ordinary_fresh["room_rank_1"] < priority_tail["room_rank_1"]


def test_room_ids_without_priorities_still_indexed():
    """Старый вызывающий код (row.room_ids) продолжает работать, но без рангов."""
    doc = product_to_doc(_base_row(room_ids=[2, 5]))
    assert doc["room_ids"] == [2, 5]
    assert not any(k.startswith("room_rank_") for k in doc)


def test_no_rooms_gives_no_room_fields():
    doc = product_to_doc(_base_row(room_priorities={}))
    assert "room_ids" not in doc
    assert not any(k.startswith("room_rank_") for k in doc)


def test_share_url_matches_detail_endpoint_link():
    """Ссылка из индекса и ProductResponse.share_url считаются одним кодеком."""
    doc = product_to_doc(_base_row(id=4242))
    assert doc["share_url"] == build_share_url("product", 4242)
    assert f"/p/{encode_id(4242)}" in doc["share_url"]


def test_share_code_not_in_product_doc():
    """Код в документе не нужен: детальная ручка товара резолвит его сама."""
    assert "share_code" not in product_to_doc(_base_row())


def test_specialist_doc_includes_projects_count():
    doc = specialist_to_doc(
        {
            "id": 1,
            "full_name": "Иван",
            "role": "expert",
            "experience_years": 3,
            "projects_count": 7,
            "is_active": True,
            "is_published": True,
            "is_verified": True,
            "is_nationwide": False,
        },
        ["Дизайн интерьера"],
    )

    assert doc["projects_count"] == 7


def test_specialist_doc_carries_verification_apart_from_visibility():
    """Проверенный, но скрытый специалист не должен попасть в очередь модерации."""
    row = {"id": 1, "role": "expert", "is_active": False, "is_published": True, "is_verified": True}
    doc = specialist_to_doc(row, [])
    assert doc["is_public"] is False
    assert doc["is_verified"] is True

    doc = specialist_to_doc({**row, "is_active": True, "is_verified": False}, [])
    assert doc["is_verified"] is False


# ── галерея: все ссылки массивом рядом с главной картинкой ────────────────────

_IMAGES = {
    "image_urls": ["https://cdn/1.jpg", "https://cdn/2.jpg", "https://cdn/3.jpg"],
    "image_thumbnails": ["https://cdn/1_thumb.webp", "https://cdn/2_thumb.webp", "https://cdn/3_thumb.webp"],
}


def _project_row(**kwargs) -> dict:
    row = {
        "id": 7,
        "name": "Кухня",
        "type": "real",
        "is_active": True,
        "is_published": True,
        "is_idea": False,
        "created_by_admin": False,
        "specialist_is_verified": True,
        "specialist_is_published": True,
        "created_at": None,
        "thumbnail_url": None,
    }
    row.update(kwargs)
    return row


def test_product_doc_keeps_main_image_and_adds_all_urls():
    doc = product_to_doc(_base_row(image_url="https://cdn/1_thumb.webp", **_IMAGES))

    assert doc["image_thumbnail"] == "https://cdn/1_thumb.webp"
    assert doc["image_urls"] == _IMAGES["image_urls"]
    assert doc["image_thumbnails"] == _IMAGES["image_thumbnails"]


def test_product_doc_main_image_is_first_element_of_gallery():
    """Главная картинка — нулевой элемент: витрине не нужно склеивать два поля."""
    doc = product_to_doc(_base_row(image_url="https://cdn/1_thumb.webp", **_IMAGES))

    assert doc["image_thumbnails"][0] == doc["image_thumbnail"]


def test_product_doc_without_images_has_no_gallery_fields():
    doc = product_to_doc(_base_row())

    assert "image_urls" not in doc
    assert "image_thumbnails" not in doc


def test_product_doc_gallery_drops_empty_links():
    doc = product_to_doc(_base_row(image_urls=["https://cdn/1.jpg", None, ""]))

    assert doc["image_urls"] == ["https://cdn/1.jpg"]


def test_project_doc_keeps_cover_and_adds_all_urls():
    doc = project_to_doc(_project_row(thumbnail_url="https://cdn/1_thumb.webp", **_IMAGES))

    assert doc["thumbnail_url"] == "https://cdn/1_thumb.webp"
    assert doc["image_urls"] == _IMAGES["image_urls"]
    assert doc["image_thumbnails"] == _IMAGES["image_thumbnails"]


def test_project_doc_without_images_has_no_gallery_fields():
    doc = project_to_doc(_project_row())

    assert "image_urls" not in doc
    assert "image_thumbnails" not in doc


def test_project_doc_carries_author_role():
    assert project_to_doc(_project_row(specialist_role="master"))["specialist_role"] == "master"
    # Админский проект без автора: поле есть, но пустое, фильтр `!=master` его пропускает.
    assert project_to_doc(_project_row(specialist_role=None))["specialist_role"] == ""


def test_every_project_query_selects_author_role():
    from app.typesense.reindex import _PROJECTS_QUERY

    for query in (_PROJECT_QUERY, _PROJECTS_QUERY):
        assert "s.role AS specialist_role" in query


def test_every_product_query_selects_gallery():
    """
    Товар индексируется пятью разными запросами (одиночный, компания, категория,
    поддерево, полный реиндекс). Забытая галерея в одном из них означала бы, что
    после ресинка категории картинки из документа пропадают.
    """
    from app.typesense.reindex import _PRODUCTS_QUERY, _PROJECTS_QUERY

    for query in (
        _PRODUCT_QUERY,
        _COMPANY_PRODUCTS_QUERY,
        _CATEGORY_PRODUCTS_QUERY,
        _SUBTREE_PRODUCTS_QUERY,
        _PRODUCTS_QUERY,
        _PROJECT_QUERY,
        _PROJECTS_QUERY,
    ):
        assert "AS image_urls" in query
        assert "AS image_thumbnails" in query


def test_product_without_category_is_indexed_but_not_public():
    doc = product_to_doc(_base_row(
        category_id=None, category_name=None, category_ancestor_ids=None,
        category_is_verified=None, is_published=True,
        source_category_norm="паркет",
    ))
    assert doc["category_id"] == 0
    assert doc["category_name"] == ""
    assert doc["category_ids"] == []
    assert doc["is_public"] is False
    assert doc["source_category_norm"] == "паркет"


def test_product_is_public_requires_a_category():
    from app.typesense.visibility import product_is_public

    row = {"is_published": True, "comp_is_published": True, "is_verified": True,
           "category_is_verified": True, "category_id": None}
    assert product_is_public(row) is False
    assert product_is_public({**row, "category_id": 5}) is True


def test_every_product_index_query_keeps_uncategorized_products():
    """Товар без категории должен доехать до индекса — иначе компания его не увидит.

    Товар индексируют пять запросов; забытый оставил бы INNER JOIN, и группа без
    категории молча пропала бы из кабинета на следующем синке.
    """
    from app.typesense import reindex, sync

    queries = {
        "sync._PRODUCT_QUERY": sync._PRODUCT_QUERY,
        "sync._COMPANY_PRODUCTS_QUERY": sync._COMPANY_PRODUCTS_QUERY,
        "sync._CATEGORY_PRODUCTS_QUERY": sync._CATEGORY_PRODUCTS_QUERY,
        "sync._SUBTREE_PRODUCTS_QUERY": sync._SUBTREE_PRODUCTS_QUERY,
        "sync._GROUPS_PRODUCTS_QUERY": sync._GROUPS_PRODUCTS_QUERY,
        "reindex._PRODUCTS_QUERY": reindex._PRODUCTS_QUERY,
    }
    for name, query in queries.items():
        assert "LEFT JOIN mydb.categories c ON pg.category_id = c.id" in query, name
        assert "pg.source_category_norm" in query, name

    assert "WHERE pg.id = ANY($1::int[])" in sync._GROUPS_PRODUCTS_QUERY


def test_every_index_query_drops_content_of_deleted_accounts():
    """Удалённый аккаунт снимает свои объекты с выдачи — и это должно держаться.

    Удаление аккаунта чистит документы разом (services/users.delete_me), но сами
    товары остаются опубликованными, а компания верифицированной, так что любой
    следующий ресинк — верификация категории, импорт, пересчёт приоритета —
    возвращал бы их в выдачу. Условие живого владельца обязано стоять в каждом
    запросе индексации, иначе оно держится ровно до первой такой операции.
    """
    from app.typesense import reindex, sync

    product_queries = {
        "sync._PRODUCT_QUERY": sync._PRODUCT_QUERY,
        "sync._COMPANY_PRODUCTS_QUERY": sync._COMPANY_PRODUCTS_QUERY,
        "sync._CATEGORY_PRODUCTS_QUERY": sync._CATEGORY_PRODUCTS_QUERY,
        "sync._SUBTREE_PRODUCTS_QUERY": sync._SUBTREE_PRODUCTS_QUERY,
        "sync._GROUPS_PRODUCTS_QUERY": sync._GROUPS_PRODUCTS_QUERY,
        "sync._COMPANY_FEED_RANK_QUERY": sync._COMPANY_FEED_RANK_QUERY,
        "sync._COMPANY_IDS_PRODUCTS_QUERY": sync._COMPANY_IDS_PRODUCTS_QUERY,
    }
    for name, query in product_queries.items():
        assert "LEFT JOIN mydb.users u_comp ON comp.user_id = u_comp.id" in query, name
        assert "(comp.id IS NULL OR u_comp.deleted_at IS NULL)" in query, name

    assert "u_comp.deleted_at IS NULL" in reindex._PRODUCTS_QUERY

    # Профили и их контент: компания, специалист, проект, статья.
    assert "JOIN mydb.users u ON u.id = c.user_id" in sync._COMPANY_QUERY
    assert "u.deleted_at IS NULL" in sync._COMPANY_QUERY
    for name, query in {
        "sync._SPECIALIST_QUERY": sync._SPECIALIST_QUERY,
        "sync._PROJECT_QUERY": sync._PROJECT_QUERY,
        "sync._ARTICLE_QUERY": sync._ARTICLE_QUERY,
    }.items():
        assert "LEFT JOIN mydb.users u ON u.id = s.user_id" in query, name
        assert "u.deleted_at IS NULL" in query, name

    # Ролики: одно условие на оба пути индексации.
    for name, query in {
        "sync._VIDEO_POST_QUERY": sync._VIDEO_POST_QUERY,
        "reindex._VIDEO_POSTS_QUERY": reindex._VIDEO_POSTS_QUERY,
    }.items():
        assert "(c.id IS NULL OR uc.deleted_at IS NULL)" in query, name
        assert "(s.id IS NULL OR us.deleted_at IS NULL)" in query, name


def test_subset_product_queries_rank_over_the_whole_company():
    """Запросы по части товаров обязаны считать ранг по всему каталогу компании.

    Окно по самой выборке (форма 1) дало бы тысяче изменённых товаров ранги
    1..1000, будто других у компании нет. Форма 3 считает окно в CTE по всем
    живым товарам затронутых компаний и присоединяет позицию к строке.
    """
    from app.typesense import sync

    for query in (sync._GROUPS_PRODUCTS_QUERY, sync._COMPANY_IDS_PRODUCTS_QUERY):
        assert sync._FEED_RANK_WINDOW_SQL not in query
        assert query.lstrip().startswith("WITH company_rank AS MATERIALIZED")
        assert "WHERE p2.deleted_at IS NULL" in query
        assert "LEFT JOIN company_rank rk ON rk.id = p.id" in query
        # Товар без компании в окно не попадает — ранг ему считает форма 2.
        assert "COALESCE(rk.pos, (" in query
        assert "IS NOT DISTINCT FROM" in query
        assert sync._FEED_RANK_PENALTY_SQL in query
        assert "LEFT JOIN mydb.categories c ON pg.category_id = c.id" in query
        assert "AS image_urls" in query

    assert "WHERE pg.company_id = $1 AND p.id = ANY($2::int[])" in sync._COMPANY_IDS_PRODUCTS_QUERY


def test_company_discount_does_not_reach_the_index():
    # Скидка компании только в корзине (БЛАГО): цена в документе — исходная, плашки нет.
    doc = product_to_doc(_base_row(price=5000.0))

    assert doc["price"] == 5000.0
    assert doc["has_discount"] is False
    assert "company_discount_percent" not in doc
    assert "price_before_company_discount" not in doc
    assert "company_discount_ends_at" not in doc


def test_own_sale_is_judged_by_the_price_the_company_set():
    doc = product_to_doc(_base_row(price=8000.0, old_price=10000.0))

    assert doc["old_price"] == 10000.0
    assert doc["has_discount"] is True


def test_no_product_index_query_selects_company_discount():
    from app.typesense import reindex, sync

    queries = [
        sync._PRODUCT_QUERY, sync._COMPANY_PRODUCTS_QUERY, sync._CATEGORY_PRODUCTS_QUERY,
        sync._SUBTREE_PRODUCTS_QUERY, sync._GROUPS_PRODUCTS_QUERY, sync._COMPANY_IDS_PRODUCTS_QUERY,
        reindex._PRODUCTS_QUERY,
    ]
    for query in queries:
        assert "AS company_discount" not in query


def test_products_schema_declares_company_discount_fields():
    from app.typesense.setup_collections import COLLECTIONS

    products = next(c for c in COLLECTIONS if c["name"] == "products")
    fields = {f["name"]: f for f in products["fields"]}
    assert fields["company_discount_percent"]["type"] == "int32"
    assert fields["company_discount_percent"]["optional"] is True
    assert fields["price_before_company_discount"]["type"] == "float"
    assert fields["company_discount_ends_at"]["type"] == "int64"


def test_every_product_query_selects_all_attribute_values():
    """Все запросы индексации товара берут характеристики одним фрагментом.

    Забытый запрос вернул бы старую форму (одно значение на имя, текстом), и
    после ресинка категории фильтры по товару молча перестали бы находить его.
    """
    from app.typesense import reindex, sync

    for name, query in {
        "sync._PRODUCT_QUERY": sync._PRODUCT_QUERY,
        "sync._COMPANY_PRODUCTS_QUERY": sync._COMPANY_PRODUCTS_QUERY,
        "sync._CATEGORY_PRODUCTS_QUERY": sync._CATEGORY_PRODUCTS_QUERY,
        "sync._SUBTREE_PRODUCTS_QUERY": sync._SUBTREE_PRODUCTS_QUERY,
        "sync._GROUPS_PRODUCTS_QUERY": sync._GROUPS_PRODUCTS_QUERY,
        "sync._COMPANY_IDS_PRODUCTS_QUERY": sync._COMPANY_IDS_PRODUCTS_QUERY,
        "reindex._PRODUCTS_QUERY": reindex._PRODUCTS_QUERY,
    }.items():
        assert sync._SEARCH_ATTRIBUTES_SQL in query, name
        assert "jsonb_object_agg(a.name, av.display_value)" not in query, name


def test_product_doc_keeps_first_attribute_value_as_string_for_released_apps():
    doc = product_to_doc(_base_row(search_attributes={
        "Цоколь": {"v": ["E27", "G9"], "n": None},
        "Мощность": {"v": ["12"], "n": [12]},
    }))
    # Выпущенные сборки читают attr_* через toString(): массив показал бы «[E27, G9]».
    assert doc["attr_tsokol"] == "E27"
    assert doc["attr_moshchnost"] == "12"


def test_product_doc_carries_every_value_and_numbers_for_filters():
    doc = product_to_doc(_base_row(search_attributes={
        "Цоколь": {"v": ["E27", "G9"], "n": None},
        "Цветовая температура": {"v": ["2700", "6500"], "n": [2700, 6500.0]},
    }))
    assert doc["f_tsokol"] == ["E27", "G9"]
    assert doc["f_tsvetovaya_temperatura"] == ["2700", "6500"]
    assert doc["fn_tsvetovaya_temperatura"] == [2700.0, 6500.0]
    assert all(isinstance(n, float) for n in doc["fn_tsvetovaya_temperatura"])
    # Числа — только у числовых характеристик.
    assert "fn_tsokol" not in doc


def test_product_doc_reads_old_attribute_shape():
    doc = product_to_doc(_base_row(search_attributes={"Цвет": "Серый"}))
    assert doc["attr_tsvet"] == "Серый"
    assert doc["f_tsvet"] == ["Серый"]
    assert not any(k.startswith("fn_") for k in doc)
