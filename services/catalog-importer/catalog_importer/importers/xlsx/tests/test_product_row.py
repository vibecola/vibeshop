from decimal import Decimal

import pytest

from catalog_importer.importers.xlsx.product_row import (
    Characteristic,
    ImportValidationError,
    ProductRow,
)


def _row(**overrides):
    base = dict(
        row_number=2,
        sku="ABC-1",
        name="Стул",
        price=Decimal("100"),
        old_price=None,
        quantity=None,
        unit=None,
        group_key=None,
        category_source=None,
        brand=None,
        image_urls=(),
        about_product=None,
        equipment=None,
        warranty=None,
        extra_info=None,
        description=None,
        is_custom=False,
        is_published=True,
        characteristics=(),
    )
    base.update(overrides)
    return ProductRow(**base)


def test_product_row_is_frozen():
    row = _row()
    with pytest.raises(Exception):
        row.name = "mutated"


def test_characteristic_is_frozen():
    c = Characteristic(name="Цвет", value="Красный")
    with pytest.raises(Exception):
        c.value = "Синий"


def test_characteristic_axis_default_is_false():
    c = Characteristic(name="Цвет", value="Красный")
    assert c.is_axis is False


def test_characteristics_default_is_tuple():
    row = _row()
    assert row.characteristics == ()


def test_import_validation_error_is_exception():
    err = ImportValidationError("test")
    assert isinstance(err, Exception)
    assert str(err) == "test"
