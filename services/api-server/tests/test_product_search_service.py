"""ProductSearchService: группы и окна, снимок, полнота выдачи, явная сортировка, отказ."""
import json
import re
from itertools import groupby
from unittest.mock import AsyncMock

import pytest

from app.models.product_search import ProductSearchRequest, ProductSearchSort
from app.services.product_search.service import ProductSearchService, ProductSearchUnavailable

pytestmark = pytest.mark.asyncio

TIER = 5 << 32
FACETS = [{"field_name": "brand", "counts": [{"value": "A", "count": 1}]}]
# Так Typesense считает фасеты при group_by — по группам, а не по товарам.
GROUP_FACETS = [{"field_name": "brand", "counts": [{"value": "A", "count": 999}]}]


class FakeTypesense:
    """Коллекция products в памяти: docs уже в порядке пресета."""

    def __init__(self, docs: list[dict]):
        self.docs = docs
        self.calls: list[dict] = []
        self.fail = False

    async def __call__(self, searches: list[dict]) -> list[dict]:
        if self.fail:
            raise RuntimeError("typesense down")
        return [self._one(s) for s in searches]

    def _hit(self, d: dict) -> dict:
        return {"document": dict(d), "text_match_info": {"score": str(d["_score"])}, "highlight": {}}

    def _one(self, s: dict) -> dict:
        self.calls.append(s)
        docs = self.docs
        m = re.match(r"id:=\[([\d,]+)\] && ", s["filter_by"])
        if m:
            wanted = set(m.group(1).split(","))
            # Typesense отдаёт по id в своём порядке, не в запрошенном.
            docs = [d for d in reversed(docs) if d["id"] in wanted]
        excluded = re.search(r"id:!=\[([\d,]+)\]", s["filter_by"])
        if excluded:
            gone = set(excluded.group(1).split(","))
            docs = [d for d in docs if d["id"] not in gone]
        start = (s["page"] - 1) * s["per_page"] if s["per_page"] else 0
        if "group_by" in s:
            groups: dict = {}
            for d in docs:
                groups.setdefault(d["company_id"], []).append(d)
            keys = list(groups)[start:start + s["per_page"]]
            result = {
                "found": len(groups),
                "found_docs": len(docs),
                "grouped_hits": [
                    {"group_key": [k], "found": len(groups[k]),
                     "hits": [self._hit(d) for d in groups[k][:s["group_limit"]]]}
                    for k in keys
                ],
            }
        else:
            result = {"found": len(docs), "hits": [self._hit(d) for d in docs[start:start + s["per_page"]]]}
        if "facet_by" in s:
            result["facet_counts"] = GROUP_FACETS if "group_by" in s else FACETS
        return result


class FakeRedis:
    def __init__(self):
        self.store: dict[str, str] = {}
        self.get = AsyncMock(side_effect=lambda k: self.store.get(k))
        self.set = AsyncMock(side_effect=lambda k, v, ex=None: self.store.__setitem__(k, v))


def _docs(spec: list[tuple[int, int]], score: int = TIER) -> list[dict]:
    """spec: (company_id, сколько товаров) — подряд, как отдаёт пресет."""
    docs, n = [], 1
    for company, count in spec:
        for _ in range(count):
            docs.append({"id": str(n), "company_id": company, "_score": score, "name": f"т{n}"})
            n += 1
    return docs


def _named(spec: list[tuple]) -> list[dict]:
    """spec: (company_id, название[, категория]) — подряд, как отдаёт пресет; id с 1."""
    docs = []
    for n, (company, name, *category) in enumerate(spec, 1):
        doc = {"id": str(n), "company_id": company, "_score": TIER, "name": name}
        if category:
            doc["category_name"] = category[0]
        docs.append(doc)
    return docs


# «ванна» на проде: 32 товара из 131 — обрубки основы и префикс по ним.
BATHS = _named([
    (1, "Ванна акриловая «Ялта»", "Ванны"),
    (2, "Ламинат Peli «Ван Грей»", "Ламинат"),
    (1, "Ванна «Алушта»", "Ванны"),
    (3, "Кварц-винил Дуб Ваниль", "Кварцвинил"),
    (1, "Смеситель для ванны", "Смесители"),
    (2, "Ламинат Peli «Ван Браун»", "Ламинат"),
])
for _doc, _brand in zip(BATHS, ["MIRSANT", "Peli", "MIRSANT", "Alpine Floor", "WHITECROSS", "Peli"]):
    _doc |= {"brand": _brand, "has_discount": _doc["id"] == "5", "is_custom": False}


def _facet(field: str, counts: list[tuple[str, int]], total: int | None = None) -> dict:
    return {
        "counts": [{"count": n, "highlighted": v, "value": v} for v, n in counts],
        "field_name": field,
        "sampled": False,
        "stats": {"total_values": len(counts) if total is None else total},
    }


# Фасеты по «ванне» без мусора — в той же форме, что у Typesense.
BATH_FACETS = [
    _facet("category_name", [("Ванны", 2), ("Смесители", 1)]),
    _facet("has_discount", [("false", 2), ("true", 1)]),
    _facet("brand", [("MIRSANT", 2), ("WHITECROSS", 1)]),
    _facet("is_custom", [("false", 3)]),
]


async def _no_categories() -> dict[int, str]:
    return {}


def _service(ts, redis=None, **kw) -> ProductSearchService:
    # Без каталога: смысл запроса проверяется отдельно (test_product_search_intent).
    kw.setdefault("known_fields", _known())
    kw.setdefault("categories", _no_categories)
    return ProductSearchService(redis or FakeRedis(), multi_search=ts, **kw)


def _ids(resp) -> list[str]:
    return [h["document"]["id"] for h in resp.hits]


def _runs(resp):
    return [(k, len(list(g))) for k, g in groupby(h["document"]["company_id"] for h in resp.hits)]


def _group_calls(ts):
    return [c for c in ts.calls if "group_by" in c]


def _flat_calls(ts):
    return [c for c in ts.calls if "include_fields" in c and "group_by" not in c]


async def test_first_page_is_a_mosaic_not_a_monopoly():
    ts = FakeTypesense(_docs([(1, 60), (2, 3), (3, 7)]))
    resp = await _service(ts).search(ProductSearchRequest(q="обои"))
    assert resp.found == 70 and resp.page == 1 and resp.per_page == 20
    companies = [h["document"]["company_id"] for h in resp.hits]
    # Круги по 3 товара: 9 + 6 + 4 + 1. Пока в круге есть с кем чередовать,
    # два товара одной компании рядом не встают.
    assert [companies.count(c) for c in (1, 2, 3)] == [10, 3, 7]
    assert all(a != b for a, b in zip(companies[:15], companies[1:15]))
    assert resp.facet_counts == FACETS


async def test_hits_carry_only_the_document_in_order():
    ts = FakeTypesense(_docs([(1, 3)]))
    resp = await _service(ts).search(ProductSearchRequest(q="x"))
    assert _ids(resp) == ["1", "2", "3"]
    assert all(set(h) == {"document"} for h in resp.hits)


async def test_group_request_uses_preset_minimal_fields_and_facets():
    ts = FakeTypesense(_docs([(1, 3)]))
    await _service(ts, window=40).search(ProductSearchRequest(q=" Диван ", brands=["A"]))
    (g,) = _group_calls(ts)
    assert g["collection"] == "products" and g["preset"] == "mobile_search_products"
    assert g["q"] == "диван"
    assert g["filter_by"] == "is_public:true && is_published:true && brand:=`A`"
    assert g["include_fields"] == (
        "id,company_id,company_priority_rank,name,category_ids,category_name,has_discount,brand,is_custom"
    )
    assert g["highlight_fields"] == "none"
    assert (g["group_by"], g["group_limit"], g["page"], g["per_page"]) == ("company_id", 40, 1, 250)
    assert "facet_by" not in g
    assert "sort_by" not in g
    # Фасеты — отдельным обычным запросом: при group_by Typesense считает их по группам.
    (facets,) = [c for c in ts.calls if "facet_by" in c]
    assert facets["facet_by"] == "category_name,has_discount,brand,is_custom"
    assert facets["max_facet_values"] == 100 and facets["per_page"] == 0
    assert facets["q"] == "диван" and facets["filter_by"] == g["filter_by"]
    assert "group_by" not in facets
    # Подгрузка документов — те же фильтры плюс id, публичность не теряется.
    hydrate = ts.calls[-1]
    assert hydrate["q"] == "*" and "include_fields" not in hydrate
    assert hydrate["filter_by"] == "id:=[1,2,3] && is_public:true && is_published:true && brand:=`A`"


async def test_further_products_come_from_the_same_unfiltered_query():
    # Фильтр по компании меняет множество (Typesense подбирает опечатки с
    # учётом фильтра), поэтому дочитывается общая выдача.
    ts = FakeTypesense(_docs([(1, 30), (2, 30)]))
    await _service(ts, window=10, flat_page_size=8).search(ProductSearchRequest(q="x", brands=["A"], per_page=25))
    assert not any("company_id:=" in c["filter_by"] for c in ts.calls)
    flat = _flat_calls(ts)
    assert [(c["page"], c["per_page"]) for c in flat] == [(1, 8), (2, 8), (3, 8), (4, 8), (5, 8), (6, 8)]
    assert all(c["q"] == "x" and c["preset"] == "mobile_search_products" for c in flat)
    assert all("group_by" not in c and "facet_by" not in c for c in flat)
    assert all(c["filter_by"] == "is_public:true && is_published:true && brand:=`A`" for c in flat)


async def test_reading_stops_once_the_hungry_company_got_more():
    # Компании 1 нужны товары с 11-го: они на первой же странице общей выдачи.
    ts = FakeTypesense(_docs([(1, 30), (2, 30)]))
    await _service(ts, window=10, flat_page_size=25).search(ProductSearchRequest(q="x", per_page=19))
    assert [c["page"] for c in _flat_calls(ts)] == [1, 2, 3]


@pytest.mark.parametrize("window", [99, 10, 7, 1])
async def test_all_pages_serve_every_product_exactly_once(window):
    docs = _docs([(1, 40), (2, 10), (3, 13), (4, 1)])
    ts = FakeTypesense(docs)
    svc = _service(ts, window=window, flat_page_size=max(window, 3))
    seen = []
    for page in range(1, 20):
        resp = await svc.search(ProductSearchRequest(q="x", page=page, per_page=7))
        assert resp.found == 64
        seen += _ids(resp)
    assert sorted(seen, key=int) == [d["id"] for d in docs]


@pytest.mark.parametrize("window,flat", [(99, 250), (5, 7), (2, 3), (1, 1)])
async def test_interleaved_typesense_order_is_complete_and_keeps_company_order(window, flat):
    # В живой выдаче компании перемешаны; товары компании при дочитывании
    # обязаны встать в её собственном порядке.
    docs = [
        {"id": str(n), "company_id": (n * 7) % 5 + 1, "_score": TIER + (100 - n // 10), "name": f"т{n}"}
        for n in range(1, 101)
    ]
    ts = FakeTypesense(docs)
    svc = _service(ts, window=window, flat_page_size=flat)
    seen = []
    for page in range(1, 12):
        seen += _ids(await svc.search(ProductSearchRequest(q="x", page=page, per_page=10)))
    assert sorted(seen, key=int) == [d["id"] for d in docs]
    for company in range(1, 6):
        own = [i for i in seen if (int(i) * 7) % 5 + 1 == company]
        assert own == sorted(own, key=int)
    whole = _service(FakeTypesense(docs))
    reference = []
    for page in (1, 2):
        reference += _ids(await whole.search(ProductSearchRequest(q="x", page=page, per_page=50)))
    assert seen == reference


@pytest.mark.parametrize("window,flat", [(10, 250), (3, 4), (1, 1)])
async def test_order_does_not_depend_on_window_or_page_size(window, flat):
    docs = _docs([(1, 40), (2, 10), (3, 13)])
    big = await _service(FakeTypesense(docs), window=99).search(ProductSearchRequest(q="x", per_page=50))
    small = await _service(FakeTypesense(docs), window=window, flat_page_size=flat).search(
        ProductSearchRequest(q="x", per_page=50)
    )
    assert _ids(big) == _ids(small)


async def test_fetched_windows_are_kept_in_the_snapshot():
    ts = FakeTypesense(_docs([(1, 30), (2, 30)]))
    redis = FakeRedis()
    svc = _service(ts, redis, window=10, flat_page_size=20)
    # 22 позиции: компаниям не хватает первых окон по 10.
    await svc.search(ProductSearchRequest(q="x", page=2, per_page=11))
    assert _flat_calls(ts) != []
    ts.calls.clear()
    await svc.search(ProductSearchRequest(q="x", page=2, per_page=11))
    assert _flat_calls(ts) == [] and _group_calls(ts) == []
    (raw,) = redis.store.values()
    snap = json.loads(raw)
    assert snap["flat_pages"] == 3
    assert [len(c["items"]) for c in snap["companies"]] == [30, 30]


async def test_snapshot_is_reused_for_next_pages():
    ts = FakeTypesense(_docs([(1, 30), (2, 30)]))
    redis = FakeRedis()
    svc = _service(ts, redis)
    await svc.search(ProductSearchRequest(q="x"))
    ts.calls.clear()
    resp = await svc.search(ProductSearchRequest(q="x", page=2, facets=False))
    assert _group_calls(ts) == []
    assert resp.facet_counts is None and len(resp.hits) == 20
    (key,) = redis.store
    assert key.startswith("psearch:")
    assert redis.set.await_args.kwargs["ex"] == 600


async def test_snapshot_key_depends_on_query_and_filters_but_not_on_page():
    ts = FakeTypesense(_docs([(1, 3)]))
    redis = FakeRedis()
    svc = _service(ts, redis)
    await svc.search(ProductSearchRequest(q="x"))
    await svc.search(ProductSearchRequest(q=" X ", page=2, per_page=5, facets=False))
    assert len(redis.store) == 1
    await svc.search(ProductSearchRequest(q="x", city_id=1))
    await svc.search(ProductSearchRequest(q="y"))
    assert len(redis.store) == 3


async def test_lost_snapshot_is_rebuilt_to_the_same_order():
    docs = _docs([(1, 30), (2, 30), (3, 4)])
    first = await _service(FakeTypesense(docs), FakeRedis()).search(ProductSearchRequest(q="x", page=2))
    again = await _service(FakeTypesense(docs), FakeRedis()).search(ProductSearchRequest(q="x", page=2))
    assert first.hits == again.hits


@pytest.mark.parametrize("junk", ["not json", "{}", '{"found": 1, "facet_counts": [], "companies": [{"id": 1}]}'])
async def test_corrupt_snapshot_is_rebuilt(junk):
    ts = FakeTypesense(_docs([(1, 3)]))
    redis = FakeRedis()
    svc = _service(ts, redis)
    await svc.search(ProductSearchRequest(q="x"))
    key = next(iter(redis.store))
    redis.store[key] = junk
    resp = await svc.search(ProductSearchRequest(q="x"))
    assert len(resp.hits) == 3


async def test_product_gone_since_snapshot_is_skipped():
    ts = FakeTypesense(_docs([(1, 6)]))
    svc = _service(ts)
    await svc.search(ProductSearchRequest(q="x"))
    ts.docs = [d for d in ts.docs if d["id"] != "2"]
    resp = await svc.search(ProductSearchRequest(q="x"))
    assert _ids(resp) == ["1", "3", "4", "5", "6"]


async def test_index_shrinking_between_windows_does_not_loop():
    ts = FakeTypesense(_docs([(1, 30), (2, 5)]))
    redis = FakeRedis()
    svc = _service(ts, redis, window=10, flat_page_size=10)
    await svc.search(ProductSearchRequest(q="x", per_page=5))
    ts.docs = [d for d in ts.docs if int(d["id"]) <= 14 or d["company_id"] != 1]
    seen = []
    for page in range(1, 10):
        seen += _ids(await svc.search(ProductSearchRequest(q="x", page=page, per_page=5)))
    assert len(seen) == len(set(seen))
    assert set(seen) == {d["id"] for d in ts.docs}


async def test_priority_company_gets_four_per_round_and_ties_go_to_priority():
    docs = _docs([(1, 20), (2, 20)])
    for d in docs:
        if d["company_id"] == 2:
            d["company_priority_rank"] = 4
    resp = await _service(FakeTypesense(docs)).search(ProductSearchRequest(q="x", per_page=14))
    companies = [h["document"]["company_id"] for h in resp.hits]
    assert companies[0] == 2
    # Круг — 4 приоритетной и 2 обычной: два круга и начало третьего.
    assert companies[:12].count(2) == 8 and companies[:12].count(1) == 4
    assert max(n for _, n in _runs(resp)) <= 3


async def test_more_than_one_page_of_groups_is_collected():
    docs = _docs([(c, 1) for c in range(1, 301)])
    ts = FakeTypesense(docs)
    svc = _service(ts)
    seen = []
    for page in range(1, 7):
        seen += _ids(await svc.search(ProductSearchRequest(q="x", page=page, per_page=50)))
    assert [c["page"] for c in _group_calls(ts)] == [1, 2]
    assert len([c for c in ts.calls if "facet_by" in c]) == 1
    assert sorted(seen, key=int) == [str(i) for i in range(1, 301)]


@pytest.mark.parametrize("sort,sort_by", [
    (ProductSearchSort.PRICE_ASC, "price:asc,_text_match:desc"),
    (ProductSearchSort.NEWEST, "created_at:desc,_text_match:desc"),
])
async def test_explicit_sort_passes_through_without_mosaic(sort, sort_by):
    docs = _docs([(1, 30), (2, 5)])
    ts = FakeTypesense(docs)
    redis = FakeRedis()
    resp = await _service(ts, redis).search(ProductSearchRequest(q="x", sort=sort, page=2, per_page=10))
    call = ts.calls[-1]
    assert call["sort_by"] == sort_by and (call["page"], call["per_page"]) == (2, 10)
    assert "include_fields" not in call and "group_by" not in call
    # Мусора нет — фильтр запроса прежний.
    assert call["filter_by"] == "is_public:true && is_published:true"
    assert _ids(resp) == [d["id"] for d in docs[10:20]]
    assert resp.found == 35 and resp.facet_counts == FACETS


async def test_explicit_sort_without_facets():
    ts = FakeTypesense(_docs([(1, 3)]))
    resp = await _service(ts).search(
        ProductSearchRequest(q="x", sort=ProductSearchSort.PRICE_DESC, facets=False)
    )
    assert "facet_by" not in ts.calls[-1] and resp.facet_counts is None


async def test_typesense_failure_raises_unavailable():
    ts = FakeTypesense(_docs([(1, 3)]))
    ts.fail = True
    with pytest.raises(ProductSearchUnavailable):
        await _service(ts).search(ProductSearchRequest(q="x"))


async def test_typesense_error_inside_result_raises_unavailable():
    async def broken(searches):
        return [{"error": "Could not find a filter field", "code": 404} for _ in searches]
    with pytest.raises(ProductSearchUnavailable):
        await _service(broken).search(ProductSearchRequest(q="x"))


async def test_page_past_the_end_is_empty_without_document_request():
    ts = FakeTypesense(_docs([(1, 5)]))
    resp = await _service(ts).search(ProductSearchRequest(q="x", page=3))
    assert resp.hits == [] and resp.found == 5
    assert all("id:=" not in c["filter_by"] for c in ts.calls)


async def test_nothing_found():
    ts = FakeTypesense([])
    resp = await _service(ts).search(ProductSearchRequest(q="x"))
    assert resp.found == 0 and resp.hits == [] and resp.facet_counts == FACETS
    assert len(ts.calls) == 2


# ─── Мусор: обрубки основы, префикс по ним, латинские двойники ──────────────


async def test_stem_stubs_leave_the_list():
    """«ванна»: ламинат «Ван Грей» и «Дуб Ваниль» — не ванны."""
    resp = await _service(FakeTypesense(BATHS)).search(ProductSearchRequest(q="ванна"))
    assert sorted(_ids(resp)) == ["1", "3", "5"]


async def test_count_and_facets_exclude_the_stubs():
    """Счётчик вкладки и фильтры — без ламината: иначе по «ванне» среди
    категорий стоял бы «Ламинат», а среди брендов — Peli."""
    ts = FakeTypesense(BATHS)
    resp = await _service(ts).search(ProductSearchRequest(q="ванна"))
    assert resp.found == 3
    assert resp.facet_counts == BATH_FACETS


async def test_junk_is_never_excluded_by_a_filter():
    """Лишний фильтр меняет само множество: Typesense разворачивает префикс
    среди уже отфильтрованных документов. На проде «полы» с `id:!=[мусор]`
    вместо 81 товара дали 100 — пришли POLTRONA FRAU."""
    ts = FakeTypesense(BATHS)
    await _service(ts).search(ProductSearchRequest(q="ванна"))
    await _service(ts).search(ProductSearchRequest(q="ванна", sort=ProductSearchSort.PRICE_ASC))
    assert not any("id:!=" in c["filter_by"] for c in ts.calls)


async def test_explicit_sort_skips_the_stubs():
    """Сортировка по цене держится, пока человек вводит новые запросы, —
    мусор уходит и из неё."""
    ts = FakeTypesense(BATHS)
    resp = await _service(ts).search(ProductSearchRequest(q="ванна", sort=ProductSearchSort.PRICE_ASC))
    sorted_calls = [c for c in ts.calls if "sort_by" in c]
    assert sorted_calls and all(c["sort_by"] == "price:asc,_text_match:desc" for c in sorted_calls)
    assert all(c["filter_by"] == "is_public:true && is_published:true" for c in sorted_calls)
    assert _ids(resp) == ["1", "3", "5"]
    assert resp.found == 3 and resp.facet_counts == BATH_FACETS


async def test_explicit_sort_pages_are_full_and_end_where_the_count_says():
    """Приложение листает, пока page × per_page < found. Мусор, выброшенный со
    страницы, делал страницы короче, и приложение останавливалось раньше конца:
    на проде по «ванне» с сортировкой по цене приходило 69 товаров из 99."""
    ts = FakeTypesense(BATHS)
    svc = _service(ts, FakeRedis())
    pages = [
        await svc.search(ProductSearchRequest(q="ванна", sort=ProductSearchSort.PRICE_ASC, page=n, per_page=2))
        for n in (1, 2)
    ]
    assert [_ids(r) for r in pages] == [["1", "3"], ["5"]]
    assert all(r.found == 3 for r in pages)


async def test_junk_in_the_head_makes_the_snapshot_read_everything():
    """Мусор в первом окне — выдача дочитывается сразу: иначе счётчик и фильтры
    врали бы на мусор за окном (прод, «полы»: 10 керамогранитов POLI за 99-м
    товаром Древосила)."""
    ts = FakeTypesense(_named([
        (1, "Ламинат «Ван Грей»", "Ламинат"),
        (1, "Ванна 1", "Ванны"),
        (1, "Ламинат «Ван Браун»", "Ламинат"),
        (1, "Ванна 2", "Ванны"),
        (2, "Ванна 3", "Ванны"),
    ]))
    redis = FakeRedis()
    resp = await _service(ts, redis, window=1, flat_page_size=2).search(ProductSearchRequest(q="ванна"))
    assert sorted(_ids(resp)) == ["2", "4", "5"]
    assert resp.found == 3
    assert resp.facet_counts[0] == _facet("category_name", [("Ванны", 3)])
    snap = json.loads(next(iter(redis.store.values())))
    assert sorted(snap["junk"], key=int) == ["1", "3"]


async def test_synonym_matches_stay():
    """«стул» → «Кресла» — словарь синонимов, его завели нарочно."""
    ts = FakeTypesense(_named([(1, "Стул барный Винчи"), (2, "Кресло ТУТТИ", "Кресла"), (1, "Стул Бордо")]))
    resp = await _service(ts).search(ProductSearchRequest(q="стул"))
    assert sorted(_ids(resp)) == ["1", "2", "3"] and resp.found == 3
    assert not any("id:!=" in c["filter_by"] for c in ts.calls)


async def test_misspelled_query_is_left_alone():
    """«двирь»: настоящего слова нет ни у кого — это опечатка в запросе, а не
    мусор в выдаче. Typesense нашёл двери, их и показываем."""
    ts = FakeTypesense(_named([(1, "Дверь входная"), (2, "Дверное полотно Linea"), (1, "Дверь межкомнатная")]))
    resp = await _service(ts).search(ProductSearchRequest(q="двирь"))
    assert sorted(_ids(resp)) == ["1", "2", "3"] and resp.found == 3
    assert not any("id:!=" in c["filter_by"] for c in ts.calls)


async def test_stubs_met_while_reading_further_are_dropped_and_remembered():
    """За окном компании мусор тоже встречается: дочитанное фильтруется тем же
    правилом и запоминается в снимке — для сортировки по цене."""
    ts = FakeTypesense(_named([
        (1, "Ванна 1"), (1, "Ванна 2"), (1, "Ламинат «Ван Грей»"), (1, "Ванна 3"), (2, "Ванна 4"),
    ]))
    redis = FakeRedis()
    resp = await _service(ts, redis, window=1, flat_page_size=2).search(ProductSearchRequest(q="ванна"))
    assert sorted(_ids(resp)) == ["1", "2", "4", "5"]
    (raw,) = redis.store.values()
    assert json.loads(raw)["junk"] == ["3"]


# ─── Фильтры и фасеты по характеристикам ─────────────────────────────────────


class AttrTypesense(FakeTypesense):
    """Как FakeTypesense, но фасет по f_*/fn_* несёт filter_by своего запроса —
    видно, с каким условием его считали."""

    def _one(self, s: dict) -> dict:
        result = super()._one(s)
        if "facet_by" in s:
            fields = s["facet_by"].split(",")
            base = [f for f in result.get("facet_counts", []) if f["field_name"] in fields]
            attrs = [
                {"field_name": f, "counts": [{"value": s["filter_by"], "count": 1}],
                 "sampled": False, "stats": {"total_values": 1}}
                for f in fields if f.startswith(("f_", "fn_"))
            ]
            result["facet_counts"] = (base or result.get("facet_counts", [])) + attrs
        return result


def _known(*fields):
    calls = []

    async def known():
        calls.append(1)
        return frozenset(fields)

    known.calls = calls
    return known


def _attr_service(ts, redis=None, known=None):
    return ProductSearchService(
        redis or FakeRedis(), multi_search=ts, known_fields=known or _known("f_tsvet", "fn_shirina"),
        categories=_no_categories,
    )


def _attr_facet(resp, field):
    (facet,) = [f for f in resp.facet_counts if f["field_name"] == field]
    return facet


async def test_attribute_filter_reaches_every_typesense_request():
    ts = AttrTypesense(_docs([(1, 3)]))
    await _attr_service(ts).search(ProductSearchRequest(
        category_ids=[412], attributes=[{"field": "fn_shirina", "min": 1500, "max": 2500}],
    ))
    want = "is_public:true && is_published:true && category_ids:=[412] && fn_shirina:[1500..2500]"
    # Подгрузка документов добавляет `id:=[…] && ` в начало — остальное то же.
    assert {re.sub(r"^id:=\[[\d,]+\] && ", "", c["filter_by"]) for c in ts.calls} == {want}


async def test_attribute_facets_come_after_the_base_ones_in_requested_order():
    ts = AttrTypesense(_docs([(1, 3)]))
    resp = await _attr_service(ts).search(ProductSearchRequest(
        category_ids=[412], facet_attributes=["fn_shirina", "f_tsvet"],
    ))
    names = [f["field_name"] for f in resp.facet_counts]
    assert names[-2:] == ["fn_shirina", "f_tsvet"]
    # Невыбранные характеристики — одним запросом.
    (attr_call,) = [c for c in ts.calls if "facet_by" in c and "f_tsvet" in c["facet_by"]]
    assert attr_call["facet_by"] == "fn_shirina,f_tsvet" and attr_call["per_page"] == 0


async def test_selected_attribute_is_counted_without_its_own_condition():
    ts = AttrTypesense(_docs([(1, 3)]))
    resp = await _attr_service(ts).search(ProductSearchRequest(
        category_ids=[412],
        attributes=[{"field": "f_tsvet", "values": ["Серый"]}, {"field": "fn_shirina", "min": 1500}],
        facet_attributes=["f_tsvet", "fn_shirina"],
    ))
    base = "is_public:true && is_published:true && category_ids:=[412]"
    # Цвет — без условия по цвету, но с шириной; ширина — наоборот.
    assert _attr_facet(resp, "f_tsvet")["counts"][0]["value"] == f"{base} && fn_shirina:>=1500"
    assert _attr_facet(resp, "fn_shirina")["counts"][0]["value"] == f"{base} && f_tsvet:=`Серый`"


async def test_unknown_field_gives_empty_facet_and_empty_result_not_503():
    ts = AttrTypesense(_docs([(1, 3)]))
    resp = await _attr_service(ts, known=_known("f_tsvet")).search(ProductSearchRequest(
        attributes=[{"field": "fn_glubina", "min": 1}], facet_attributes=["fn_glubina", "f_tsvet"],
    ))
    assert _attr_facet(resp, "fn_glubina") == {
        "counts": [], "field_name": "fn_glubina", "sampled": False, "stats": {"total_values": 0},
    }
    # В Typesense не ушло ни одного запроса с неизвестным полем.
    assert not any("fn_glubina" in c["filter_by"] or "fn_glubina" in c.get("facet_by", "") for c in ts.calls)
    assert all("is_public:false" in c["filter_by"] for c in ts.calls)


async def test_schema_is_not_read_for_a_plain_search():
    known = _known("f_tsvet")
    await _attr_service(AttrTypesense(_docs([(1, 3)])), known=known).search(ProductSearchRequest(q="x"))
    assert known.calls == []


async def test_schema_read_failure_is_unavailable():
    async def broken():
        raise RuntimeError("typesense down")

    with pytest.raises(ProductSearchUnavailable):
        await _attr_service(AttrTypesense(_docs([(1, 3)])), known=broken).search(
            ProductSearchRequest(facet_attributes=["f_tsvet"])
        )


async def test_attribute_facets_are_cached_between_pages():
    ts = AttrTypesense(_docs([(1, 30)]))
    redis = FakeRedis()
    svc = _attr_service(ts, redis)
    req = dict(category_ids=[412], facet_attributes=["f_tsvet"], per_page=10)
    await svc.search(ProductSearchRequest(**req))
    before = len([c for c in ts.calls if "f_tsvet" in c.get("facet_by", "")])
    await svc.search(ProductSearchRequest(**req, page=2))
    assert len([c for c in ts.calls if "f_tsvet" in c.get("facet_by", "")]) == before == 1


async def test_explicit_sort_carries_attribute_facets_too():
    ts = AttrTypesense(_docs([(1, 3)]))
    resp = await _attr_service(ts).search(ProductSearchRequest(
        sort=ProductSearchSort.PRICE_ASC, attributes=[{"field": "fn_shirina", "max": 900}],
        facet_attributes=["fn_shirina"],
    ))
    assert ts.calls[0]["filter_by"].endswith("fn_shirina:<=900")
    assert _attr_facet(resp, "fn_shirina")["counts"][0]["value"] == "is_public:true && is_published:true"


async def test_no_attribute_facets_without_facets_flag():
    ts = AttrTypesense(_docs([(1, 3)]))
    resp = await _attr_service(ts).search(ProductSearchRequest(facets=False, facet_attributes=["f_tsvet"]))
    assert resp.facet_counts is None
    assert not any("f_tsvet" in c.get("facet_by", "") for c in ts.calls)
