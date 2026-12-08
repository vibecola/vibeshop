"""
Курации и синонимы поиска товаров и каталога.

Курации живут только здесь: `setup_collections` пишет наборы в Typesense и
привязывает их к коллекциям. Синонимы, в отличие от них, хранятся в Postgres
(`services/typesense_synonyms.py`, набор `{collection}_synonyms_index`) —
`SYNONYMS` ниже только исходные данные для админ-API, их заливает
`scripts/apply_search_config.py`.

Аудит поиска 2026-09-29: синонимы и курации раньше существовали в Typesense
(`era-catalog-products-ru-v1`, `era-products-curations-v1`), но ни к
`products`, ни к `catalog` не были привязаны и ничего не делали.
"""
from __future__ import annotations

# Пустая выдача товаров для запроса, у которого товаров нет, а опечатка
# находит мусор («вентиляция» → «Вентиль», «архитектор» → «Светильник для
# архитектурной подсветки»). Заменённый запрос не совпадает ни с одним токеном;
# остальные вкладки экрана поиска отвечают на запрос как обычно.
_NO_PRODUCTS = "zzeraintentnomatch{}9f3b7e"


def _curation(
    rule_id: str,
    query: str,
    replace_query: str,
    reason: str,
) -> dict:
    return {
        "id": rule_id,
        "rule": {"query": query, "match": "exact", "stem": False, "synonyms": False},
        "replace_query": replace_query,
        "remove_matched_tokens": False,
        "filter_curated_hits": False,
        "stop_processing": True,
        "includes": [],
        "excludes": [],
        "metadata": {"reason": reason},
    }


# Каждое правило проверено на данных прода 2026-09-29. Прежние правила для
# «кровля», «тёплый пол», «система хранения» и «входная группа» убраны: по
# ним теперь есть настоящие товары, и правило их прятало.
PRODUCT_CURATIONS: list[dict] = [
    _curation("architect-service", "архитектор", _NO_PRODUCTS.format("architect"), "service-not-product"),
    _curation(
        "construction-service", "строительная бригада",
        _NO_PRODUCTS.format("construction"), "service-not-product",
    ),
    _curation("landscape-service", "ландшафтный дизайн", _NO_PRODUCTS.format("landscape"), "service-not-product"),
    _curation("materials-service", "подбор материалов", _NO_PRODUCTS.format("materials"), "service-not-product"),
    _curation(
        "interior-partition", "межкомнатная перегородка",
        _NO_PRODUCTS.format("partition"), "no-products-typo-to-doors",
    ),
    _curation("ventilation", "вентиляция", _NO_PRODUCTS.format("ventilation"), "no-products-typo-to-valve"),
    _curation("waterproofing", "гидроизоляция", _NO_PRODUCTS.format("waterproofing"), "no-products"),
    _curation("wall-finishing", "отделка стен", '"стеновые панели"', "canonical-category"),
    _curation("window-installation", "монтаж окон", '"алюминиевые окна"', "canonical-category"),
    # Синонимы на русских полях Typesense 30.2 не раскрывает (см. SYNONYMS),
    # поэтому равнозначные слова переписываются здесь. Без этого «крыша»
    # находила крышки профилей, «утепление» — крепления, а «кухонный
    # гарнитур» после отбрасывания слов — всю мебель.
    _curation("roof-alias", "крыша", "кровля", "synonym"),
    _curation("roof-material", "кровельный материал", "кровля", "synonym"),
    _curation("roof-materials", "кровельные материалы", "кровля", "synonym"),
    _curation("insulation", "утепление", "теплоизоляция", "synonym"),
    _curation("insulation-material", "утеплитель", "теплоизоляция", "synonym"),
    _curation("kitchen-set", "кухонный гарнитур", "кухня", "synonym"),
    _curation("drainage", "водоотвод", "водосток", "synonym"),
    _curation("drainage-storm", "ливневка", "водосток", "synonym"),
    _curation("led-strip", "led лента", "светодиодная лента", "synonym"),
    _curation("led-strip-ru", "лед лента", "светодиодная лента", "synonym"),
]

# Каталог ищется по названиям категорий без опечаток. «фреска» и «паркет»
# больше не переписываются: у них появились свои категории («Фотообои и
# фрески», «Паркет и инженерные доски»), а правило уводило в родителя.
CATALOG_CURATIONS: list[dict] = [
    _curation("wiring", "проводка", "электрика", "canonical-category"),
    _curation("roof-alias", "крыша", "кровля", "synonym"),
    _curation("kitchen-set", "кухонный гарнитур", "кухонная мебель", "synonym"),
]

CURATION_SETS: dict[str, list[dict]] = {
    "era-products-curations-v1": PRODUCT_CURATIONS,
    "era-catalog-curations-v1": CATALOG_CURATIONS,
}

COLLECTION_CURATION_SETS: dict[str, list[str]] = {
    "products": ["era-products-curations-v1"],
    "catalog": ["era-catalog-curations-v1"],
}


# Внимание: Typesense 30.2 не применяет синонимы к полям с locale=ru — на
# отдельной коллекции «couch» → «sofa» раскрывается, «утепление» →
# «теплоизоляция» нет, с locale у набора и без (проверено 2026-09-30). Наборы
# залиты в БД и привязаны, но на выдачу сейчас не влияют; то, что нужно
# прямо сейчас, продублировано курациями выше. Вернуться после обновления
# Typesense и убрать дубли.
def _multi_way(*phrases: str) -> dict:
    # Без root: каждая фраза находит остальные. С root набор работает в одну
    # сторону — так «кухонный гарнитур» не доходил до «кухонная мебель».
    return {"synonyms": list(phrases), "locale": "ru"}


SYNONYMS: dict[str, dict[str, dict]] = {
    "products": {
        "kitchen": _multi_way("кухонный гарнитур", "кухонная мебель", "кухня"),
        "roofing": _multi_way("кровля", "крыша", "кровельный материал", "кровельные материалы"),
        "insulation": _multi_way("теплоизоляция", "утеплитель", "утепление"),
        "drainage": _multi_way("водосток", "водосточная система", "водоотвод", "ливневка"),
        "wiring": _multi_way("проводка", "электропроводка"),
        "led-strip": _multi_way("светодиодная лента", "led лента", "лед лента"),
        # Бренды и компании, которые ищут кириллицей и латиницей.
        "brand-arlight": _multi_way("арлайт", "arlight"),
        "brand-posiju": _multi_way("позижу", "posiju"),
        "brand-egoist": _multi_way("эгоист", "egoist"),
        "brand-aphome": _multi_way("ап хоум", "ap home", "апхоум", "aphome"),
        "brand-rasch": _multi_way("раш", "rasch"),
        "brand-tatrum": _multi_way("татрум", "tatrum"),
        "brand-denisov": _multi_way("денисов", "denisov"),
        "brand-lighttech": _multi_way("лайттех", "lighttech"),
    },
    "catalog": {
        "kitchen": _multi_way("кухонный гарнитур", "кухонная мебель", "кухня"),
        "roofing": _multi_way("кровля", "крыша", "кровельный материал", "кровельные материалы"),
    },
}

# Пресет поиска товаров (экран поиска и ветка товаров POST /search).
# drop_tokens_threshold=10: запрос из нескольких слов, у которого меньше десяти
# полных совпадений, добирает документы с частью слов — «белый диван» находит
# диваны, а не единственную ванну «Дива белая». company_name: «гудини»,
# «egoist» есть только в названии компании. Замер 2026-09-29 на 135 размеченных
# запросах: P@10 0.825 → 0.847 на частых, 0.645 → 0.770 на длинных.
SEARCH_PRODUCTS_PRESET: dict = {
    "collection": "products",
    "query_by": "name,category_name,search_text,brand,company_name",
    "query_by_weights": "12,9,5,3,2",
    "sort_by": "_text_match:desc,created_at:desc",
    "prioritize_token_position": True,
    "drop_tokens_threshold": 10,
}

# Служебные слова запроса. «для», «где», «как» отсюда убраны: без «для»
# запрос «плитка для ванной» превращался в «плитка ванной» и находил
# смесители для ванны.
SEARCH_STOPWORDS: list[str] = [
    "ищу", "найти", "найди", "нужен", "нужна", "нужны", "подбери", "подобрать", "покажи",
]


# Синонимы услуг, заведённые до переноса синонимов в БД. Пересоздание коллекции
# (drop + create) снимает привязку, поэтому setup_collections её восстанавливает.
COLLECTION_LEGACY_SYNONYM_SETS: dict[str, list[str]] = {
    "specialists": ["era-services-ru-v1"],
    "companies": ["era-services-ru-v1"],
}


def _link(client, collection: str, key: str, set_names: list[str]) -> None:
    schema = client.collections[collection].retrieve()
    linked = list(schema.get(key) or [])
    missing = [name for name in set_names if name not in linked]
    if missing:
        client.collections[collection].update({key: [*linked, *missing]})


def apply_search_sets(client) -> None:
    """Записывает наборы курации и привязывает их и синонимы услуг к коллекциям.

    Привязка дописывает наборы к уже привязанным, чужие не трогает — в том
    числе `{collection}_synonyms_index`, которым владеет typesense_synonyms.
    """
    for set_name, items in CURATION_SETS.items():
        client.api_call.put(
            f"/curation_sets/{set_name}", entity_type=dict, body={"items": items}
        )
    for collection, set_names in COLLECTION_CURATION_SETS.items():
        _link(client, collection, "curation_sets", set_names)
    for collection, set_names in COLLECTION_LEGACY_SYNONYM_SETS.items():
        _link(client, collection, "synonym_sets", set_names)
