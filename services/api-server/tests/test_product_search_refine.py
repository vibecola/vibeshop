"""Уточнения в запросе: «зелёный диван», «диван 220x100» (refine.py)."""
import pytest

from app.config import settings
from app.models.product_search import ProductSearchRequest, ProductSearchSort
from app.services.product_search.refine import (
    Refinement,
    build_vocabulary,
    property_fields,
    refine,
    stem,
)
from app.services.product_search.service import ProductSearchService, load_vocabulary
from tests.test_product_search_intent import _catalog
from tests.test_product_search_service import TIER, FakeRedis, FakeTypesense, _group_calls, _ids, _known

KNOWN = frozenset({
    "f_tsvet", "f_material", "f_forma", "f_tip_divana", "f_brend", "f_strana", "f_razmer",
    "fn_shirina", "fn_dlina", "fn_vysota", "fn_shirina_spalnogo_mesta", "fn_dlina_lenty_m",
})


def _facet(field, counts):
    return {"field_name": field, "counts": [{"value": v, "count": n} for v, n in counts]}


VOCABULARY = build_vocabulary(
    [
        _facet("f_tsvet", [("Серый", 40), ("Зеленый", 12), ("Белый", 30), ("Редкий", 1)]),
        _facet("f_material", [("Велюр", 5), ("Черный войлок, экошпон, мдф", 9), ("Массив дуба", 7)]),
        _facet("f_forma", [("Угловая", 8)]),
    ],
    KNOWN,
)


def _names(word: str) -> bool:
    return word.casefold().startswith(("диван", "плитк", "кроват", "обои"))


# ─── Основа слова и словарь ─────────────────────────────────────────────────

@pytest.mark.parametrize("a,b", [
    ("зелёный", "Зеленый"), ("зеленые", "зелёного"), ("серая", "Серый"), ("белой", "белые"),
    ("угловой", "Угловая"), ("дуба", "Дуб"),
])
def test_word_forms_share_a_stem(a, b):
    assert stem(a) == stem(b)


def test_vocabulary_holds_property_values_seen_on_several_products():
    assert VOCABULARY.words[stem("серый")] == (("f_tsvet", "Серый"),)
    assert VOCABULARY.words[stem("дуб")] == (("f_material", "Массив дуба"),)
    # Одно изделие — опечатка импорта, а не свойство.
    assert stem("редкий") not in VOCABULARY.words
    # Перечисление через запятую — описание, по «черному» оно не находится.
    assert stem("черный") not in VOCABULARY.words


def test_size_fields_are_dimensions_of_the_product_itself():
    # Длина ленты, монтажные отверстия — не размер товара.
    assert VOCABULARY.size_fields == ("fn_dlina", "fn_shirina", "fn_shirina_spalnogo_mesta", "fn_vysota")


def test_names_brands_and_countries_are_not_refinements():
    # «диван egoist» ищет текст запроса: бренд — имя, а не свойство.
    assert property_fields(KNOWN) == ["f_forma", "f_material", "f_tsvet"]


# ─── Разбор запроса ─────────────────────────────────────────────────────────

def test_colour_leaves_the_text_and_becomes_a_refinement():
    r = refine("диван серый", VOCABULARY, _names)
    assert r.q == "диван"
    (c,) = r.constraints
    assert c.expression == "f_tsvet:=[`Серый`] || name:серый"


@pytest.mark.parametrize("q", ["обои для кухни", "диван egoist", "стул п5", "диван"])
def test_query_without_a_known_property_stays_as_it_is(q):
    assert refine(q, VOCABULARY, _names) == Refinement(q)


def test_without_a_product_word_there_is_nothing_to_refine():
    # «серый» — весь запрос, а не уточнение: искать было бы нечего.
    assert refine("серый", VOCABULARY, _names) == Refinement("серый")
    assert refine("220x100", VOCABULARY, _names) == Refinement("220x100")


def test_without_vocabulary_the_query_is_searched_as_text():
    assert refine("диван серый 220x100", None, _names) == Refinement("диван серый 220x100")


def test_category_word_is_never_a_refinement():
    vocabulary = build_vocabulary([_facet("f_tip", [("Диван-кровать", 9)])], KNOWN)
    assert refine("диван кровать", vocabulary, _names) == Refinement("диван кровать")


@pytest.mark.parametrize("q,numbers", [
    ("диван 220x100", 2),
    ("кровать 160 х 200 см", 2),
    ("кровать 160×200", 2),
    ("плитка 60*60*8мм", 2),  # 60 и 60 — одно уточнение
    ("диван 2,2 м", 1),
])
def test_dimensions_leave_the_text(q, numbers):
    r = refine(q, VOCABULARY, _names)
    assert r.q.split() == [q.split()[0]]
    assert len(r.constraints) == numbers
    assert all(c.ranges for c in r.constraints)


def test_unitless_number_is_tried_in_millimetres_and_centimetres():
    (width, _) = refine("диван 220x100", VOCABULARY, _names).constraints
    assert "fn_shirina:[204.6..235.4, 2046..2354]" in width.expression
    assert width.matches({"fn_dlina": [2200.0]})
    assert width.matches({"fn_vysota": [220]})
    assert not width.matches({"fn_shirina": [2600.0]})


def test_named_axis_narrows_the_fields():
    (c,) = refine("диван шириной 220 см", VOCABULARY, _names).constraints
    assert {f for f, _, _ in c.ranges} == {"fn_shirina", "fn_shirina_spalnogo_mesta"}
    assert c.matches({"fn_shirina": [2250]})
    assert not c.matches({"fn_dlina": [2200]})


def test_bare_number_is_a_model_not_a_size():
    # «П5», «Linea 7» — номер модели: без единицы и оси размером не считается.
    assert refine("диван 280", VOCABULARY, _names) == Refinement("диван 280")


def test_word_refinement_matches_the_value_or_the_name():
    (c,) = refine("диван серый", VOCABULARY, _names).constraints
    assert c.matches({"f_tsvet": ["Серый"]})
    assert c.matches({"name": "Диван угловой серого цвета"})
    assert not c.matches({"f_tsvet": ["Белый"], "name": "Диван"})


def test_level_counts_how_many_refinements_a_product_meets():
    vocabulary = build_vocabulary(
        [_facet("f_tsvet", [("Серый", 9), ("Графитовый", 5)]), _facet("f_forma", [("Угловая", 8)])], KNOWN
    )
    r = refine("диван серый угловой", vocabulary, _names)
    assert r.level({"f_tsvet": ["Серый"], "f_forma": ["Угловая"]}) == 3
    # Графитовый — оттенок серого: все уточнения, но не точно.
    assert r.level({"f_tsvet": ["Графитовый"], "f_forma": ["Угловая"]}) == 2
    assert r.level({"f_tsvet": ["Серый"]}) == 1
    assert r.level({"name": "Диван"}) == 0


# ─── Оттенки и прилагательные ───────────────────────────────────────────────

SHADES = build_vocabulary(
    [
        _facet("f_tsvet", [("Зеленый", 9), ("Оливковый", 3), ("Серый", 9), ("Графитовый", 5)]),
        _facet("f_tsvet_profilya", [("Брашированное золото", 5)]),
        _facet("f_tsvet", [("Латунь", 6), ("Золотой", 9)]),
        _facet("f_material", [("Стекло", 24), ("Мрамор", 20)]),
        _facet("f_naruzhnaya_otdelka", [("Металл", 50)]),
    ],
    KNOWN,
)


def test_colour_takes_its_shades_after_the_colour_itself():
    (c,) = refine("диван зеленый", SHADES, _names).constraints
    assert c.values == (("f_tsvet", "Зеленый"),)
    assert c.shades == (("f_tsvet", "Оливковый"),)
    assert c.exact == "f_tsvet:=[`Зеленый`] || name:зеленый"
    assert c.expression == "f_tsvet:=[`Зеленый`] || f_tsvet:=[`Оливковый`] || name:зеленый"


def test_colour_without_its_own_value_still_finds_shades():
    vocabulary = build_vocabulary([_facet("f_tsvet", [("Оливковый", 3)])], KNOWN)
    (c,) = refine("диван зеленый", vocabulary, _names).constraints
    assert c.values == ()
    assert c.matches({"f_tsvet": ["Оливковый"]})
    assert not c.matches_exactly({"f_tsvet": ["Оливковый"]})


def test_grey_sofa_beats_a_graphite_one():
    r = refine("диван серый", SHADES, _names)
    assert [w for _, w in r.expressions()] == [3, 2]
    assert r.level({"f_tsvet": ["Серый"]}) > r.level({"f_tsvet": ["Графитовый"]}) > r.level({})


@pytest.mark.parametrize("word,value", [
    ("стеклянный", "Стекло"), ("мраморная", "Мрамор"), ("металлический", "Металл"),
])
def test_adjective_finds_the_noun_it_is_made_from(word, value):
    (c,) = refine(f"диван {word}", SHADES, _names).constraints
    assert value in {v for _, v in c.values}


def test_adjective_also_matches_the_noun_in_the_name():
    # «СТОЛ ОБЕДЕННЫЙ ZBS120 - СТЕКЛО БЕЛОЕ»: «стеклянный» в названии нет.
    (c,) = refine("диван стеклянный", SHADES, _names).constraints
    assert "name:стекл*" in c.expression
    assert c.matches_exactly({"name": "СТОЛ ОБЕДЕННЫЙ ZBS120 - СТЕКЛО БЕЛОЕ"})


def test_shades_are_colours_only():
    # «золотой» — и латунь цветом, но не «Брашированное золото» профиля... как
    # оттенок: оно называется словом «золото» и попадает точным значением.
    (c,) = refine("диван золотой", SHADES, _names).constraints
    assert ("f_tsvet", "Латунь") in c.shades
    assert all("tsvet" in f for f, _ in c.shades)


# ─── Чипы для приложения ────────────────────────────────────────────────────

def test_chips_name_each_refinement_as_it_was_typed():
    r = refine("диван серый угловой 220x100", VOCABULARY, _names)
    assert r.chips() == [
        {"text": "серый", "kind": "attribute", "filter": {"field": "f_tsvet", "values": ["Серый"]}},
        {"text": "угловой", "kind": "attribute", "filter": {"field": "f_forma", "values": ["Угловая"]}},
        # Два числа — одно уточнение размера и один чип; фильтром не выражается.
        {"text": "220x100", "kind": "size", "filter": None},
    ]


def test_chip_of_a_word_from_several_fields_has_no_filter():
    vocabulary = build_vocabulary(
        [_facet("f_tsvet", [("Белый", 9)]), _facet("f_tsvet_profilya", [("Белый", 5)])], KNOWN
    )
    (chip,) = refine("диван белый", vocabulary, _names).chips()
    assert chip["filter"] is None


def test_axis_phrase_is_one_chip():
    (chip,) = refine("диван шириной 220 см", VOCABULARY, _names).chips()
    assert chip == {"text": "шириной 220 см", "kind": "size", "filter": None}


# ─── Словарь из Typesense ───────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_vocabulary_is_read_from_facets_of_published_products():
    calls = []

    async def multi_search(searches):
        calls.extend(searches)
        return [{"facet_counts": [_facet("f_tsvet", [("Серый", 5)])]} for _ in searches]

    vocabulary = await load_vocabulary(multi_search, KNOWN)
    assert vocabulary.words[stem("серый")] == (("f_tsvet", "Серый"),)
    (call,) = calls
    assert call["filter_by"] == "is_public:true && is_published:true"
    assert call["facet_by"] == "f_forma,f_material,f_tsvet"


# ─── Сервис ──────────────────────────────────────────────────────────────────

async def _vocabulary():
    return VOCABULARY


def _svc(ts, **kw) -> ProductSearchService:
    kw.setdefault("known_fields", _known())
    kw.setdefault("vocabulary", _vocabulary)
    return ProductSearchService(FakeRedis(), multi_search=ts, categories=_catalog, **kw)


def _sofa(n, company, name, colour=None, score=TIER, **fields):
    doc = {"id": str(n), "company_id": company, "_score": score, "name": name, "category_ids": [1, 4]}
    if colour:
        doc["f_tsvet"] = [colour]
    return doc | fields


@pytest.mark.asyncio
async def test_refined_query_searches_the_product_and_lifts_the_refinement():
    ts = FakeTypesense([_sofa(1, 1, "Диван Луна", "Серый")])
    await _svc(ts).search(ProductSearchRequest(q="серый диван"))
    (g,) = _group_calls(ts)
    assert g["q"] == "диван"
    grey = "f_tsvet:=[`Серый`] || name:серый"
    assert g["sort_by"] == (
        f"_eval([(category_ids:=[4] && (({grey}))):7, (category_ids:=[4]):4, (({grey})):3])"
        ":desc,_text_match:desc,created_at:desc"
    )
    assert "f_tsvet" in g["include_fields"].split(",")


@pytest.mark.asyncio
async def test_grey_sofas_of_any_company_come_before_other_sofas():
    docs = [
        _sofa(1, 1, "Диван Луна", "Бежевый"),
        _sofa(2, 1, "Диван Монен", "Белый"),
        _sofa(3, 1, "Диван Авеню", "Серый"),
        _sofa(4, 2, "Диван угловой серый"),
        _sofa(5, 2, "Диван Пауль"),
    ]
    resp = await _svc(FakeTypesense(docs)).search(ProductSearchRequest(q="серый диван", per_page=5))
    assert set(_ids(resp)[:2]) == {"3", "4"}


@pytest.mark.asyncio
async def test_sizes_lift_products_of_that_size():
    docs = [
        _sofa(1, 1, "Диван Луна", fn_shirina=[2650.0], fn_dlina=[1140.0]),
        _sofa(2, 1, "Диван Авеню", fn_shirina=[2200.0], fn_dlina=[1050.0]),
        _sofa(3, 2, "Диван Пауль", fn_shirina=[2180.0]),
    ]
    resp = await _svc(FakeTypesense(docs)).search(ProductSearchRequest(q="диван 220x100", per_page=3))
    # Авеню подходит под оба числа, Пауль — под одно, Луна — ни под одно.
    assert _ids(resp) == ["2", "3", "1"]


@pytest.mark.asyncio
async def test_colour_variants_of_a_matching_model_stay_with_the_matches():
    # «диван велюр»: цвета одной велюровой модели нужнее дивана без велюра.
    docs = [
        _sofa(1, 1, "Диван из велюра Ричи", "Серый"),
        _sofa(2, 1, "Диван из велюра Ричи", "Белый"),
        _sofa(3, 1, "Диван Луна", "Серый"),
    ]
    resp = await _svc(FakeTypesense(docs)).search(ProductSearchRequest(q="диван велюр", per_page=3))
    assert _ids(resp) == ["1", "2", "3"]


@pytest.mark.asyncio
async def test_different_refinements_do_not_share_a_snapshot():
    docs = [_sofa(1, 1, "Диван Луна", "Белый"), _sofa(2, 2, "Диван Авеню", "Серый")]
    redis = FakeRedis()
    svc = ProductSearchService(
        redis, multi_search=FakeTypesense(docs), categories=_catalog,
        vocabulary=_vocabulary, known_fields=_known(),
    )
    grey = await svc.search(ProductSearchRequest(q="серый диван", per_page=2))
    white = await svc.search(ProductSearchRequest(q="белый диван", per_page=2))
    assert _ids(grey)[0] == "2"
    assert _ids(white)[0] == "1"


@pytest.mark.asyncio
async def test_response_names_the_refinements():
    ts = FakeTypesense([_sofa(1, 1, "Диван Луна", "Серый")])
    resp = await _svc(ts).search(ProductSearchRequest(q="Серый диван"))
    assert [c["text"] for c in resp.refinements] == ["серый"]
    plain = await _svc(ts).search(ProductSearchRequest(q="диван"))
    assert plain.refinements is None


@pytest.mark.asyncio
async def test_explicit_sort_searches_the_whole_query():
    ts = FakeTypesense([_sofa(1, 1, "Диван Луна", "Серый")])
    await _svc(ts).search(ProductSearchRequest(q="серый диван", sort=ProductSearchSort.PRICE_ASC))
    assert {c["q"] for c in ts.calls if c["q"] != "*"} == {"диван серый"}
    assert not any("Серый" in (c.get("sort_by") or "") for c in ts.calls)


@pytest.mark.asyncio
async def test_missing_vocabulary_leaves_the_search_as_it_was():
    async def none():
        return None

    async def broken():
        raise RuntimeError("typesense down")

    for vocabulary in (none, broken):
        ts = FakeTypesense([_sofa(1, 1, "Диван Луна", "Серый")])
        resp = await _svc(ts, vocabulary=vocabulary).search(ProductSearchRequest(q="серый диван"))
        assert _ids(resp) == ["1"]
        assert {c["q"] for c in ts.calls if c["q"] != "*"} == {"диван серый"}


@pytest.mark.asyncio
async def test_refinement_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(settings, "PRODUCT_SEARCH_REFINE", False)
    ts = FakeTypesense([_sofa(1, 1, "Диван Луна", "Серый")])
    await _svc(ts).search(ProductSearchRequest(q="серый диван"))
    assert {c["q"] for c in ts.calls if c["q"] != "*"} == {"диван серый"}

