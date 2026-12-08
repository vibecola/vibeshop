"""Тесты схем коллекций Typesense (app/typesense/setup_collections.py)."""

from app.models.typesense_admin import ALL_COLLECTIONS
from app.typesense.search_config import (
    COLLECTION_CURATION_SETS,
    CURATION_SETS,
    SYNONYMS,
)
from app.typesense.setup_collections import (
    ANALYTICS_RULES,
    COLLECTIONS,
    STOPWORD_SETS,
    no_hits_collection,
)


def _fields(collection_name: str) -> dict:
    schema = next(c for c in COLLECTIONS if c["name"] == collection_name)
    return {f["name"]: f for f in schema["fields"]}


def test_russian_text_fields_are_stemmed():
    """Русские поля стеммятся — иначе «диваны» не находит «Диван» (префиксный поиск)."""
    for collection, field in [
        ("products", "name"), ("products", "search_text"),
        ("specialists", "full_name"), ("projects", "name"), ("companies", "name"),
    ]:
        f = _fields(collection)[field]
        assert f.get("locale") == "ru", f"{collection}.{field}: нет locale=ru"
        assert f.get("stem") is True, f"{collection}.{field}: нет stem=true"


def test_sku_is_not_stemmed():
    """Артикул — не язык. Стемминг его только испортит."""
    sku = _fields("products")["sku"]
    assert sku.get("stem") is not True
    assert "locale" not in sku


def test_analytics_fields_are_not_stemmed():
    """Аналитические поля (популярные/неудачные запросы) — не текст для поиска."""
    for collection in ("popular_queries", "search_suggestions", "no_hits_queries"):
        f = _fields(collection)["q"]
        assert f.get("stem") is not True, f"{collection}.q: не должно быть stem=true"


def test_stopword_sets_declared():
    """Стоп-слова русского поиска объявлены с locale=ru."""
    assert STOPWORD_SETS, "STOPWORD_SETS пуст"
    for sw in STOPWORD_SETS:
        assert sw.get("locale") == "ru", f"{sw.get('name')}: нет locale=ru"
        assert sw.get("stopwords"), f"{sw.get('name')}: пустой список стоп-слов"


def test_articles_do_not_include_specialist_avatar_thumbnail():
    assert "specialist_avatar_thumbnail" not in _fields("articles")


def test_searched_name_facets_match_cyrillic_case_insensitively():
    """Без locale=ru кириллица ищется с учётом регистра: «древосил» ≠ «Древосил»."""
    for collection, field in [
        ("products", "brand"), ("products", "company_name"),
        ("specialists", "company_name"),
        ("projects", "specialist_name"), ("articles", "specialist_name"),
    ]:
        assert _fields(collection)[field].get("locale") == "ru", f"{collection}.{field}"


def test_no_hits_are_collected_per_collection():
    """Одна коллекция на всех смешивала вкладки: «диван» числился ненайденным."""
    rules = [r for r in ANALYTICS_RULES if r["type"] == "nohits_queries"]
    destinations = [r["params"]["destination_collection"] for r in rules]
    assert len(set(destinations)) == len(rules)
    schemas = {c["name"] for c in COLLECTIONS}
    for rule in rules:
        destination = rule["params"]["destination_collection"]
        assert destination == no_hits_collection(rule["collection"])
        assert destination in schemas
        assert destination in ALL_COLLECTIONS


def test_stopwords_keep_prepositions_that_carry_meaning():
    """Без «для» «плитка для ванной» искалась как «плитка ванной» — смесители."""
    words = STOPWORD_SETS[0]["stopwords"]
    assert "ищу" in words
    assert not {"для", "где", "как"} & set(words)


def test_curation_rules_are_unique_and_linked():
    for set_name, items in CURATION_SETS.items():
        ids = [item["id"] for item in items]
        queries = [item["rule"]["query"] for item in items]
        assert len(ids) == len(set(ids)), set_name
        assert len(queries) == len(set(queries)), set_name
        for item in items:
            assert item["rule"]["match"] == "exact"
            assert item["replace_query"].strip()
    linked = {name for names in COLLECTION_CURATION_SETS.values() for name in names}
    assert linked == set(CURATION_SETS)


def test_curations_do_not_hide_categories_that_have_products():
    """«кровля» и «тёплый пол» находят настоящие товары — их не прячем."""
    queries = {item["rule"]["query"] for item in CURATION_SETS["era-products-curations-v1"]}
    assert not {"кровля", "теплый пол", "система хранения", "входная группа"} & queries


def test_synonyms_are_multi_way():
    """root делает набор односторонним: «кухонный гарнитур» не доходил до кухонь."""
    for collection, items in SYNONYMS.items():
        for name, value in items.items():
            assert "root" not in value, f"{collection}/{name}"
            assert len(value["synonyms"]) >= 2, f"{collection}/{name}"
            assert value["locale"] == "ru"


def test_company_discount_fields_are_added_to_an_existing_products_collection():
    # Поля в COLLECTIONS попадают только в новую коллекцию. На живом стенде
    # коллекция уже есть, и без дозаписи документ со скидкой компании был бы
    # отвергнут или потерял поля плашки (NEC-612; найдено живой проверкой).
    import inspect

    from app.typesense import setup_collections

    source = inspect.getsource(setup_collections.update_collection_fields)
    for field in (
        "company_discount_percent",
        "price_before_company_discount",
        "company_discount_ends_at",
    ):
        assert field in source, field
