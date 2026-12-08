"""Подпись характеристики на карточке (display_name) — имя, как прислал поставщик.

Единица нашей характеристики в подпись не идёт: «Длина» поставщика без единицы
лежит в нашей «Длине» (unit мм), и «Длина, мм: 10» у обоев с рулоном 10 м была
бы нашей выдумкой. Карточка показывает то, что указал производитель (NEC-632).
"""
from app.models.products import ProductAttributeOut


def test_label_is_the_name_without_our_unit():
    a = ProductAttributeOut(id=1, attribute_id=981, attribute_name="Длина", attribute_unit="мм", display_value="10")
    assert a.display_name == "Длина" and a.attribute_name == "Длина" and a.display_value == "10"


def test_unit_written_by_the_supplier_stays_in_the_name():
    a = ProductAttributeOut(id=1, attribute_id=7, attribute_name="Ширина (см)", attribute_unit=None,
                            display_value="0,53")
    assert a.display_name == "Ширина (см)"


def test_explicit_display_name_is_kept():
    a = ProductAttributeOut(id=1, attribute_id=1, attribute_name="Высота", attribute_unit="мм",
                            display_name="Своя подпись", display_value="1")
    assert a.display_name == "Своя подпись"
