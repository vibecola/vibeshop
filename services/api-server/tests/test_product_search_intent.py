"""Смысл запроса: категории каталога, которые называет запрос (аудит 2026-11-23)."""
import pytest

from app.models.product_search import ProductSearchRequest, ProductSearchSort
from app.services.product_search.intent import head_first, intent_categories
from app.services.product_search.service import ProductSearchService
from tests.test_product_search_service import TIER, FakeRedis, FakeTypesense, _group_calls, _ids, _known

# Кусок настоящего каталога: id → название.
CATALOG = {
    1: "Мебель",
    4: "Диваны",
    5: "Кровати",
    7: "Мебель для ванной комнаты",
    24: "Обои",
    572: "Рулонные обои",
    61: "Кухни на заказ",
    80: "Плитка и керамогранит",
    81: "Кварцвинил",
}


# ─── head_first ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("q,expected", [
    # Прод: «серый диван» — 50 серых комодов и пледов, один диван.
    ("серый диван", "диван серый"),
    ("белая плитка", "плитка белая"),
    ("угловой диван серый", "диван угловой серый"),
    # Первое слово уже товар — не трогаем, даже если дальше ещё категория.
    ("диван серый", "диван серый"),
    ("обои для кухни", "обои для кухни"),
    ("плитка для ванной", "плитка для ванной"),
    # Ни одно слово не называет категорию — как есть.
    ("серый бежевый", "серый бежевый"),
    ("диван", "диван"),
    ("*", "*"),
])
def test_head_first_puts_the_category_word_first(q, expected):
    assert head_first(q, CATALOG) == expected


def test_head_first_without_catalog_keeps_the_query():
    assert head_first("серый диван", {}) == "серый диван"


def test_short_words_never_name_a_category():
    # «для» — в «Мебели для ванной комнаты», но это не товар.
    assert head_first("для диван", CATALOG) == "диван для"
    assert intent_categories(["для"], CATALOG) == frozenset()


# ─── intent_categories ──────────────────────────────────────────────────────

@pytest.mark.parametrize("word,name", [
    ("стул", "Стулья"), ("кухни", "Кухни"), ("ванной", "Мебель для ванной комнаты"), ("обои", "Обои"),
])
def test_a_word_names_a_category_by_its_stem(word, name):
    assert intent_categories([word], {1: name}) == {1}


@pytest.mark.parametrize("word,name", [
    # По первым четырём буквам — прежнее правило — это были совпадения.
    ("металлический", "Металлочерепица"), ("кровать", "Кровля"), ("шкаф", "Шкатулки"),
    ("стол", "Душевые стойки"),
    # Короткая основа — только целиком: «сер» начинает «Сервизы».
    ("серый", "Сервизы"), ("белый", "Бельё"),
])
def test_a_shared_beginning_is_not_a_category(word, name):
    assert intent_categories([word], {1: name}) == frozenset()


def test_intent_is_every_category_a_query_word_names():
    assert intent_categories(["кухня"], CATALOG) == {61}
    assert intent_categories(["обои"], CATALOG) == {24, 572}
    # «мебель» называет корень — диваны в намерении через предков.
    assert 1 in intent_categories(["мебель"], CATALOG)
    # Кварцвинил по «плитке» не в намерении: плиткой его называет только товар.
    assert intent_categories(["плитка"], CATALOG) == {80}


# ─── Сервис ──────────────────────────────────────────────────────────────────

async def _catalog() -> dict[int, str]:
    return CATALOG


async def _no_vocabulary():
    # Уточнения проверяются в test_product_search_refine; здесь — без словаря,
    # иначе сервис пошёл бы за ним в настоящий Typesense.
    return None


def _svc(ts, **kw) -> ProductSearchService:
    kw.setdefault("known_fields", _known())
    kw.setdefault("vocabulary", _no_vocabulary)
    return ProductSearchService(FakeRedis(), multi_search=ts, categories=_catalog, **kw)


def _doc(n, company, name, category_ids, score=TIER):
    return {"id": str(n), "company_id": company, "_score": score, "name": name, "category_ids": category_ids}



@pytest.mark.asyncio
async def test_query_reaches_typesense_with_the_category_word_first():
    ts = FakeTypesense([_doc(1, 1, "Диван", [1, 4])])
    await _svc(ts).search(ProductSearchRequest(q="Серый диван"))
    assert {c["q"] for c in ts.calls if c["q"] != "*"} == {"диван серый"}


@pytest.mark.asyncio
async def test_category_of_the_query_leads_the_group_request():
    ts = FakeTypesense([_doc(1, 1, "Кухня Модерн", [61])])
    await _svc(ts).search(ProductSearchRequest(q="кухня"))
    (g,) = _group_calls(ts)
    assert g["sort_by"] == "_eval(category_ids:=[61]):desc,_text_match:desc,created_at:desc"


@pytest.mark.asyncio
async def test_explicit_sort_is_not_overridden_by_the_query_category():
    ts = FakeTypesense([_doc(1, 1, "Кухня Модерн", [61])])
    await _svc(ts).search(ProductSearchRequest(q="кухня", sort=ProductSearchSort.PRICE_ASC))
    assert {c.get("sort_by") for c in ts.calls if "group_by" not in c and c["q"] != "*"} <= {
        "price:asc,_text_match:desc", None
    }


@pytest.mark.asyncio
async def test_products_of_the_query_category_come_before_mentions_across_companies():
    # Прод, «кухня»: 14 из 20 — обои «для кухни». Typesense с `_eval` отдаёт
    # кухни первыми; мозаика не должна поднять обои над ними из-за круга.
    docs = [
        _doc(1, 2, "Кухня Модерн", [61]),
        _doc(2, 2, "Кухня Лофт", [61]),
        _doc(3, 1, "Обои для кухни бежевые", [24, 572]),
        _doc(4, 1, "Обои для кухни серые", [24, 572]),
        _doc(5, 1, "Обои для кухни белые", [24, 572]),
    ]
    resp = await _svc(FakeTypesense(docs)).search(ProductSearchRequest(q="кухня", per_page=5))
    assert _ids(resp)[:2] in (["1", "2"], ["2", "1"])


@pytest.mark.asyncio
async def test_repeated_names_go_after_the_companys_other_products():
    # Прод, «паркет»: 12 одинаковых карточек одной доски подряд.
    docs = [_doc(n, 1, "Массивная доска Дуб №8607", [80]) for n in range(1, 5)]
    docs += [_doc(5, 1, "Массивная доска Дуб №8610", [80]), _doc(6, 1, "Массивная доска Ясень", [80])]
    resp = await _svc(FakeTypesense(docs)).search(ProductSearchRequest(q="доска", per_page=6))
    assert _ids(resp) == ["1", "5", "6", "2", "3", "4"]


@pytest.mark.asyncio
async def test_unreadable_catalog_leaves_the_search_as_it_was():
    async def broken():
        raise RuntimeError("typesense down")

    ts = FakeTypesense([_doc(1, 1, "Диван", [1, 4])])
    svc = ProductSearchService(
        FakeRedis(), multi_search=ts, categories=broken, known_fields=_known(), vocabulary=_no_vocabulary
    )
    resp = await svc.search(ProductSearchRequest(q="серый диван"))
    assert _ids(resp) == ["1"]
    assert {c["q"] for c in ts.calls if c["q"] != "*"} == {"серый диван"}
    assert all("sort_by" not in c for c in ts.calls)


@pytest.mark.asyncio
async def test_repeats_of_the_query_category_do_not_outrank_other_companies():
    # Прод, «плинтус»: 20 одинаковых «Cubu Flex» из «Плинтусов и порогов» —
    # выше плинтусов другой компании, заведённых в «Лепнину и молдинги».
    catalog = {10: "Плинтусы и пороги", 11: "Лепнина и молдинги"}

    async def cats():
        return catalog

    docs = [_doc(n, 1, "Плинтус Cubu Flex", [10]) for n in range(1, 6)]
    docs += [_doc(6, 2, "Плинтус напольный П5", [11]), _doc(7, 2, "Плинтус напольный П7", [11])]
    svc = ProductSearchService(FakeRedis(), multi_search=FakeTypesense(docs), categories=cats, known_fields=_known(),
                               vocabulary=_no_vocabulary)
    resp = await svc.search(ProductSearchRequest(q="плинтус", per_page=7))
    assert _ids(resp)[0] == "1"
    assert set(_ids(resp)[1:3]) == {"6", "7"}


@pytest.mark.asyncio
async def test_a_product_named_by_the_query_leads_even_from_a_neighbouring_category():
    # Плинтус, заведённый в «Лепнину», — всё равно плинтус: первое слово
    # названия (артикул «П5» пропускается). Обои «…для кухни» кухней не
    # становятся: «кухни» у них не первое слово.
    catalog = {10: "Плинтусы и пороги", 11: "Лепнина и молдинги"}

    async def cats():
        return catalog

    docs = [
        _doc(1, 1, "Карниз потолочный под плинтус", [11]),
        _doc(2, 1, "П5 Плинтус напольный", [11]),
    ]
    svc = ProductSearchService(FakeRedis(), multi_search=FakeTypesense(docs), categories=cats, known_fields=_known(),
                               vocabulary=_no_vocabulary)
    resp = await svc.search(ProductSearchRequest(q="плинтус", per_page=2))
    assert _ids(resp) == ["2", "1"]
