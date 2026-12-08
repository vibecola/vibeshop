"""Индекс: поля фильтров из слоя, когда включён переключатель (NEC-634).

Карточка выпущенных сборок (attr_*) всегда из характеристик поставщика.
"""
from app.typesense import reindex, sync
from app.typesense.indexer import product_to_doc


def _row(**kw) -> dict:
    return {"id": 1, "name": "Диван", "price": 100, "is_published": True, "category_id": 5,
            "category_name": "Диваны", "company_id": 7,
            "search_attributes": {"Ширина": {"v": ["450"], "n": [450]}, "Цвет": {"v": ["Белый"], "n": []}},
            "search_hints": {"Высота": {"v": ["70"], "n": [70]}},
            "filter_values": {"Ширина": {"v": ["4500"], "n": [4500]}}, **kw}


def test_switched_off_document_is_as_before():
    before = product_to_doc({k: v for k, v in _row().items() if k != "filter_values"})
    assert product_to_doc(_row(filter_layer_on=False)) == before
    assert product_to_doc(_row()) == before


def test_switched_on_filters_come_only_from_the_layer():
    doc = product_to_doc(_row(filter_layer_on=True))
    assert doc["f_shirina"] == ["4500"] and doc["fn_shirina"] == [4500.0]
    # Ни сырые характеристики, ни прежние подсказки в фильтры не идут.
    assert "f_tsvet" not in doc and "fn_vysota" not in doc
    # Карточка старых сборок — как прислал поставщик.
    assert doc["attr_shirina"] == "450" and doc["attr_tsvet"] == "Белый"


def test_every_product_index_query_carries_the_layer():
    queries = [v for k, v in vars(sync).items() if k.endswith("_QUERY") and isinstance(v, str)]
    queries += [v for k, v in vars(reindex).items() if k.endswith("_QUERY") and isinstance(v, str)]
    with_attrs = [q for q in queries if "AS search_attributes" in q]
    assert len(with_attrs) >= 5
    assert all(
        "AS filter_values" in q and "AS filter_layer_on" in q and "AS filter_layer_overrides" in q
        for q in with_attrs
    )


def test_category_override_replaces_only_the_configured_attribute():
    doc = product_to_doc(_row(filter_layer_overrides=["Ширина"]))
    assert doc["fn_shirina"] == [4500.0] and doc["f_shirina"] == ["4500"]
    assert doc["f_tsvet"] == ["Белый"] and doc["fn_vysota"] == [70.0]
    assert doc["attr_shirina"] == "450"


def test_category_override_drops_unconfirmed_width():
    row = _row(filter_layer_overrides=["Ширина"])
    row["filter_values"] = None
    doc = product_to_doc(row)
    assert "fn_shirina" not in doc and "f_shirina" not in doc
    assert doc["attr_shirina"] == "450"
