"""Тесты валидации моделей пресетов поиска (app/models/search_presets.py)."""
import pytest
from pydantic import ValidationError

from app.models.search_presets import SearchPresetUpsert, SearchPresetValue


def _valid_value() -> dict:
    return {
        "collection": "products",
        "query_by": "name,category_name,search_text",
        "query_by_weights": "8,5,3",
        "sort_by": "_text_match:desc",
        "filter_by": "is_public:true",
        "per_page": 20,
    }


def test_valid_value_passes():
    v = SearchPresetValue.model_validate(_valid_value())
    assert v.collection == "products"


def test_query_by_weights_optional():
    value = {k: v for k, v in _valid_value().items() if k != "query_by_weights"}

    preset = SearchPresetValue.model_validate(value)

    assert preset.query_by_weights is None


def test_arity_mismatch_rejected():
    """Рассинхрон query_by и query_by_weights Typesense примет молча, а веса поедут."""
    bad = _valid_value() | {"query_by_weights": "8,5"}
    with pytest.raises(ValidationError):
        SearchPresetValue.model_validate(bad)


def test_unknown_collection_rejected():
    bad = _valid_value() | {"collection": "widgets"}
    with pytest.raises(ValidationError):
        SearchPresetValue.model_validate(bad)


def test_query_by_field_absent_from_schema_rejected():
    """Поле, которого нет в схеме коллекции, → Typesense вернёт 404 на каждый поиск."""
    bad = _valid_value() | {
        "query_by": "name,nonexistent_field",
        "query_by_weights": "8,5",
    }
    with pytest.raises(ValidationError):
        SearchPresetValue.model_validate(bad)


def test_attr_field_allowed_when_schema_has_dynamic_attr():
    """attr_* материализуются из динамического attr_.* — валидны, если attr_.* есть в схеме."""
    v = _valid_value() | {
        "collection": "projects",
        "query_by": "name,attr_stil",
        "query_by_weights": "7,3",
        "filter_by": "is_public:true && is_published:true",
    }
    SearchPresetValue.model_validate(v)  # projects имеет attr_.* — не должно упасть


def test_facet_by_non_facet_field_rejected():
    bad = _valid_value() | {"facet_by": "name"}  # name не facet в схеме products
    with pytest.raises(ValidationError):
        SearchPresetValue.model_validate(bad)


def test_query_by_required():
    bad = {k: v for k, v in _valid_value().items() if k != "query_by"}
    with pytest.raises(ValidationError):
        SearchPresetValue.model_validate(bad)


def test_upsert_wraps_value():
    body = SearchPresetUpsert.model_validate({"value": _valid_value()})
    assert body.value.collection == "products"
