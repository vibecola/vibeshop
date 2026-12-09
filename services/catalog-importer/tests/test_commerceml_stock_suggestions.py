"""Склады и поля артикула — тоже из файла магазина, а не из головы (NEC-547).

Типы цен подсказка уже показывает. Оставались два правила, которые настроить
было можно, а выбрать не из чего: `stock.warehouses` и `sku_field`. Ид склада в
1С такой же GUID, как ид типа цены, и требовать его руками — значит не
предлагать правило вовсе.

Мера у этих двух правил своя, и она не про цену:

* склад: у скольких товаров на нём вообще есть остаток и сколько его там. У
  магазина со складами «Витрина» 2 и «Резерв» 40 разница видна числом, и
  выбирать он будет по ней;
* поле артикула: у скольких товаров оно заполнено. `Ид` есть всегда, `Артикул`
  часто пуст, и выбрав его вслепую, админ получил бы каталог без артикулов.

Показываем варианты, а не готовое правило: складов магазин может держать
несколько сразу, и «Витрина + Магазин на Ленина» — обычный ответ.
"""

from pathlib import Path

from catalog_importer.services.rule_preview import (
    suggest_sku_fields,
    suggest_warehouses,
)

_OPEN = '<КоммерческаяИнформация xmlns="urn:1C.ru:commerceml_3">'
_CLOSE = "</КоммерческаяИнформация>"
_SLUG = "apphome_commerceml"


def _write(root: Path, relative: str, body: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def _shop(tmp_path: Path) -> Path:
    """Магазин с тремя складами, из которых объявлены только два.

    Третий склад встречается в остатках, но в справочнике его нет: так бывает,
    и промолчать о нём нельзя — фильтр остатков работает по ид из остатков, а
    не по справочнику.

    Артикул заполнен у одного товара из двух, `Код` — у обоих.
    """
    root = tmp_path / "shop"
    _write(
        root,
        "pricelists/classifier.xml",
        _OPEN
        + """
        <Классификатор><Склады>
        <Склад><Ид>vitrina</Ид><Наименование>Витрина</Наименование></Склад>
        <Склад><Ид>rezerv</Ид><Наименование>Резерв</Наименование></Склад>
        </Склады></Классификатор>
        """
        + _CLOSE,
    )
    _write(
        root,
        "goods/goods.xml",
        _OPEN
        + """
        <Каталог><Товары>
        <Товар>
        <Ид>p-1</Ид><Артикул>A-1</Артикул><Наименование>Стул</Наименование>
        <ЗначенияРеквизитов>
        <ЗначениеРеквизита><Наименование>Код</Наименование><Значение>K-1</Значение></ЗначениеРеквизита>
        </ЗначенияРеквизитов>
        </Товар>
        <Товар>
        <Ид>p-2</Ид><Наименование>Стол</Наименование>
        <ЗначенияРеквизитов>
        <ЗначениеРеквизита><Наименование>Код</Наименование><Значение>K-2</Значение></ЗначениеРеквизита>
        </ЗначенияРеквизитов>
        </Товар>
        </Товары></Каталог>
        """
        + _CLOSE,
    )
    _write(
        root,
        "rests/rests.xml",
        _OPEN
        + """
        <ПакетПредложений><Предложения>
        <Предложение><Ид>p-1</Ид><Остатки>
        <Остаток><Склад><Ид>vitrina</Ид><Количество>2</Количество></Склад></Остаток>
        <Остаток><Склад><Ид>rezerv</Ид><Количество>40</Количество></Склад></Остаток>
        </Остатки></Предложение>
        <Предложение><Ид>p-2</Ид><Остатки>
        <Остаток><Склад><Ид>vitrina</Ид><Количество>5</Количество></Склад></Остаток>
        <Остаток><Склад><Ид>sklad-3</Ид><Количество>7</Количество></Склад></Остаток>
        </Остатки></Предложение>
        </Предложения></ПакетПредложений>
        """
        + _CLOSE,
    )
    return root


def _by_id(found: list[dict]) -> dict[str, dict]:
    return {item["id"]: item for item in found}


def test_warehouses_come_from_the_file_with_the_names_the_shop_gave(tmp_path):
    found = suggest_warehouses(_shop(tmp_path), _SLUG)
    assert [item["id"] for item in found] == ["vitrina", "rezerv", "sklad-3"]
    assert [item["name"] for item in found] == ["Витрина", "Резерв", None]


def test_says_how_much_stock_sits_on_each_warehouse(tmp_path):
    """Число и есть весь выбор: «Витрина 7» против «Резерв 40»."""
    by_id = _by_id(suggest_warehouses(_shop(tmp_path), _SLUG))
    assert by_id["vitrina"]["products"] == 2
    assert by_id["vitrina"]["quantity"] == "7"
    assert by_id["rezerv"]["products"] == 1
    assert by_id["rezerv"]["quantity"] == "40"


def test_warehouse_missing_from_the_classifier_is_still_offered(tmp_path):
    """Остатки фильтруются по ид из остатков, а не по справочнику.

    Умолчать о таком складе значило бы показать сумму, которую ни одним
    сочетанием предложенных галочек не собрать.
    """
    by_id = _by_id(suggest_warehouses(_shop(tmp_path), _SLUG))
    assert by_id["sklad-3"]["name"] is None
    assert by_id["sklad-3"]["quantity"] == "7"


def test_quantities_come_back_as_decimal_strings(tmp_path):
    """Строкой, а не float: 0.001 кг не должно стать 0.0009999999."""
    for item in suggest_warehouses(_shop(tmp_path), _SLUG):
        assert isinstance(item["quantity"], str)


def test_sku_fields_say_how_many_products_carry_them(tmp_path):
    """`Ид` есть всегда, `Артикул` часто пуст — это видно до выбора."""
    found = {item["source"]: item for item in suggest_sku_fields(_shop(tmp_path), _SLUG)}
    assert found["Артикул"]["covers"] == 1
    assert found["Код"]["covers"] == 2
    assert found["Ид"]["covers"] == 2
    assert found["Артикул"]["total"] == 2


def test_sku_fields_are_offered_in_the_order_the_parser_tries_them(tmp_path):
    """Порядок подсказки повторяет умолчание парсера: `Артикул` → `Код` → `Ид`."""
    found = suggest_sku_fields(_shop(tmp_path), _SLUG)
    assert [item["source"] for item in found] == ["Артикул", "Код", "Ид"]


def test_tilda_has_neither_warehouses_nor_sku_fields(tmp_path):
    """У Tilda ни складов, ни выбора поля артикула нет, и спрашивать нечего."""
    feed = tmp_path / "feed.json"
    feed.write_text('{"products": [], "parts": []}', encoding="utf-8")
    assert suggest_warehouses(feed, "tilda") == []
    assert suggest_sku_fields(feed, "tilda") == []


def test_a_shop_without_stock_files_offers_no_warehouses(tmp_path):
    """Остатков в выгрузке может не быть вовсе: тогда предлагать нечего."""
    root = tmp_path / "shop"
    _write(root, "goods/goods.xml", _OPEN + "<Каталог><Товары/></Каталог>" + _CLOSE)
    assert suggest_warehouses(root, _SLUG) == []
