"""Правило показывается числом до того, как оно что-то изменит (NEC-547).

Система не догадывается, где у магазина лежит цена. Она смотрит в уже скачанный
фид, примеряет известные шаблоны и говорит, сколько товаров каждый из них
добавит. Решает человек — но решает по числу, а не наугад.

Ничего не записывается: предпросмотр обязан быть безопасным, иначе его не будут
нажимать.
"""

from pathlib import Path

import pytest

from catalog_importer.services.rule_preview import preview_rules, suggest_price_rules

_SAMPLE = (
    Path(__file__).resolve().parents[1]
    / "catalog_importer"
    / "importers"
    / "sonandsova"
    / "tests"
    / "fixtures"
    / "sample.json"
)

_PRICE_RULE = {"price_from_descr": {"pattern": "from_amount"}}

pytestmark = pytest.mark.skipif(
    not _SAMPLE.exists(), reason="нет фикстуры каталога с ценой в описании"
)


def test_preview_counts_both_sides_of_the_decision():
    """«Сейчас цена у N, с правилом будет у M» — ровно это и есть предпросмотр."""
    result = preview_rules(_SAMPLE, "tilda", current=None, candidate=_PRICE_RULE)

    assert result["with_price_now"] < result["with_price_after"]
    assert result["adds"] == result["with_price_after"] - result["with_price_now"]


def test_preview_shows_what_it_found_not_just_how_much():
    """Число убеждает, а примеры проверяются: человек сверит их с витриной."""
    result = preview_rules(_SAMPLE, "tilda", current=None, candidate=_PRICE_RULE)

    assert result["samples"], "правило что-то нашло, но показать нечего"
    for sample in result["samples"]:
        assert sample["name"]
        assert sample["price"]


def test_preview_also_counts_what_stays_broken():
    """Не «правило всё чинит», а «после него останется столько-то».

    Обещать полное решение там, где 21 товар всё равно без цены, значит
    отправить компанию искать несуществующую ошибку у себя.

    Считается по отброшенным строкам, а не вычитанием из числа разобранных.
    Строку без цены парсер выбрасывает, то есть в «разобранных» её нет, и
    разность всегда давала ноль: экран обещал, что правило чинит всё. В этой
    фикстуре два товара без цены остаются и после правила.
    """
    result = preview_rules(_SAMPLE, "tilda", current=None, candidate=_PRICE_RULE)
    assert result["still_without_price"] == 2
    assert result["total"] == result["with_price_after"] + result["still_without_price"]


def test_preview_measures_the_candidate_on_top_of_what_is_already_on():
    """Правила накапливаются, и предпросмотр обязан считать так же.

    `apply` в админке сливает кандидата с текущим набором. Предпросмотр,
    считающий кандидата вместо набора, показывал бы числа другого источника:
    у 1С с включённым `sku_field` наборы артикулов до и после разные, и
    «изменится у N» посчитано не на тех ключах.
    """
    current = {"price_from_descr": {"pattern": "from_amount"}}
    with_current_only = preview_rules(
        _SAMPLE, "tilda", current=current, candidate=None
    )

    assert with_current_only["with_price_after"] == with_current_only["with_price_now"]
    assert with_current_only["adds"] == 0


def test_preview_of_no_rule_changes_nothing():
    result = preview_rules(_SAMPLE, "tilda", current=None, candidate=None)
    assert result["adds"] == 0
    assert result["with_price_now"] == result["with_price_after"]


def test_suggestion_finds_the_price_hiding_in_the_description():
    """То, чего система не «понимает», но может заметить и предложить."""
    [suggestion] = suggest_price_rules(_SAMPLE, "tilda")

    assert suggestion["rules"] == _PRICE_RULE
    assert suggestion["adds"] > 0
    assert suggestion["samples"]


def test_a_shop_with_ordinary_prices_gets_no_suggestions(tmp_path):
    """Предлагать правило там, где всё и так работает, значит звать чинить рабочее."""
    feed = tmp_path / "plain.json"
    feed.write_text(
        '{"products": [{"uid": "1", "sku": "A-1", "title": "Стул", "price": "100",'
        ' "descr": "Удобный стул", "partuids": "[]"}], "parts": []}',
        encoding="utf-8",
    )
    assert suggest_price_rules(feed, "tilda") == []


def test_a_parser_without_rules_suggests_nothing(tmp_path):
    """У YML соглашений магазина нет: предлагать нечего, падать тоже не за что."""
    feed = tmp_path / "feed.yml"
    feed.write_text(
        "<yml_catalog><shop><offers></offers></shop></yml_catalog>", encoding="utf-8"
    )
    assert suggest_price_rules(feed, "yml") == []
