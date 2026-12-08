"""Значения фильтров из названия и описания товара (NEC-634).

Перенос прежних проходов «только для поиска»: берётся только то, что написано
явно. Значение производителя той же характеристики всегда главнее.
"""
import pytest

from app.utils.filter_parse import Pair
from app.utils.filter_title_rules import (
    ARLIGHT,
    COLOR,
    SLEEP_LENGTH,
    SLEEP_WIDTH,
    WIDTH,
    TitleInput,
    arlight_colors,
    sleeping_sizes,
    tape_width_mm,
    title_rows,
)


@pytest.mark.parametrize(("name", "want"), [
    ("Светильник SP-MAKOTO-R180-10W Warm3000 (WH, 36 deg, 230V, TRIAC) (Arlight, IP20 Металл, 3 года)", ["Белый"]),
    ("Светильник SP-SALT-R95-20W Warm3000 (BK, 40 deg, 230V) (Arlight, IP54 Металл, 5 лет)", ["Черный"]),
    ("Светильник MS-INVISIO-TRIMLESS-R45-10W Warm3000 (WH-WH, 36 deg, 230V)", ["Белый"]),
    ("Светильник SP-BISCOTTO-R140-15W Warm3300-MIX (BK-GD, 80 deg, 230V)", ["Черный", "Золотой"]),
    ("Светильник DL-TITAN-S600x600-40W White6000 (Белый, 120 deg, CRI90, 230V)", ["Белый"]),
    ("Светильник … (Черный RAL9005, 120 deg)", ["Черный"]),
    ("Светильник … (Графит, 30 deg)", ["Графитовый"]),
    ("Светильник … (Золото, 360 deg, 48V)", ["Золотой"]),
    # Сомнительные коды и не цвет — ничего.
    ("Светильник LGD-TENT-BOLL-H500-9W Warm3000 (GR, 110 deg, 230V)", []),
    ("Светильник … (BK-TN, 30 deg)", []),
    ("Светильник … (RAL7024, 30 deg)", []),
    ("Лента COB-X400-3mm 24V Warm3000 (4.8 W/m, IP20, CSP, 5m)", []),
    ("Коннектор MAG-CON (C) (Arlight)", []),
    ("Светильник без скобок", []),
])
def test_arlight_colors(name, want):
    assert arlight_colors(name) == want


@pytest.mark.parametrize(("name", "want"), [
    ("Лента RT-B120-15mm 24V Day4000 CRI98 (28.8 W/m, IP20, 5060, 5m)", "15"),
    ("Лента COB-X400-3mm 24V Warm3000 (4.8 W/m, IP20, CSP, 5m)", "3"),
    ("Лента герметичная RTW-PS-A80-10mm 24V Warm3500", "10"),
    ("Лента RT-A60-2.5mm 24V", "2.5"),
    # Профиль из двух величин — не ширина ленты.
    ("Лента герметичная VELA-M240-2.5x6mm 24V Warm2400", None),
    ("Грейзер DMX THOR-3D-F24-25x27mm 24V", None),
    # Длина рулона «5m» и без мм — нет.
    ("Лента что-то 24V (5m)", None),
])
def test_tape_width(name, want):
    assert tape_width_mm(name) == want


@pytest.mark.parametrize(("text", "want"), [
    ("Доступные размеры: 140 × 200 см 160 × 200 см 180 × 200 см 200 × 200 см Материал обивки: букле",
     [("1400", "2000"), ("1600", "2000"), ("1800", "2000"), ("2000", "2000")]),
    ("Спальное место 1600х2000 мм.", [("1600", "2000")]),
    ("размер спального места: 200x90 см", [("900", "2000")]),
    # Габариты кровати — не спальное место.
    ("Габариты кровати 170 × 220 см", []),
    # Без единицы — пропуск.
    ("Спальное место 180*200", []),
    ("Доступные размеры: 40 × 40 см", []),  # подушка, не спальное место
])
def test_sleeping_sizes(text, want):
    assert sleeping_sizes(text) == want


def _rows(**kw):
    base = dict(name="x", description=None, company_id=ARLIGHT, category_id=260, pairs=[])
    base.update(kw)
    return [(r.attribute_id, r.value_text, r.rule) for r in title_rows(TitleInput(**base), set())]


def test_arlight_color_rows():
    assert _rows(name="Светильник (WH, 36 deg)") == [(COLOR, "Белый", "title:arlight-color")]


def test_arlight_rules_are_arlight_only():
    assert _rows(name="Светильник (WH, 36 deg)", company_id=5) == []


def test_tape_width_only_in_tapes():
    assert _rows(name="Лента RT-15mm", category_id=265) == [(WIDTH, "15", "title:tape-width")]
    assert _rows(name="Лента RT-15mm", category_id=260) == []


def test_sleeping_from_description_and_suppliers_field():
    got = _rows(company_id=41, category_id=397, description="Доступные размеры: 140 × 200 см",
                pairs=[Pair(975, "Размер спального места", "160 х 200 см")])
    rule = "title:sleeping-size"
    want = [(SLEEP_WIDTH, "1600", rule), (SLEEP_WIDTH, "1400", rule), (SLEEP_LENGTH, "2000", rule)]
    assert sorted(got) == sorted(want)


def test_manufacturer_value_wins():
    rows = title_rows(TitleInput(name="Светильник (WH, 36 deg)", description=None, company_id=ARLIGHT,
                                 category_id=260, pairs=[]), {COLOR})
    assert rows == []
