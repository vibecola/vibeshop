"""Разбор проходов «только для поиска» (scripts/search_hints_pass.py).

Граница одна: берётся только то, что написано явно. Число без единицы, код,
который можно прочитать двояко, и компания, по которой ждём фид, — пропуск.
"""
import pytest

from scripts.search_hints_pass import (
    COLOR,
    LENGTH,
    PASSES,
    SLEEP_LENGTH,
    SLEEP_WIDTH,
    WIDTH,
    Hint,
    arlight_colors,
    compound_length_width,
    run_pass,
    sleeping_sizes,
    tape_width_mm,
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


@pytest.mark.parametrize(("value", "want"), [
    ("600×127×2,5", ("600", "127")),
    ("1220x183x6", ("1220", "183")),
    ("127х600х2,5", ("600", "127")),
    ("610*305", ("610", "305")),
    ("605,5×150", ("605.5", "150")),
    ("около 600", None),
    ("600", None),
    ("0×10×2", None),
])
def test_compound(value, want):
    assert compound_length_width(value) == want


def _pass(key):
    return next(p for p in PASSES if p.key == key)


def test_waiting_company_and_other_companies_are_skipped():
    docs = [
        {"id": "1", "name": "x (WH, 1)", "company_id": 78, "category_id": 260},
        {"id": "3", "name": "x (WH, 1)", "company_id": 62, "category_id": 260},
        {"id": "4", "name": "x (WH, 1)", "company_id": 5, "category_id": 260},
    ]
    candidates, hints = run_pass(_pass("arlight-color"), docs)
    assert candidates == [1] and hints == [Hint(1, COLOR, "Белый")]


def test_a_filter_field_in_the_index_does_not_drop_the_product():
    # f_tsvet в индексе мог прийти из нашей же подсказки прошлого запуска: по
    # индексу его не отличить от значения производителя. Если товар выпадет из
    # кандидатов, его подсказка уже никогда не обновится. Приоритет производителя
    # держит индексатор.
    docs = [{"id": "2", "name": "x (BK, 1)", "company_id": 78, "category_id": 260, "f_tsvet": ["Белый"]}]
    candidates, hints = run_pass(_pass("arlight-color"), docs)
    assert candidates == [2] and hints == [Hint(2, COLOR, "Черный")]


def test_compound_gives_both_axes():
    docs = [{"id": "1", "name": "SPC", "company_id": 50, "f_razmer_mm": ["1220×183×6"], "fn_shirina": [183.0]}]
    candidates, hints = run_pass(_pass("compound-size"), docs)
    assert candidates == [1] and hints == [Hint(1, LENGTH, "1220"), Hint(1, WIDTH, "183")]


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


def test_sleeping_pass_reads_description_and_the_suppliers_field():
    docs = [
        {"id": "1", "name": "Кровать", "company_id": 41, "category_id": 397,
         "description": "Доступные размеры: 140 × 200 см 160 × 200 см"},
        {"id": "2", "name": "Кровать", "company_id": 27, "category_id": 397,
         "f_razmer_spalnogo_mesta": ["160 х 200 см"]},
        {"id": "3", "name": "Стул", "company_id": 41, "category_id": 999,
         "description": "Доступные размеры: 140 × 200 см"},
    ]
    candidates, hints = run_pass(_pass("sleeping-size"), docs)
    assert candidates == [1, 2]
    assert hints == [
        Hint(1, SLEEP_WIDTH, "1400"), Hint(1, SLEEP_WIDTH, "1600"), Hint(1, SLEEP_LENGTH, "2000"),
        Hint(2, SLEEP_WIDTH, "1600"), Hint(2, SLEEP_LENGTH, "2000"),
    ]


def test_tape_pass_is_arlight_tapes_only():
    docs = [
        {"id": "1", "name": "Лента RT-15mm", "company_id": 78, "category_id": 265},
        {"id": "2", "name": "Лента RT-15mm", "company_id": 78, "category_id": 260},
        {"id": "3", "name": "Лента RT-15mm", "company_id": 9, "category_id": 265},
    ]
    candidates, hints = run_pass(_pass("tape-width"), docs)
    assert candidates == [1] and hints == [Hint(1, WIDTH, "15")]


def test_short_install_path_does_not_crash(monkeypatch):
    # В образе скрипт лежит в /app/scripts: у пути нет четвёртого уровня вверх,
    # а по умолчанию путь к токену вычислялся сразу — IndexError до разбора аргументов.
    import scripts.search_hints_pass as mod

    monkeypatch.setattr(mod, "__file__", "/app/scripts/search_hints_pass.py")
    monkeypatch.setattr(mod, "fetch_public_products", lambda api: [])
    mod.main(["--api", "http://x"])  # без --apply токен не нужен и не ищется
    assert mod.default_token_file().name in {"admin_token", "admin_token.txt"}
