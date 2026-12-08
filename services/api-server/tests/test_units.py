"""Единицы в именах характеристик поставщиков (NEC-590): подсказка для очереди имён."""

from decimal import Decimal

import pytest

from app.services.attribute_normalization import _suggest
from app.utils.units import split_unit, unit_factor


@pytest.mark.parametrize(
    "name, expected",
    [
        ("Ширина, мм", ("Ширина", "мм")),
        ("Ширина (см)", ("Ширина", "см")),
        ("Ширина,см", ("Ширина", "см")),
        ("Высота max(мм)", ("Высота max", "мм")),
        ("Мощность (w)", ("Мощность", "w")),
        ("Мощность, Вт", ("Мощность", "Вт")),
        ("Внешние габариты - глубина (мм)", ("Внешние габариты - глубина", "мм")),
        # Единицы нет или она незнакомая — подсказки не будет.
        ("Ширина", None),
        ("Цвет (основной)", None),
        ("Допустимая влажность, % RH", None),
        ("Тип, вид", None),
    ],
)
def test_split_unit(name, expected):
    assert split_unit(name) == expected


@pytest.mark.parametrize(
    "source, target, expected",
    [
        ("см", "мм", Decimal(10)),
        ("м", "мм", Decimal(1000)),
        ("мм", "мм", Decimal(1)),
        ("мм", "см", Decimal("0.1")),
        ("г", "кг", Decimal("0.001")),
        ("кВт", "Вт", Decimal(1000)),
        ("W", "Вт", Decimal(1)),
        # Разные величины и незнакомые единицы — множитель не выдумывается.
        ("кг", "мм", None),
        ("фунт", "кг", None),
        ("см", None, None),
        (None, "мм", None),
    ],
)
def test_unit_factor(source, target, expected):
    assert unit_factor(source, target) == expected


def test_suggestion_matches_base_name_to_our_attribute():
    canon = {
        "ширина": {"id": 959, "unit": "мм"},
        "объем": {"id": 1328, "unit": "л"},
        "цвет": {"id": 53, "unit": None},
    }
    assert _suggest("ШИРИНА  (см)", canon) == {
        "target_attribute_id": 959, "source_unit": "см", "factor": Decimal(10),
    }
    # ё/е и регистр подсказке не мешают.
    assert _suggest("Объём, мл", canon)["factor"] == Decimal("0.001")
    # Имя с уточнением — другое свойство: подсказки нет, решает человек.
    assert _suggest("Ширина упаковки (мм)", canon) is None
    assert _suggest("Цвет изделия", canon) is None
