from decimal import Decimal
from pathlib import Path

import pytest

from catalog_importer.importers.registry import get_import_parser
from catalog_importer.importers.sonandsova.parser import (
    SONANDSOVA_SLUG,
    parse_sonandsova,
    price_from_descr,
)
from catalog_importer.importers.tilda.parser import parse_tilda
from catalog_importer.importers.xlsx.product_row import Characteristic

_FIXTURES = Path(__file__).parent / "fixtures"


def _rows():
    rows, errors = parse_sonandsova(_FIXTURES / "sample.json")
    return {row.sku: row for row in rows}, errors


# ─────────────────────────────────────────────────────────
# Извлечение цены из descr
# ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text,expected",
    [
        ("от 120.000 ₽", Decimal("120000")),  # точка как разделитель тысяч
        ("от 25 000 ₽", Decimal("25000")),  # пробел как разделитель тысяч
        ("от 95.000₽", Decimal("95000")),  # без пробела перед знаком
        ("от 25 000 ₽", Decimal("25000")),  # неразрывный пробел
        ("от 1.234.567 ₽", Decimal("1234567")),  # несколько групп
        ("от 4500 ₽", Decimal("4500")),  # без разделителя вовсе
        ("от 120,50 руб", Decimal("120.50")),  # 1–2 знака после запятой — это копейки
        ("от 120.50 ₽", Decimal("120.50")),  # ...и с точкой тоже
    ],
)
def test_price_from_descr_formats(text, expected):
    assert price_from_descr(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Срок изготовления: 14 рабочих дней",  # число без валюты — не цена
        "Хит продаж",
        "от 0 ₽",  # ноль ценой не считаем
        "от 12.34.56 ₽",  # не разбирается ни как тысячи, ни как дробь
    ],
)
def test_price_from_descr_refuses(text):
    assert price_from_descr(text) is None


# ─────────────────────────────────────────────────────────
# Парсер целиком
# ─────────────────────────────────────────────────────────


def test_real_price_wins_and_stays_exact():
    rows, _ = _rows()
    row = rows["EXT-111"]
    assert row.price == Decimal("4500")
    # цена своя, не «от» — товар обычный
    assert row.is_custom is False


def test_descr_price_becomes_custom_price():
    rows, _ = _rows()
    row = rows["EXT-222"]
    assert row.price == Decimal("120000")
    # клиенты рисуют «от» именно по этому флагу
    assert row.is_custom is True
    # descr целиком ушёл в цену — дублировать его в extra_info незачем
    assert row.extra_info is None


def test_descr_price_space_and_glued_currency():
    rows, _ = _rows()
    assert rows["EXT-333"].price == Decimal("25000")
    assert rows["EXT-444"].price == Decimal("95000")
    assert rows["EXT-333"].is_custom is True


def test_variants_inherit_the_from_price():
    rows, _ = _rows()
    variants = [r for sku, r in rows.items() if sku.startswith("EXT-555")]
    assert len(variants) == 2
    for row in variants:
        assert row.price == Decimal("145000")
        assert row.is_custom is True
        assert row.group_key == "555"


def test_no_price_anywhere_is_still_an_error():
    rows, errors = _rows()
    # пустой descr и descr без валюты — цену взять неоткуда
    assert "EXT-666" not in rows
    assert "EXT-777" not in rows
    # Именно этот код открывает компании выход «покажите, где у вас цена»:
    # правило форка уже отработало и в descr цены тоже не нашло.
    assert sum(1 for e in errors if e.code == "price_missing") == 2


def test_registered_in_registry():
    parser = get_import_parser(SONANDSOVA_SLUG)
    assert parser.accepted_extensions == (".json",)
    rows, _ = parser.parse_file(_FIXTURES / "sample.json")
    assert any(r.is_custom for r in rows)


# ─────────────────────────────────────────────────────────
# Базовый парсер Tilda не должен измениться
# ─────────────────────────────────────────────────────────


def test_plain_tilda_still_drops_priceless_products():
    """Шов в parse_tilda не меняет поведение общего парсера по умолчанию."""
    rows, errors = parse_tilda(_FIXTURES / "sample.json")
    skus = {row.sku for row in rows}
    # у Tilda без правила цена берётся только из price — остальные отваливаются
    assert skus == {"EXT-111"}
    assert all(not row.is_custom for row in rows)
    assert len(errors) == 6


# ─────────────────────────────────────────────────────────
# Оси вариантов из json_options
# ─────────────────────────────────────────────────────────


def test_variant_axes_come_from_json_options():
    """Без этого группа из 5 цветов приезжает пятью неразличимыми карточками."""
    rows, _ = _rows()
    variants = sorted(
        (r for sku, r in rows.items() if sku.startswith("EXT-555")),
        key=lambda r: r.sku,
    )
    axes = [
        [(c.name, c.value) for c in r.characteristics if c.is_axis] for r in variants
    ]
    assert sorted(a[0][1] for a in axes) == ["Белый", "Серый"]
    assert all(a[0][0] == "Цвета" for a in axes)


def test_axes_rule_ignores_unknown_edition_keys():
    """Заголовки берём только из json_options: служебный ключ варианта не
    должен уехать в каталог характеристикой."""
    from catalog_importer.importers.sonandsova.parser import axes_from_json_options

    product = {"json_options": '[{"title": "Цвета", "values": ["Белый"]}]'}
    edition = {"Цвета": "Белый", "Материал": "велюр", "img": "x.png", "uid": 1}
    assert axes_from_json_options(product, edition) == (
        Characteristic(name="Цвета", value="Белый", is_axis=True),
    )


def test_axes_rule_survives_broken_json_options():
    from catalog_importer.importers.sonandsova.parser import axes_from_json_options

    assert axes_from_json_options({"json_options": "{не json"}, {"Цвета": "Белый"}) == ()
    assert axes_from_json_options({}, {"Цвета": "Белый"}) == ()


def test_plain_tilda_options_array_still_wins():
    """Штатный edition.options правило форка не перебивает."""
    rows, _ = parse_sonandsova(
        Path(__file__).parents[2] / "tilda" / "tests" / "fixtures" / "sample.json"
    )
    axes = [c for r in rows for c in r.characteristics if c.is_axis]
    assert ("Цвет", "Белый") in [(c.name, c.value) for c in axes]


# ─────────────────────────────────────────────────────────
# Цену берём только по якорю «от» — она же попадёт в каталог
# ─────────────────────────────────────────────────────────


def test_price_ignores_other_amounts_in_the_text():
    """Без якоря побеждало первое число с валютой — товар за 120к уезжал за 500 ₽."""
    assert price_from_descr("Доставка 500 руб. Цена от 120.000 ₽") == Decimal("120000")
    assert price_from_descr("Срок 14 р.д.  Цена от 90.000 ₽") == Decimal("90000")


def test_price_refuses_ranges_and_bare_numbers():
    # «от 120 000 до 150 000» — диапазон, брать верхнюю границу нельзя, а нижняя
    # неотличима от опечатки; отбрасываем целиком.
    assert price_from_descr("от 120 000 до 150 000 руб.") is None
    assert price_from_descr("Размер 120 200 300 руб.") is None
    # «от» внутри слова якорем не считается
    assert price_from_descr("поворот 500 руб") is None


def test_price_handles_typographic_spaces():
    """Разделитель тысяч у типографских CMS — не обязательно обычный пробел.

    Регулярка их ловит классом пробелов, а вот вычищать перед разбором числа
    надо явным списком: str.replace про Unicode-пробелы ничего не знает.
    """
    for code in (0x20, 0xA0, 0x202F, 0x2009):
        text = "от 120" + chr(code) + "000 ₽"
        assert price_from_descr(text) == Decimal("120000"), hex(code)
