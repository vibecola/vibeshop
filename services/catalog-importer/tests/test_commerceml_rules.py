"""Соглашения магазина в выгрузке 1С как правила, а не как парсер (NEC-547).

CommerceML — стандарт самой 1С, а не самописный формат каждой компании: схема
одна у всех, кто нажал «выгрузить в интернет-магазин». Различаются не файлы, а
соглашения внутри них, и все они сегодня зашиты строками в парсере.

Три из них молчаливые — то есть дают не ошибку, а неверные данные:

* цена: `_select_prices` ищет «для сайта», потом «рознич», а не найдя, берёт
  первую попавшуюся. У магазина с типами «Опт 1» и «Интернет-магазин» это
  оптовая цена в розничном каталоге;
* зачёркнутая цена: розница навязана как «старая», хотя у кого-то это не так;
* остаток: суммируются ВСЕ склады. У магазина со складами «Витрина» и «Резерв»
  на витрину уезжает завышенное количество.

Артикул молчаливым не является (`Артикул` → `Код` → `Ид` даёт видимый
`sku_missing`), но порядок всё равно чужой, и выбрать его надо уметь.
"""

from decimal import Decimal
from pathlib import Path

import pytest

from catalog_importer.importers.apphome_commerceml import parse_commerceml_directory
from catalog_importer.importers.source_rules import (
    CommerceMlRules,
    SourceRuleError,
    commerceml_rule_kwargs,
)
from catalog_importer.importers.xlsx.product_row import IssueCode

_OPEN = '<КоммерческаяИнформация xmlns="urn:1C.ru:commerceml_3">'
_CLOSE = "</КоммерческаяИнформация>"


def _write(root: Path, relative: str, body: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def _shop(tmp_path: Path) -> Path:
    """Магазин, у которого ни один зашитый поиск не сработает.

    Типы цен названы «Опт 1» и «Интернет-магазин» — ни «для сайта», ни
    «рознич» в них нет. Складов два. Артикул пуст, а свой код лежит в
    реквизите.
    """
    root = tmp_path / "shop"
    _write(
        root,
        "pricelists/types.xml",
        _OPEN
        + """
        <Классификатор><ТипыЦен>
        <ТипЦены><Ид>opt</Ид><Наименование>Опт 1</Наименование></ТипЦены>
        <ТипЦены><Ид>web</Ид><Наименование>Интернет-магазин</Наименование></ТипЦены>
        </ТипыЦен></Классификатор>
        """
        + _CLOSE,
    )
    _write(
        root,
        "goods/goods.xml",
        _OPEN
        + """
        <Каталог><Товары><Товар>
        <Ид>p-1</Ид><Наименование>Стул дубовый</Наименование>
        <ЗначенияРеквизитов>
        <ЗначениеРеквизита><Наименование>Код</Наименование><Значение>ST-100</Значение></ЗначениеРеквизита>
        </ЗначенияРеквизитов>
        </Товар></Товары></Каталог>
        """
        + _CLOSE,
    )
    _write(
        root,
        "prices/prices.xml",
        _OPEN
        + """
        <ПакетПредложений><Предложения><Предложение>
        <Ид>p-1</Ид>
        <Цены>
        <Цена><ИдТипаЦены>opt</ИдТипаЦены><ЦенаЗаЕдиницу>500</ЦенаЗаЕдиницу></Цена>
        <Цена><ИдТипаЦены>web</ИдТипаЦены><ЦенаЗаЕдиницу>900</ЦенаЗаЕдиницу></Цена>
        </Цены>
        </Предложение></Предложения></ПакетПредложений>
        """
        + _CLOSE,
    )
    _write(
        root,
        "rests/rests.xml",
        _OPEN
        + """
        <ПакетПредложений><Предложения><Предложение>
        <Ид>p-1</Ид>
        <Остатки>
        <Остаток><Склад><Ид>vitrina</Ид><Количество>2</Количество></Склад></Остаток>
        <Остаток><Склад><Ид>rezerv</Ид><Количество>40</Количество></Склад></Остаток>
        </Остатки>
        </Предложение></Предложения></ПакетПредложений>
        """
        + _CLOSE,
    )
    return root


def _only(rows):
    assert len(rows) == 1, rows
    return rows[0]


def test_without_rules_the_shop_gets_the_wrong_price_and_stock(tmp_path):
    """Фиксируем сегодняшнее поведение, чтобы было видно, что чинят правила."""
    rows, _ = parse_commerceml_directory(_shop(tmp_path))
    row = _only(rows)

    # Ни «для сайта», ни «рознич» не нашлись — взята первая попавшаяся, оптовая.
    assert row.price == Decimal("500")
    # Сложены оба склада, включая резерв.
    assert row.quantity == Decimal("42")
    # Артикула нет, код взят из реквизита по зашитому порядку.
    assert row.sku == "ST-100"


def test_price_type_rule_picks_the_shops_own_price(tmp_path):
    rows, _ = parse_commerceml_directory(
        _shop(tmp_path),
        **commerceml_rule_kwargs({"price_type": {"id": "web"}}),
    )
    assert _only(rows).price == Decimal("900")


def test_old_price_type_rule_sets_the_struck_through_price(tmp_path):
    """Зачёркнутая цена — соглашение магазина, а не «розница всегда старая»."""
    rows, _ = parse_commerceml_directory(
        _shop(tmp_path),
        **commerceml_rule_kwargs(
            {"price_type": {"id": "web"}, "old_price_type": {"id": "opt"}}
        ),
    )
    row = _only(rows)
    assert row.price == Decimal("900")
    # Опт ниже витринной цены, зачёркивать нечего: старая цена обязана быть выше.
    assert row.old_price is None


def test_warehouse_rule_counts_only_the_shelf(tmp_path):
    """Резерв на витрину не уезжает."""
    rows, _ = parse_commerceml_directory(
        _shop(tmp_path),
        **commerceml_rule_kwargs({"stock": {"warehouses": ["vitrina"]}}),
    )
    assert _only(rows).quantity == Decimal("2")


def test_sku_rule_takes_the_field_the_shop_calls_an_article(tmp_path):
    rows, _ = parse_commerceml_directory(
        _shop(tmp_path),
        **commerceml_rule_kwargs({"sku_field": {"source": "Ид"}}),
    )
    assert _only(rows).sku == "p-1"


def test_a_named_sku_field_is_named_in_the_error_too(tmp_path):
    """Правило сузило поиск артикула — сузилась и жалоба.

    «Отсутствуют Артикул, Код и Ид» после правила `sku_field` — неправда: два
    поля из трёх мы и не смотрели. Компания по такой жалобе пойдёт проверять в
    1С три поля вместо одного, и два из них окажутся в порядке.
    """
    _, issues = parse_commerceml_directory(
        _shop(tmp_path),
        **commerceml_rule_kwargs({"sku_field": {"source": "Артикул"}}),
    )
    texts = [issue.text for issue in issues if issue.code is IssueCode.SKU_MISSING]
    assert texts == ["отсутствует Артикул"]


def test_empty_rules_change_nothing(tmp_path):
    assert commerceml_rule_kwargs({}) == {}
    assert commerceml_rule_kwargs(None) == {}


def test_unknown_rule_is_loud():
    with pytest.raises(SourceRuleError):
        commerceml_rule_kwargs({"price_from_descr": {"pattern": "from_amount"}})


def test_unknown_sku_source_is_loud():
    """Опечатка в поле артикула иначе тихо вернула бы прежний порядок."""
    with pytest.raises(SourceRuleError):
        commerceml_rule_kwargs({"sku_field": {"source": "Артикулъ"}})


def test_rules_object_is_what_reaches_the_parser():
    kwargs = commerceml_rule_kwargs({"price_type": {"id": "web"}})
    assert isinstance(kwargs["rules"], CommerceMlRules)
    assert kwargs["rules"].price_type == "web"


def test_registry_hands_1c_rules_to_the_parser():
    """Без этого правило лежит в БД и никогда не доезжает до разбора."""
    from catalog_importer.importers.registry import get_import_parser

    parser = get_import_parser("apphome_commerceml")
    kwargs = parser.rule_kwargs({"price_type": {"id": "web"}})
    assert isinstance(kwargs["rules"], CommerceMlRules)
    assert parser.rule_kwargs(None) == {}


def test_tilda_rules_are_not_accepted_by_1c_and_the_other_way_round():
    """Правило одного формата, положенное другому, — ошибка настройки, не шум."""
    from catalog_importer.importers.registry import get_import_parser

    with pytest.raises(SourceRuleError):
        get_import_parser("apphome_commerceml").rule_kwargs(
            {"price_from_descr": {"pattern": "from_amount"}}
        )
    with pytest.raises(SourceRuleError):
        get_import_parser("tilda").rule_kwargs({"price_type": {"id": "web"}})
