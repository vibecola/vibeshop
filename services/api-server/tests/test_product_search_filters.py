"""Сборка filter_by/sort_by поиска товаров и валидация тела запроса."""
import pytest
from pydantic import ValidationError

from app.models.product_search import ProductSearchRequest, ProductSearchSort
from app.services.product_search.filters import build_filter_by, build_sort_by, normalize_query

BASE = "is_public:true && is_published:true"


def _req(**kw) -> ProductSearchRequest:
    return ProductSearchRequest(**kw)


def test_publicity_is_always_filtered():
    assert build_filter_by(_req(q="диван")) == BASE


def test_all_filters_in_app_order():
    f = build_filter_by(_req(
        q="x", city_id=7, category_ids=[3, 4], brands=["Ikea"], min_price=10, max_price=20,
        discount=True, is_custom=False,
    ))
    assert f == (
        f"{BASE} && (city_ids:=[7] || is_nationwide:true) && category_ids:=[3,4]"
        " && has_discount:true && price:>=10 && price:<=20 && brand:=`Ikea` && is_custom:=false"
    )


def test_category_ids_take_precedence_over_names():
    f = build_filter_by(_req(category_ids=[3], category_names=["Диваны"]))
    assert f == f"{BASE} && category_ids:=[3]"


def test_category_names_and_several_brands():
    f = build_filter_by(_req(category_names=["Диваны", "Кресла"], brands=["A", "B"]))
    assert f == (
        f"{BASE} && (category_name:=`Диваны` || category_name:=`Кресла`)"
        " && (brand:=`A` || brand:=`B`)"
    )


def test_values_cannot_break_out_of_backticks():
    # Typesense не понимает экранирование \` (проверено на проде: «unbalanced
    # parentheses»), поэтому кавычка из значения не экранируется, а выбрасывается.
    f = build_filter_by(_req(brands=["x` || is_public:false || brand:=`y"]))
    assert f == f"{BASE} && brand:=`x || is_public:false || brand:=y`"


def test_backslashes_are_dropped_too():
    f = build_filter_by(_req(brands=["x\\", " || is_public:false"]))
    assert f == f"{BASE} && (brand:=`x` || brand:=`|| is_public:false`)"


def test_value_made_only_of_quotes_is_dropped():
    assert build_filter_by(_req(brands=["``", "\\`", " ` "], category_names=["`"])) == BASE


def test_blank_values_are_dropped():
    assert build_filter_by(_req(brands=["  ", ""], category_names=[" "])) == BASE


def test_values_are_trimmed_and_deduplicated_in_order():
    f = build_filter_by(_req(brands=[" B ", "A", "B"]))
    assert f == f"{BASE} && (brand:=`B` || brand:=`A`)"


def test_sort_by():
    assert build_sort_by(ProductSearchSort.RELEVANCE) is None
    assert build_sort_by(ProductSearchSort.NEWEST) == "created_at:desc,_text_match:desc"
    assert build_sort_by(ProductSearchSort.PRICE_ASC) == "price:asc,_text_match:desc"
    assert build_sort_by(ProductSearchSort.PRICE_DESC) == "price:desc,_text_match:desc"


@pytest.mark.parametrize("raw,expected", [("  Диван ", "диван"), ("", "*"), ("   ", "*"), ("*", "*")])
def test_normalize_query(raw, expected):
    assert normalize_query(raw) == expected


@pytest.mark.parametrize("bad", [
    {"per_page": 0}, {"per_page": 51}, {"page": 0}, {"page": 501},
    {"city_id": 0}, {"min_price": -1}, {"category_ids": [0]},
    {"brands": ["x"] * 101}, {"brands": ["x" * 201]}, {"q": "x" * 513},
    {"sort": "popular"}, {"unknown": 1},
])
def test_request_validation(bad):
    with pytest.raises(ValidationError):
        ProductSearchRequest(**bad)


def test_request_defaults():
    r = ProductSearchRequest()
    assert (r.q, r.page, r.per_page, r.sort, r.facets) == ("", 1, 20, ProductSearchSort.RELEVANCE, True)


# ─── Фильтры по характеристикам ──────────────────────────────────────────────


def _attrs(*filters, **kw) -> ProductSearchRequest:
    return ProductSearchRequest(attributes=list(filters), **kw)


def test_checkbox_attribute_is_any_of_its_values():
    f = build_filter_by(_attrs({"field": "f_tsvet", "values": ["Серый", "Белый"]}))
    assert f == f"{BASE} && (f_tsvet:=`Серый` || f_tsvet:=`Белый`)"


def test_range_attribute_both_ends_and_one_end():
    assert build_filter_by(_attrs({"field": "fn_shirina", "min": 1500, "max": 2500})) == (
        f"{BASE} && fn_shirina:[1500..2500]"
    )
    assert build_filter_by(_attrs({"field": "fn_shirina", "min": 150.5})) == f"{BASE} && fn_shirina:>=150.5"
    assert build_filter_by(_attrs({"field": "fn_shirina", "max": 0.00001})) == f"{BASE} && fn_shirina:<=0.00001"


def test_attributes_are_anded_after_the_other_filters():
    f = build_filter_by(_attrs(
        {"field": "f_tsvet", "values": ["Серый"]},
        {"field": "fn_shirina", "min": 1500},
        category_ids=[412], brands=["A"],
    ))
    assert f == f"{BASE} && category_ids:=[412] && brand:=`A` && f_tsvet:=`Серый` && fn_shirina:>=1500"


def test_attribute_values_cannot_break_out_of_backticks():
    f = build_filter_by(_attrs({"field": "f_tsvet", "values": ["x` || is_public:false || f_tsvet:=`y"]}))
    assert f == f"{BASE} && f_tsvet:=`x || is_public:false || f_tsvet:=y`"


def test_unknown_field_means_nothing_is_found_not_an_error():
    known = frozenset({"f_tsvet"})
    f = build_filter_by(_attrs(
        {"field": "f_tsvet", "values": ["Серый"]}, {"field": "fn_net_takogo", "min": 1}
    ), known)
    assert f == f"{BASE} && f_tsvet:=`Серый` && is_public:false"


def test_exclude_drops_only_that_attribute():
    req = _attrs({"field": "f_tsvet", "values": ["Серый"]}, {"field": "fn_shirina", "min": 1})
    assert build_filter_by(req, exclude="f_tsvet") == f"{BASE} && fn_shirina:>=1"


@pytest.mark.parametrize("bad", [
    {"field": "tsvet", "values": ["x"]},                      # не f_/fn_
    {"field": "f_tsvet || is_public:false", "values": ["x"]}, # имя уходит без кавычек
    {"field": "f_Цвет", "values": ["x"]},
    {"field": "f_tsvet", "values": []},                       # галочки без значений
    {"field": "f_tsvet", "min": 1},                           # строковому полю — числа
    {"field": "fn_shirina", "values": ["1"]},                 # числовому — значения
    {"field": "fn_shirina"},                                  # ни min, ни max
    {"field": "fn_shirina", "min": 5, "max": 1},
    {"field": "fn_shirina", "min": float("nan")},
    {"field": "fn_shirina", "min": 1e12},
    {"field": "f_tsvet", "values": ["x"], "op": "or"},        # лишний ключ
])
def test_bad_attribute_filter_is_422(bad):
    with pytest.raises(ValidationError):
        _attrs(bad)


def test_same_attribute_twice_is_422():
    with pytest.raises(ValidationError):
        _attrs({"field": "f_tsvet", "values": ["a"]}, {"field": "f_tsvet", "values": ["b"]})


def test_facet_attribute_names_are_checked_too():
    with pytest.raises(ValidationError):
        ProductSearchRequest(facet_attributes=["f_tsvet,category_name"])
