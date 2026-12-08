"""Тесты сборки products.search_text (app/typesense/indexer.py)."""

from app.typesense.indexer import build_product_search_text, product_to_doc
from app.typesense.setup_collections import COLLECTIONS


def _base_row(**kwargs):
    defaults = {
        "id": 1,
        "name": "Azq6 60x60 marvel basaltina volcano",
        "description": None,
        "sku": "99057706",
        "price": 10000.0,
        "old_price": None,
        "is_published": True,
        "is_verified": True,
        "comp_is_published": True,
        "category_is_verified": True,
        "search_attributes": {},
        "created_at": None,
        "category_id": 12,
        "category_name": "Плитка керамическая",
        "category_ancestor_ids": None,
        "category_ancestor_names": None,
        "parent_category_name": None,
        "company_id": None,
        "company_name": None,
        "image_url": None,
        "city_ids": [],
    }
    defaults.update(kwargs)
    return defaults


def test_search_text_includes_categories_and_brand():
    text = build_product_search_text(_base_row(
        parent_category_name="Отделочные материалы",
        brand="Vitra",
    ))
    tokens = text.split()

    for expected in (
        "Отделочные", "материалы", "Плитка", "керамическая", "Vitra",
    ):
        assert expected in tokens, f"{expected!r} нет в {text!r}"


def test_search_text_excludes_attributes():
    """Значения характеристик в search_text больше не попадают — источник
    ложных совпадений (инструкции по уходу/резке). Поиск по ним — через фильтры."""
    text = build_product_search_text(_base_row(
        brand="Vitra",
        search_attributes={
            "Цвет": "Темно-серый",
            "Способ резки": "По войлоку вдоль реек строительного ножа поперёк паркетки",
        },
    ))
    tokens = text.lower().split()

    assert "vitra" in tokens              # бренд остаётся
    assert "плитка" in tokens             # категория остаётся
    assert "темно-серый" not in tokens    # атрибут исключён
    assert "паркетки" not in tokens       # инструкция-мусор исключена


def test_search_text_includes_all_ancestor_names():
    """Имена всех предков, а не только прямого родителя (замена category_aliases)."""
    text = build_product_search_text(_base_row(
        category_name="Модульный диван",
        category_ancestor_names=["Мебель", "Мягкая мебель", "Модульный диван"],
    ))
    assert "Мягкая мебель" in text
    assert "Мебель" in text
    assert "Модульный диван" in text


def test_search_text_falls_back_to_parent_when_no_ancestors():
    """Обратная совместимость: если category_ancestor_names не пришёл — берём parent."""
    text = build_product_search_text(_base_row(
        parent_category_name="Отделочные материалы",
        category_ancestor_names=None,
    ))
    assert "Отделочные" in text


def test_search_text_splits_category_separators_into_words():
    # Разделители в имени категории режутся на слова, а не склеиваются
    # Typesense в «краныплитка».
    text = build_product_search_text(_base_row(
        parent_category_name="Смесители/краны",
        category_name="Плитка керамическая",
    ))
    tokens = text.lower().split()

    assert "смесители" in tokens
    assert "краны" in tokens
    assert not any("/" in t or ":" in t for t in tokens)


def test_search_text_deduplicates_brand_against_category():
    text = build_product_search_text(_base_row(
        category_name="Vitra",
        brand="Vitra",
    ))

    assert text.lower().split().count("vitra") == 1


def test_product_doc_gets_search_text_field():
    doc = product_to_doc(_base_row(
        brand="Vitra",
        search_attributes={"Цвет": "Серый"},
    ))

    assert "search_text" in doc
    assert "Vitra" in doc["search_text"]
    assert "Плитка" in doc["search_text"]
    assert "Серый" not in doc["search_text"]  # атрибут исключён


def test_product_doc_omits_empty_search_text():
    doc = product_to_doc(_base_row(category_name="", search_attributes={}))

    assert "search_text" not in doc


def test_products_schema_has_search_text():
    products_schema = next(s for s in COLLECTIONS if s["name"] == "products")
    fields = {f["name"]: f for f in products_schema["fields"]}

    assert fields["search_text"]["type"] == "string"
    assert fields["search_text"]["optional"] is True
    assert fields["search_text"]["locale"] == "ru"
