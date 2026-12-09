"""Соглашение магазина как данные, а не форк парсера (NEC-547).

Форк `sonandsova` — это 146 строк, из которых собственно форк два значения:
откуда брать цену и откуда брать оси варианта. `tilda/parser.py` уже принимает
оба параметрами. Здесь проверяется, что те же два значения можно записать в
`feed_sources.rules` и получить ровно тот же разбор — без слага в реестре и без
выкладки.
"""

from decimal import Decimal
from pathlib import Path

import pytest

from catalog_importer.importers.registry import get_import_parser
from catalog_importer.importers.source_rules import (
    SourceRuleError,
    tilda_rule_kwargs,
)

_SONANDSOVA_FIXTURES = (
    Path(__file__).resolve().parents[1]
    / "catalog_importer"
    / "importers"
    / "sonandsova"
    / "tests"
    / "fixtures"
)

# Тот самый форк, записанный правилами.
_SONANDSOVA_RULES = {
    "price_from_descr": {"pattern": "from_amount"},
    "edition_axes": {"source": "json_options"},
}


def test_no_rules_means_no_hooks():
    """Пустые правила ничего не меняют: обычный магазин на Tilda разбирается
    ровно как раньше, и включение колонки не должно этого касаться."""
    assert tilda_rule_kwargs({}) == {}


def test_price_rule_pulls_the_amount_out_of_the_text():
    [(_, rule)] = tilda_rule_kwargs({"price_from_descr": {"pattern": "from_amount"}}).items()
    assert rule("Кровать Дуб. от 120.000 ₽") == Decimal("120000")


def test_price_rule_keeps_the_anchor_that_makes_it_safe():
    """«от» — семантика, а не эвристика: по ней товар помечается «под заказ».

    Без якоря побеждало первое число с валютой во всём тексте, и «Доставка 500
    руб. Цена от 120.000 ₽» уезжало в каталог ценой 500 ₽.
    """
    [(_, rule)] = tilda_rule_kwargs({"price_from_descr": {"pattern": "from_amount"}}).items()
    assert rule("Доставка 500 руб. Цена от 120.000 ₽") == Decimal("120000")


def test_only_named_patterns_are_accepted():
    """Сырое регулярное выражение из БД в парсер не попадает.

    Оно не читается тем, кто настраивает правило, не проверяется на ревью и
    даёт способ повесить воркер одной строкой в базе. Список имён — короткий,
    и растёт он вместе с кодом, который умеет их применять.
    """
    with pytest.raises(SourceRuleError):
        tilda_rule_kwargs({"price_from_descr": {"pattern": r"(\d+)\s*руб"}})


def test_unknown_rule_is_loud_not_ignored():
    """Молча выброшенное правило означает каталог без 123 цен и никакого следа.

    Ошибка настройки — наша, и она должна быть видна нам, а не выглядеть как
    беда компании.
    """
    with pytest.raises(SourceRuleError):
        tilda_rule_kwargs({"price_from_the_stars": {"pattern": "from_amount"}})


def test_unknown_axes_source_is_loud_too():
    with pytest.raises(SourceRuleError):
        tilda_rule_kwargs({"edition_axes": {"source": "whatever"}})


def test_rule_error_carries_a_code_for_the_screen():
    """Тот же приём, что у NEC-548: экран строит выход по коду, не по тексту."""
    with pytest.raises(SourceRuleError) as exc_info:
        tilda_rule_kwargs({"edition_axes": {"source": "whatever"}})
    assert exc_info.value.code == "rule_invalid"


@pytest.mark.skipif(
    not (_SONANDSOVA_FIXTURES / "sample.json").exists(),
    reason="нет фикстуры каталога Son and Sova",
)
def test_rules_reproduce_the_fork_exactly():
    """Главное утверждение задачи: форк выражается правилами без потерь.

    Сравниваем не «похоже», а построчно: цена, флаг «под заказ» и оси варианта —
    ровно то, ради чего форк и написан.
    """
    from catalog_importer.importers.sonandsova.parser import parse_sonandsova
    from catalog_importer.importers.tilda.parser import parse_tilda

    sample = _SONANDSOVA_FIXTURES / "sample.json"
    fork_rows, fork_errors = parse_sonandsova(sample)
    ruled_rows, ruled_errors = parse_tilda(sample, **tilda_rule_kwargs(_SONANDSOVA_RULES))

    assert [r.sku for r in ruled_rows] == [r.sku for r in fork_rows]
    assert [r.price for r in ruled_rows] == [r.price for r in fork_rows]
    assert [r.is_custom for r in ruled_rows] == [r.is_custom for r in fork_rows]
    assert [r.characteristics for r in ruled_rows] == [
        r.characteristics for r in fork_rows
    ]
    assert [str(e) for e in ruled_errors] == [str(e) for e in fork_errors]


def test_parser_turns_rules_into_parse_arguments():
    parser = get_import_parser("tilda")
    # Без правил — прежнее поведение, набор аргументов пуст.
    assert parser.rule_kwargs(None) == {}
    assert set(parser.rule_kwargs(_SONANDSOVA_RULES)) == {"descr_price", "edition_axes"}


def test_rules_for_a_parser_that_does_not_take_them_are_loud():
    """Правило, положенное не тому источнику, — наша ошибка настройки.

    Молча проигнорировать его значит показать компании «нет цены» там, где
    правило было написано именно ради цены.
    """
    with pytest.raises(SourceRuleError):
        get_import_parser("yml").rule_kwargs(_SONANDSOVA_RULES)


def test_empty_rules_are_fine_for_every_parser():
    for slug in ("yml", "xlsx", "tilda", "mtmltd"):
        assert get_import_parser(slug).rule_kwargs({}) == {}
