from decimal import Decimal

from catalog_importer.importers.xlsx import Characteristic, ProductRow
from catalog_importer.workers.pipeline.categories import row_category_norm
from catalog_importer.workers.pipeline.mapping import map_row_to_payload


def _row(**overrides) -> ProductRow:
    base = dict(
        row_number=2,
        sku="A-1",
        name="Стул",
        price=Decimal("100"),
        old_price=None,
        quantity=Decimal("5"),
        unit="шт",
        group_key="single",
        category_source="Стулья",
        brand="Acme",
        image_urls=("https://x/1.jpg", "https://x/2.jpg"),
        about_product=None,
        equipment=None,
        warranty=None,
        extra_info=None,
        description=None,
        is_custom=False,
        is_published=False,
        characteristics=(
            Characteristic("Цвет", "Красный", is_axis=True),
            Characteristic("Материал", "Дерево", is_axis=False),
        ),
    )
    base.update(overrides)
    return ProductRow(**base)


def test_maps_basic_fields() -> None:
    row = _row()
    payload = map_row_to_payload(row, 7)

    assert payload["sku"] == "A-1"
    assert payload["name"] == "Стул"
    assert payload["price"] == "100"
    assert payload["category_id"] == 7
    assert payload["group_key"] == "single"
    assert payload["unit"] == "шт"
    assert payload["brand"] == "Acme"
    assert payload["is_custom"] is False
    assert payload["is_published"] is False


def test_category_and_folder_are_passed_through() -> None:
    row = _row()
    payload = map_row_to_payload(row, 42, "мебель > стулья")
    assert payload["category_id"] == 42
    assert payload["source_category_norm"] == "мебель > стулья"


def test_unmapped_folder_sends_null_category() -> None:
    payload = map_row_to_payload(_row(), None, "паркет")
    assert payload["category_id"] is None
    assert payload["source_category_norm"] == "паркет"


def test_axis_attribute_value_kept_in_attributes() -> None:
    row = _row()
    payload = map_row_to_payload(row, 1)

    # Значение осевой характеристики ("Цвет": "Красный") должно сохраняться
    # в attributes — оно пишется в product_attributes. Имя оси дополнительно
    # уходит в variation_axis_attributes. Поля дополняют друг друга, как в
    # обычном создании товара (api-server services/products.py).
    assert payload["attributes"] == {"Цвет": "Красный", "Материал": "Дерево"}
    assert payload["variation_axis_attributes"] == ["Цвет"]


def test_image_urls_ride_only_for_comparison() -> None:
    """Фото пишет шаг фото; ссылки едут, чтобы api-server сказал, те же ли они."""
    row = _row()
    payload = map_row_to_payload(row, 1)

    assert payload["image_urls"] == ["https://x/1.jpg", "https://x/2.jpg"]
    assert "image_urls" not in map_row_to_payload(_row(image_urls=()), 1)


def test_quantity_passthrough() -> None:
    row_zero = _row(quantity=Decimal("0"))
    payload_zero = map_row_to_payload(row_zero, 1)
    assert payload_zero["quantity"] == "0"

    row_none = _row(quantity=None)
    payload_none = map_row_to_payload(row_none, 1)
    assert payload_none["quantity"] is None


def test_row_category_norm_none_when_empty_or_blank() -> None:
    # Пустой/пробельный/из одних разделителей путь → None (no_category),
    # а не пустой norm, который просочился бы в pending мусором.
    assert row_category_norm(_row(category_source=None)) is None
    assert row_category_norm(_row(category_source="   ")) is None
    assert row_category_norm(_row(category_source=" > ")) is None
    # Нормальный путь нормализуется.
    assert row_category_norm(_row(category_source="Мебель > Стулья")) == "мебель > стулья"


def test_optional_fields_dropped_when_none() -> None:
    row = _row(
        old_price=None,
        about_product=None,
        equipment=None,
        warranty=None,
        extra_info=None,
        description=None,
    )
    payload = map_row_to_payload(row, 1)

    assert "old_price" not in payload
    assert "about_product" not in payload
    assert "equipment" not in payload
    assert "warranty" not in payload
    assert "extra_info" not in payload
    assert "description" not in payload
