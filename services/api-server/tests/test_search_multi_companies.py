"""Ветка компаний общего поиска: имя + «кто это продаёт», склейка, город, страницы."""
import re

import pytest

from app.models.search_multi import CompaniesBranch
from app.services.search_multi.companies import CompanySearch

pytestmark = pytest.mark.asyncio


class FakeTypesense:
    """companies и products в памяти.

    name_hits — id компаний, совпавших по имени, в порядке Typesense;
    sellers — (company_id, число товаров, оценка лучшего, priority_rank[, товары]),
    товары — список _product(); без них у продавца один безымянный товар;
    companies — документы коллекции companies.
    """

    def __init__(self, *, name_hits=(), sellers=(), companies=()):
        self.name_hits = list(name_hits)
        self.sellers = list(sellers)
        self.companies = {str(c["id"]): c for c in companies}
        self.calls: list[dict] = []

    async def __call__(self, searches: list[dict]) -> list[dict]:
        return [self._one(s) for s in searches]

    def _one(self, s: dict) -> dict:
        self.calls.append(s)
        filter_by = s.get("filter_by", "")
        if s["collection"] == "products":
            groups = []
            for cid, count, score, rank, *rest in self.sellers:
                company = self.companies.get(str(cid))
                if _names_city(filter_by) and not (company and _in_city(company, filter_by)):
                    continue
                products = rest[0] if rest else [_product(s["q"])]
                groups.append({
                    "group_key": [str(cid)],
                    "found": count,
                    "hits": [
                        _product_hit(cid, i, score, rank, product)
                        for i, product in enumerate(products[:s.get("group_limit", 1)])
                    ],
                })
            return {"found": len(groups), "grouped_hits": groups}
        m = re.match(r"id:=\[([\d,]+)\]", filter_by)
        if m:
            ids = m.group(1).split(",")
            # Typesense отдаёт по id в своём порядке, не в запрошенном.
            docs = [self.companies[i] for i in sorted(ids, reverse=True) if i in self.companies]
        elif s["q"] == "*":
            docs = list(self.companies.values())
        else:
            docs = [self.companies[i] for i in self.name_hits if i in self.companies]
        docs = [d for d in docs if _in_city(d, filter_by)]
        start = (s["page"] - 1) * s["per_page"]
        return {"found": len(docs), "hits": [{"document": dict(d)} for d in docs[start:start + s["per_page"]]]}


def _names_city(filter_by: str) -> bool:
    return "city_ids" in filter_by


def _in_city(company: dict, filter_by: str) -> bool:
    """city_ids:=[N] — только этот город; с «|| is_nationwide:true» — и вся Россия."""
    m = re.search(r"city_ids:=\[(\d+)\]", filter_by)
    if not m:
        return True
    if int(m.group(1)) in company.get("city_ids", []):
        return True
    return "is_nationwide:true" in filter_by and company.get("is_nationwide", False)


def _product(name: str, *, category: str | None = None, image: bool = True) -> dict:
    """Товар, как его отдаёт Typesense: слова, по которым он нашёлся, лежат в
    name и category_name документа — по ним сервер и судит."""
    return {"name": name, "category": category, "image": image}


def _product_hit(cid, i: int, score: int, rank, product: dict) -> dict:
    document = {"id": f"{cid}-{i}", "name": product["name"], "company_id": cid, **_rank_field(rank)}
    if product["category"]:
        document["category_name"] = product["category"]
    if product["image"]:
        document["image_thumbnail"] = f"https://s3/{cid}-{i}_thumb512.webp"
    return {"document": document, "text_match_info": {"score": str(score)}}


def _rank_field(rank) -> dict:
    return {"company_priority_rank": rank} if rank else {}


def _company(cid: int, name: str, city_ids=(1,), nationwide: bool = False) -> dict:
    return {"id": str(cid), "name": name, "city_ids": list(city_ids), "is_nationwide": nationwide}


def _branch(**kw) -> CompaniesBranch:
    return CompaniesBranch(collection="companies", **kw)


def _ids(result: dict) -> list[str]:
    return [h["document"]["id"] for h in result["hits"]]


async def test_product_query_returns_sellers_not_lookalike_names():
    """«стул»: по имени никого (опечатки выключены), в выдаче — кто продаёт."""
    ts = FakeTypesense(
        sellers=[(73, 184, 900, None), (70, 39, 900, None)],
        companies=[_company(73, "AP home"), _company(70, "ДВЕРЯГИН"), _company(5, "Студия тепла")],
    )
    result = await CompanySearch(ts).search(_branch(q="Стул "))

    assert _ids(result) == ["73", "70"]
    assert result["found"] == 2
    name, sellers = ts.calls[0], ts.calls[1]
    assert (name["collection"], name["q"], name["num_typos"]) == ("companies", "стул", 0)
    assert (sellers["collection"], sellers["q"]) == ("products", "стул")
    assert sellers["query_by"] == "name,category_name"
    assert (sellers["group_by"], sellers["group_limit"]) == ("company_id", 3)


async def test_name_matches_go_first_and_are_not_duplicated():
    ts = FakeTypesense(
        name_hits=["5"],
        sellers=[(73, 10, 900, None), (5, 3, 800, None)],
        companies=[_company(73, "AP home"), _company(5, "Мебель Групп")],
    )
    result = await CompanySearch(ts).search(_branch(q="мебель"))
    assert _ids(result) == ["5", "73"]


async def test_sellers_order_is_score_then_count_then_priority():
    ts = FakeTypesense(
        sellers=[(1, 5, 800, None), (2, 5, 900, None), (3, 50, 900, None), (4, 50, 900, 2)],
        companies=[_company(i, f"c{i}") for i in range(1, 5)],
    )
    result = await CompanySearch(ts).search(_branch(q="стул"))
    assert _ids(result) == ["4", "3", "2", "1"]


async def test_client_filter_narrows_both_name_search_and_documents():
    """Город клиента применяется к компаниям; found считает то, что осталось."""
    ts = FakeTypesense(
        sellers=[(73, 10, 900, None), (70, 9, 900, None)],
        companies=[_company(73, "AP home", city_ids=[2]), _company(70, "ДВЕРЯГИН", city_ids=[1])],
    )
    result = await CompanySearch(ts).search(_branch(q="стул", filter_by="city_ids:=[1]"))

    assert _ids(result) == ["70"]
    assert result["found"] == 1
    name, sellers, docs = ts.calls
    assert name["filter_by"] == "city_ids:=[1]"
    assert "city_ids" not in sellers["filter_by"]
    assert docs["filter_by"] == "id:=[73,70] && (city_ids:=[1])"


async def test_pages_are_slices_of_one_order():
    ts = FakeTypesense(
        sellers=[(i, 100 - i, 900, None) for i in range(1, 6)],
        companies=[_company(i, f"c{i}") for i in range(1, 6)],
    )
    search = CompanySearch(ts)
    first = await search.search(_branch(q="стул", per_page=2))
    second = await search.search(_branch(q="стул", per_page=2, page=2))
    beyond = await search.search(_branch(q="стул", per_page=2, page=9))

    assert (_ids(first), _ids(second), _ids(beyond)) == (["1", "2"], ["3", "4"], [])
    assert first["found"] == second["found"] == beyond["found"] == 5
    assert second["page"] == 2


async def test_empty_query_is_a_plain_listing():
    ts = FakeTypesense(companies=[_company(1, "a"), _company(2, "b")])
    result = await CompanySearch(ts).search(_branch(q="  ", per_page=1))

    assert result["found"] == 2 and _ids(result) == ["1"]
    assert [c["collection"] for c in ts.calls] == ["companies"]
    assert "num_typos" not in ts.calls[0]


async def test_nothing_found_makes_no_document_request():
    ts = FakeTypesense()
    result = await CompanySearch(ts).search(_branch(q="стул"))
    assert result == {"found": 0, "page": 1, "hits": []}
    assert len(ts.calls) == 2


async def test_non_numeric_company_id_never_reaches_the_filter():
    ts = FakeTypesense(sellers=[("1] || id:!=[0", 5, 900, None), (2, 1, 800, None)], companies=[_company(2, "b")])
    result = await CompanySearch(ts).search(_branch(q="стул"))
    assert _ids(result) == ["2"]
    assert ts.calls[2]["filter_by"] == "id:=[2]"


async def test_typesense_error_in_a_result_is_raised():
    async def broken(searches):
        return [{"code": 404, "error": "preset not found"} for _ in searches]

    with pytest.raises(RuntimeError):
        await CompanySearch(broken).search(_branch(q="стул"))


# --- Город: city_id разворачивается сервером, как у товарной ветки -----------

_CITY = "(city_ids:=[792] || is_nationwide:true)"


async def test_city_keeps_local_and_nationwide_companies():
    """Ростов: своя компания и та, что возит по всей России; чужой город — мимо.

    Фильтр приложения city_ids:=[792] выбрасывал вторую — на проде 28 компаний
    из 43 работают по всей России и city_ids у них пуст.
    """
    ts = FakeTypesense(
        sellers=[(1, 10, 900, None), (2, 9, 900, None), (3, 8, 900, None)],
        companies=[
            _company(1, "Местная", city_ids=[792]),
            _company(2, "По всей России", city_ids=[], nationwide=True),
            _company(3, "Из Краснодара", city_ids=[5]),
        ],
    )
    result = await CompanySearch(ts).search(_branch(q="диваны", city_id=792))

    assert _ids(result) == ["1", "2"]
    assert result["found"] == 2


async def test_city_goes_into_all_three_queries():
    ts = FakeTypesense(sellers=[(1, 10, 900, None)], companies=[_company(1, "a", city_ids=[792])])
    await CompanySearch(ts).search(_branch(q="диваны", city_id=792))

    name, sellers, docs = ts.calls
    assert name["filter_by"] == _CITY
    assert sellers["filter_by"] == f"is_published:true && {_CITY}"
    assert docs["filter_by"] == f"id:=[1] && {_CITY}"


async def test_city_and_client_filter_are_both_applied():
    """Старое поле не отнимается: пришли оба — складываются через &&."""
    ts = FakeTypesense(sellers=[(1, 10, 900, None)], companies=[_company(1, "a", city_ids=[792])])
    await CompanySearch(ts).search(_branch(q="диваны", city_id=792, filter_by="priority_rank:<5"))

    name, sellers, docs = ts.calls
    assert name["filter_by"] == f"{_CITY} && (priority_rank:<5)"
    # Фильтр клиента к продавцам не относится, город — относится.
    assert sellers["filter_by"] == f"is_published:true && {_CITY}"
    assert docs["filter_by"] == f"id:=[1] && {_CITY} && (priority_rank:<5)"


async def test_empty_query_listing_respects_city():
    ts = FakeTypesense(companies=[
        _company(1, "Местная", city_ids=[792]),
        _company(2, "По всей России", city_ids=[], nationwide=True),
        _company(3, "Из Краснодара", city_ids=[5]),
    ])
    result = await CompanySearch(ts).search(_branch(q="", city_id=792))

    assert _ids(result) == ["1", "2"]
    assert ts.calls[0]["filter_by"] == _CITY


@pytest.mark.parametrize("bad", [0, -1, "792 || id:>0"])
async def test_city_id_must_be_a_positive_id(bad):
    with pytest.raises(ValueError):
        _branch(q="диваны", city_id=bad)


# --- Запрос продавцов: три товара, поля карточки, префикс не трогаем --------


async def test_sellers_query_asks_for_three_card_ready_products():
    ts = FakeTypesense(sellers=[(1, 10, 900, None)], companies=[_company(1, "a")])
    await CompanySearch(ts).search(_branch(q="диваны"))

    sellers = ts.calls[1]
    assert sellers["group_limit"] == 3
    assert set(sellers["include_fields"].split(",")) == {
        "id", "name", "image_thumbnail", "company_id", "company_priority_rank", "category_name",
    }
    # Слова судятся по полям документа: подсветка всех полей поднимала время
    # Typesense с 27 до 300 мс на запрос.
    assert sellers["highlight_fields"] == "none"
    # prefix: false ломал набор по буквам: «дива» — одна ванна вместо 13 компаний.
    assert "prefix" not in sellers


# --- Порядок: совпадение в категории выше score -----------------------------


async def test_category_match_outranks_a_better_score():
    """«ванны»: полка «Ванны» сильнее смесителя, у которого слово только в названии."""
    ts = FakeTypesense(
        sellers=[
            (56, 3, 900, None, [_product("Смеситель для ванны", category="Смесители")]),
            (1, 92, 800, None, [_product("Ванна акриловая MIRSANT", category="Ванны")]),
        ],
        companies=[_company(56, "GOOD ROOM"), _company(1, "СантехДар")],
    )
    result = await CompanySearch(ts).search(_branch(q="ванны"))
    assert _ids(result) == ["1", "56"]


async def test_category_match_counts_by_the_stem_not_the_exact_form():
    """«ванны» и «ванной» — одна основа, совпадение в категории честное."""
    ts = FakeTypesense(
        sellers=[
            (56, 3, 900, None, [_product("Смеситель для ванны", category="Смесители")]),
            (41, 3, 800, None, [_product("Набор «Геометрия»", category="Аксессуары для ванной")]),
        ],
        companies=[_company(56, "GOOD ROOM"), _company(41, "СОН И СОВА")],
    )
    result = await CompanySearch(ts).search(_branch(q="ванны"))
    assert _ids(result) == ["41", "56"]


async def test_category_match_is_found_on_any_of_the_three_products():
    """Название весит 12, категория 9: первым в группе может стоять товар,
    совпавший названием, а совпавший категорией — вторым."""
    ts = FakeTypesense(
        sellers=[
            (80, 16, 900, None, [_product("Смеситель для ванны", category="Смесители")]),
            (56, 3, 800, None, [
                _product("Смеситель для ванны", category="Смесители"),
                _product("Ванна отдельностоящая", category="Ванны"),
            ]),
        ],
        companies=[_company(80, "Смесители.ру"), _company(56, "GOOD ROOM")],
    )
    result = await CompanySearch(ts).search(_branch(q="ванны"))
    assert _ids(result) == ["56", "80"]


async def test_seller_matched_only_through_a_synonym_is_dropped():
    """«стул» → «Кресла» пришёл через словарь синонимов: у I"CI одни кресла."""
    ts = FakeTypesense(
        sellers=[
            (4, 7, 900, None, [_product("Кресло ТУТТИ", category="Кресла")]),
            (70, 39, 800, None, [_product("Стул барный Винчи")]),
        ],
        companies=[_company(4, 'I"CI'), _company(70, "ДВЕРЯГИН")],
    )
    result = await CompanySearch(ts).search(_branch(q="стул"))
    assert _ids(result) == ["70"]


async def test_stem_stub_in_product_name_drops_the_seller():
    """«ванна»: стеммер режет до «ван», и ламинат «Ван Грей» совпадал словом
    целиком. Обрубок основы — не совпадение, продавец ламината уходит."""
    ts = FakeTypesense(
        sellers=[
            (80, 16, 900, None, [_product("Ламинат Peli «Ван Грей»")] * 3),
            (1, 92, 800, None, [_product("Ванна акриловая MIRSANT")]),
        ],
        companies=[_company(80, "Древосил"), _company(1, "СантехДар")],
    )
    result = await CompanySearch(ts).search(_branch(q="ванна"))
    assert _ids(result) == ["1"]


async def test_prefix_on_the_stub_drops_the_seller_too():
    """Префикс ищет по той же основе «ван»: «Ваниль», VANITY — мимо."""
    ts = FakeTypesense(
        sellers=[
            (50, 11, 900, None, [_product("Кварц-винил Дуб Ваниль")]),
            (73, 1, 900, None, [_product("Зеркало VANITY")]),
            (56, 3, 800, None, [_product("Смеситель для ванны")]),
        ],
        companies=[_company(50, "ПОЛЫ.com"), _company(73, "AP home"), _company(56, "GOOD ROOM")],
    )
    result = await CompanySearch(ts).search(_branch(q="ванны"))
    assert _ids(result) == ["56"]


async def test_typing_keeps_the_words_the_query_is_the_start_of():
    """Приложение ищет по мере ввода: на «дива» диваны остаются."""
    ts = FakeTypesense(
        sellers=[(41, 196, 900, None, [_product("Диван «Луна»")])],
        companies=[_company(41, "СОН И СОВА")],
    )
    result = await CompanySearch(ts).search(_branch(q="дива"))
    assert _ids(result) == ["41"]


@pytest.mark.parametrize(("q", "token"), [("окна", "Окно"), ("полы", "полов"), ("обои", "обоев"), ("стулья", "Стул")])
async def test_other_forms_of_a_short_word_are_kept(q, token):
    """У слов из четырёх букв окончание — четвёртая буква: сравниваем три."""
    ts = FakeTypesense(sellers=[(1, 5, 900, None, [_product(f"{token} в наличии")])], companies=[_company(1, "a")])
    result = await CompanySearch(ts).search(_branch(q=q))
    assert _ids(result) == ["1"]


async def test_only_real_matches_become_matched_products():
    ts = FakeTypesense(
        sellers=[(1, 5, 900, None, [
            _product("Ванна «Ялта»"),
            _product("Ламинат «Ван Грей»"),
            _product("Ванна «Алушта»"),
        ])],
        companies=[_company(1, "СантехДар")],
    )
    result = await CompanySearch(ts).search(_branch(q="ванна"))

    (hit,) = result["hits"]
    assert [p["name"] for p in hit["matched_products"]] == ["Ванна «Ялта»", "Ванна «Алушта»"]


# --- Ответ: найденные товары рядом с документом -----------------------------


async def test_matched_products_ride_beside_the_document():
    ts = FakeTypesense(
        sellers=[(41, 196, 900, 3, [
            _product("Диван «Луна»", category="Диваны"),
            _product("Диван «Марс»", category="Диваны"),
            _product("Диван «Венера»", category="Диваны"),
        ])],
        companies=[_company(41, "СОН И СОВА")],
    )
    result = await CompanySearch(ts).search(_branch(q="диваны"))

    (hit,) = result["hits"]
    assert hit["document"]["name"] == "СОН И СОВА"
    assert hit["matched_count"] == 196
    assert [p["name"] for p in hit["matched_products"]] == ["Диван «Луна»", "Диван «Марс»", "Диван «Венера»"]
    # Ровно поля карточки, как у assortments() в приложении; ранг — служебный.
    assert set(hit["matched_products"][0]) == {"id", "name", "image_thumbnail", "company_id"}


async def test_name_only_company_has_no_matched_products():
    ts = FakeTypesense(
        name_hits=["5", "6"],
        sellers=[(6, 2, 900, None, [_product("Мебель для кухни")])],
        companies=[_company(5, "Мебель Групп"), _company(6, "Мебель Про")],
    )
    result = await CompanySearch(ts).search(_branch(q="мебель"))

    by_id = {h["document"]["id"]: h for h in result["hits"]}
    assert (by_id["5"]["matched_products"], by_id["5"]["matched_count"]) == ([], 0)
    # Нашлась и по имени, и среди продавцов — товары у неё есть.
    assert [p["name"] for p in by_id["6"]["matched_products"]] == ["Мебель для кухни"]
    assert by_id["6"]["matched_count"] == 2


async def test_product_without_picture_is_left_out_but_still_counted():
    """Полоса карточки всё равно выбросит товар без картинки; компания с пустым
    массивом и matched_count > 0 честно откатывается на ассортимент."""
    ts = FakeTypesense(
        sellers=[(1, 5, 900, None, [
            _product("Ванна «Ялта»"),
            _product("Ванна без фото", image=False),
            _product("Ванна «Алушта»"),
        ])],
        companies=[_company(1, "СантехДар")],
    )
    result = await CompanySearch(ts).search(_branch(q="ванны"))

    (hit,) = result["hits"]
    assert [p["name"] for p in hit["matched_products"]] == ["Ванна «Ялта»", "Ванна «Алушта»"]
    assert hit["matched_count"] == 5


async def test_empty_query_listing_has_no_matched_keys():
    ts = FakeTypesense(companies=[_company(1, "a")])
    result = await CompanySearch(ts).search(_branch(q="*"))
    assert set(result["hits"][0]) == {"document"}
