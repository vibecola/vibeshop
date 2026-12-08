"""Разбор характеристик поставщика в значения фильтров (NEC-634).

Главное правило: единицу длины не угадываем. Число без единицы в значении,
имени, соответствии или ответе компании в фильтр длины не идёт — оно уходит в
очередь «единица непонятна».
"""
from decimal import Decimal as D

import pytest

from app.utils.filter_parse import (
    CompoundRule,
    Dictionaries,
    NameRule,
    Pair,
    Row,
    Target,
    Unparsed,
    key,
    parse_numbers,
    parse_product,
    unit_from_text,
)


@pytest.mark.parametrize(("raw", "want"), [
    ("66,5", [D("66.5")]),
    ("1 000", [D("1000")]),
    ("1\xa0000", [D("1000")]),
    ("11 900", [D("11900")]),
    ("400, 600, 800", [D(400), D(600), D(800)]),
    ("400 | 600", [D(400), D(600)]),
    ("400;600", [D(400), D(600)]),
    ("220-240", [D(220), D(240)]),
    ("От 400 мм до 1100 мм", [D(400), D(1100)]),
    (">90", [D(90)]),
    ("45 см", [D(45)]),
    # Единица в значении у прочих чисел — частые написания с прода.
    ("230 в", [D(230)]),
    ("10 вт/м", [D(10)]),
    ("9.6 вт/м", [D("9.6")]),
    ("50.00 кг", [D(50)]),
    ("2 ч", [D(2)]),
    ("120°", [D(120)]),
    ("600 -1500", [D(600), D(1500)]),
    # Раппорт обоев «64/32» — раппорт и смещение: число одно.
    ("64/32", [D(64)]),
    ("64/0", [D(64)]),
    # Буквы перед числом — код, а не число.
    ("Ip20", None),
    ("0", None),
    ("", None),
    ("Ac5", None),
    ("—", None),
])
def test_parse_numbers(raw, want):
    assert parse_numbers(raw) == want


@pytest.mark.parametrize(("text", "unit"), [
    ("Ширина, мм", "мм"),
    ("Ширина (см)", "см"),
    ("ТОЛЩИНА СТЕКЛА В ММ", "мм"),
    ("45 см", "см"),
    ("45см", "см"),
    ("Длина кабеля, м", "м"),
    ("Высота max(мм)", "мм"),
    ("Размер", None),
    ("Ширина", None),
    ("Мощность, Вт", None),
])
def test_unit_from_text(text, unit):
    assert unit_from_text(text) == unit


def test_key_matches_the_database():
    assert key("  Чёрный   Матовый ") == "черный матовый"


WIDTH, LENGTH, THICK, COLOR, POWER = 959, 981, 1001, 53, 5


def _dict(**over) -> Dictionaries:
    targets = {
        WIDTH: Target(WIDTH, "Ширина", "number", "мм", {}),
        LENGTH: Target(LENGTH, "Длина", "number", "мм", {}),
        THICK: Target(THICK, "Толщина", "number", "мм", {}),
        COLOR: Target(COLOR, "Цвет", "color", None, {"белый": "Белый", "хром": "Хром", "черный": "Черный",
                                                      "золотой": "Золотой"}),
        POWER: Target(POWER, "Мощность", "number", "Вт", {}),
    }
    base = dict(
        targets=targets,
        name_rules={},
        name_keep=frozenset(),
        value_rules={},
        company_units={},
        compound={},
        target_by_key={key(t.name): t.id for t in targets.values()},
    )
    base.update(over)
    return Dictionaries(**base)


SECTION = {WIDTH, LENGTH, THICK, COLOR, POWER}


def _parse(pairs, d=None, company=7, share=None):
    return parse_product(pairs, SECTION, company, share or {}, d or _dict())


def test_unit_from_the_name_mapping():
    d = _dict(name_rules={"ширина (см)": NameRule(WIDTH, D(10), "см")})
    rows, bad = _parse([Pair(1, "Ширина (см)", "45")], d)
    assert rows == [Row(WIDTH, "450", D(450), 1, "pair")] and bad == []


def test_number_without_unit_is_not_guessed():
    rows, bad = _parse([Pair(WIDTH, "Ширина", "450")])
    assert rows == [] and bad == [Unparsed(WIDTH, WIDTH, "450", "unit_unknown")]


def test_company_answer_gives_the_unit():
    rows, bad = _parse([Pair(WIDTH, "Ширина", "450")], _dict(company_units={(7, WIDTH): "см"}))
    assert rows == [Row(WIDTH, "4500", D(4500), WIDTH, "pair")] and bad == []


MM_NAMES = {"ширина, мм": NameRule(WIDTH, D(1), None), "ширина (мм)": NameRule(WIDTH, D(1), None)}


def test_unit_read_from_the_mapped_suppliers_name():
    # Как на проде: «Ширина, мм» → «Ширина», множитель 1, единица не записана —
    # она в самом имени.
    rows, bad = _parse([Pair(2, "Ширина, мм", "1200")], _dict(name_rules=MM_NAMES))
    assert rows == [Row(WIDTH, "1200", D(1200), 2, "pair")] and bad == []


def test_unit_in_the_value():
    rows, _ = _parse([Pair(WIDTH, "Ширина", "45 см")])
    assert rows == [Row(WIDTH, "450", D(450), WIDTH, "pair")]


def test_several_widths_are_several_rows():
    rows, _ = _parse([Pair(2, "Ширина, мм", "400, 600")], _dict(name_rules=MM_NAMES))
    assert [r.value_text for r in rows] == ["400", "600"]


def test_non_length_number_needs_no_unit():
    rows, bad = _parse([Pair(POWER, "Мощность", "40")])
    assert rows == [Row(POWER, "40", D(40), POWER, "pair")] and bad == []


def test_zero_is_not_a_number():
    rows, bad = _parse([Pair(WIDTH, "Ширина", "0")])
    assert rows == [] and bad == [Unparsed(WIDTH, WIDTH, "0", "not_number")]


def test_color_through_the_canon():
    rows, _ = _parse([Pair(COLOR, "Цвет", "белый")])
    assert rows == [Row(COLOR, "Белый", None, COLOR, "pair")]


def test_unknown_color_goes_to_the_queue():
    rows, bad = _parse([Pair(COLOR, "Цвет", "бирюзово-сиреневый")])
    assert rows == [] and bad == [Unparsed(COLOR, COLOR, "бирюзово-сиреневый", "value_unknown")]


def test_skipped_value_is_deferred():
    d = _dict(value_rules={(COLOR, "бирюзово-сиреневый"): ([], True)})
    _, bad = _parse([Pair(COLOR, "Цвет", "бирюзово-сиреневый")], d)
    assert bad == [Unparsed(COLOR, COLOR, "бирюзово-сиреневый", "value_unknown", deferred=True)]


def test_not_value_disappears():
    d = _dict(value_rules={(COLOR, "любой"): ([], False)})
    assert _parse([Pair(COLOR, "Цвет", "Любой")], d) == ([], [])


def test_value_mapping_may_point_to_another_characteristic():
    d = _dict(value_rules={(COLOR, "хром матовый"): ([(COLOR, "Хром")], False)})
    rows, _ = _parse([Pair(COLOR, "Цвет", "Хром матовый")], d)
    assert rows == [Row(COLOR, "Хром", None, COLOR, "pair")]


@pytest.mark.parametrize("raw", ["Хром;белый", "Черный/Золотой"])
def test_set_of_colors_is_split(raw):
    rows, bad = _parse([Pair(COLOR, "Цвет", raw)])
    assert len(rows) == 2 and bad == []


def test_set_with_an_unknown_part_waits_whole():
    rows, bad = _parse([Pair(COLOR, "Цвет", "Хром;Бирюза")])
    assert rows == [] and bad == [Unparsed(COLOR, COLOR, "Хром;Бирюза", "value_unknown")]


def test_popular_unknown_name_goes_to_the_queue():
    _, bad = _parse([Pair(9, "Страна изготовителя", "Китай")], share={"страна изготовителя": 1.0})
    assert bad == [Unparsed(9, None, "Китай", "name_unknown")]


def test_rare_unknown_name_is_ignored():
    assert _parse([Pair(9, "Страна изготовителя", "Китай")], share={"страна изготовителя": 0.1}) == ([], [])


def test_kept_name_is_ignored():
    d = _dict(name_keep=frozenset({"страна изготовителя"}))
    assert _parse([Pair(9, "Страна изготовителя", "Китай")], d, share={"страна изготовителя": 1.0}) == ([], [])


def test_name_that_differs_only_by_unit_from_ours_is_asked_about():
    # «Ширина (см)» без соответствия — подсказка, что это наша «Ширина».
    _, bad = _parse([Pair(1, "Ширина (см)", "45")])
    assert bad == [Unparsed(1, WIDTH, "45", "name_unknown")]


def test_compound_by_rule():
    d = _dict(compound={(10, None): CompoundRule([LENGTH, WIDTH, THICK], "мм")})
    rows, bad = _parse([Pair(10, "Размер, мм:", "1219x184х2,5")], d)
    assert [(r.attribute_id, r.value_text, r.rule) for r in rows] == [
        (LENGTH, "1219", "compound"), (WIDTH, "184", "compound"), (THICK, "2.5", "compound")]
    assert bad == []


def test_compound_requires_one_complete_size_when_configured():
    d = _dict(compound={(10, 7): CompoundRule([LENGTH, WIDTH], "мм", expected_parts=3)})
    rows, bad = _parse([Pair(10, "Размер, мм:", "1219x184х2,5")], d)
    assert [(r.attribute_id, r.value_text) for r in rows] == [(LENGTH, "1219"), (WIDTH, "184")]
    assert bad == []

    for raw in ("1220х183х4 / 1524х180х4", "1219x184", "1219x184x?", "1219/184/4"):
        rows, bad = _parse([Pair(10, "Размер, мм:", raw)], d)
        assert rows == []
        assert bad == [Unparsed(10, None, raw, "not_number")]


def test_compound_rule_for_one_company_wins():
    d = _dict(compound={(10, None): CompoundRule([LENGTH, WIDTH], "мм"), (10, 7): CompoundRule([WIDTH, LENGTH], "см")})
    rows, _ = _parse([Pair(10, "Размер", "60x120")], d)
    assert [(r.attribute_id, r.value_text) for r in rows] == [(WIDTH, "600"), (LENGTH, "1200")]


def test_compound_without_rule_is_queued():
    rows, bad = _parse([Pair(10, "Размер, мм:", "1219x184х2")], share={"размер, мм:": 1.0})
    assert rows == [] and bad == [Unparsed(10, None, "1219x184х2", "compound_no_rule")]


def test_same_value_twice_is_one_row():
    rows, _ = _parse([Pair(2, "Ширина, мм", "1200"), Pair(3, "Ширина (мм)", "1200")], _dict(name_rules=MM_NAMES))
    assert [r.value_text for r in rows] == ["1200"]


def test_compound_largest_first():
    d = _dict(compound={(10, None): CompoundRule([LENGTH, WIDTH, THICK], "мм", largest_first=True)})
    rows, _ = _parse([Pair(10, "Размер, мм:", "127х600х2,5")], d)
    assert [(r.attribute_id, r.value_text) for r in rows] == [(LENGTH, "600"), (WIDTH, "127"), (THICK, "2.5")]
