"""Типы цен показываются из файла магазина, а не угадываются (NEC-547).

Ид типа цены — это GUID из 1С. Ни админ, ни компания его не знают и знать не
могут; список лежит в самой выгрузке (`ТипыЦен`), и парсер его и так читает.
Показать этот список — и есть весь «подбор правила» для 1С.

Мера тут другая, чем у Tilda. Там правило цену **добавляет** («станет у 202
вместо 79»), здесь — **меняет**: цена есть у всех, вопрос лишь в том, чья она.
Поэтому предпросмотр считает, у скольких товаров цена станет другой, и
показывает было → стало.
"""

import hashlib
import json
from decimal import Decimal
from pathlib import Path

from catalog_importer.services.rule_preview import preview_rules, suggest_price_types

_OPEN = '<КоммерческаяИнформация xmlns="urn:1C.ru:commerceml_3">'
_CLOSE = "</КоммерческаяИнформация>"


def _write(root: Path, relative: str, body: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def _shop(tmp_path: Path) -> Path:
    root = tmp_path / "shop"
    _write(
        root,
        "pricelists/types.xml",
        _OPEN
        + """
        <Классификатор><ТипыЦен>
        <ТипЦены><Ид>opt</Ид><Наименование>Опт 1</Наименование></ТипЦены>
        <ТипЦены><Ид>web</Ид><Наименование>Интернет-магазин</Наименование></ТипЦены>
        <ТипЦены><Ид>zakup</Ид><Наименование>Закупочная</Наименование></ТипЦены>
        </ТипыЦен></Классификатор>
        """
        + _CLOSE,
    )
    _write(
        root,
        "goods/goods.xml",
        _OPEN
        + """
        <Каталог><Товары>
        <Товар><Ид>p-1</Ид><Артикул>A-1</Артикул><Наименование>Стул</Наименование></Товар>
        <Товар><Ид>p-2</Ид><Артикул>A-2</Артикул><Наименование>Стол</Наименование></Товар>
        </Товары></Каталог>
        """
        + _CLOSE,
    )
    _write(
        root,
        "prices/prices.xml",
        _OPEN
        + """
        <ПакетПредложений><Предложения>
        <Предложение><Ид>p-1</Ид><Цены>
        <Цена><ИдТипаЦены>opt</ИдТипаЦены><ЦенаЗаЕдиницу>500</ЦенаЗаЕдиницу></Цена>
        <Цена><ИдТипаЦены>web</ИдТипаЦены><ЦенаЗаЕдиницу>900</ЦенаЗаЕдиницу></Цена>
        </Цены></Предложение>
        <Предложение><Ид>p-2</Ид><Цены>
        <Цена><ИдТипаЦены>opt</ИдТипаЦены><ЦенаЗаЕдиницу>1000</ЦенаЗаЕдиницу></Цена>
        <Цена><ИдТипаЦены>web</ИдТипаЦены><ЦенаЗаЕдиницу>1800</ЦенаЗаЕдиницу></Цена>
        </Цены></Предложение>
        </Предложения></ПакетПредложений>
        """
        + _CLOSE,
    )
    return _with_manifest(root)


def _with_manifest(root: Path) -> Path:
    """Тот же вход, что в проде: подбор правила смотрит на файл задачи, а у
    выгрузки 1С это `drive-manifest.json`, а не папка."""
    files = []
    for path in sorted(root.rglob("*.xml")):
        body = path.read_bytes()
        relative = path.relative_to(root).as_posix()
        files.append(
            {
                "file_id": relative,
                "relative_path": relative,
                "mime_type": "application/xml",
                "size": len(body),
                "md5_checksum": hashlib.md5(body).hexdigest(),
            }
        )
    manifest = root / "drive-manifest.json"
    manifest.write_text(json.dumps({"files": files}), encoding="utf-8")
    return manifest


def test_offers_every_price_type_the_shop_declared(tmp_path):
    found = suggest_price_types(_shop(tmp_path), "apphome_commerceml")
    assert [item["name"] for item in found] == ["Опт 1", "Интернет-магазин", "Закупочная"]
    assert [item["rules"]["price_type"]["id"] for item in found] == ["opt", "web", "zakup"]


def test_says_how_many_products_actually_carry_each_type(tmp_path):
    """Тип объявлен в справочнике, но пуст у товаров — это видно до выбора.

    «Закупочная» есть в списке 1С, а цен по ней нет ни у одного товара. Выбрав
    её вслепую, админ обнулил бы каталог.
    """
    by_id = {item["rules"]["price_type"]["id"]: item for item in suggest_price_types(
        _shop(tmp_path), "apphome_commerceml"
    )}
    assert by_id["web"]["covers"] == 2
    assert by_id["zakup"]["covers"] == 0


def test_shows_what_the_price_would_be(tmp_path):
    by_id = {item["rules"]["price_type"]["id"]: item for item in suggest_price_types(
        _shop(tmp_path), "apphome_commerceml"
    )}
    prices = {sample["name"]: sample["price"] for sample in by_id["web"]["samples"]}
    assert prices == {"Стул": "900", "Стол": "1800"}


def test_preview_counts_changed_prices_not_only_new_ones(tmp_path):
    """У 1С цена есть у всех: правило её МЕНЯЕТ, а не добавляет.

    Считать только «появившиеся» тут значит показать ноль и убедить админа, что
    правило ничего не делает.
    """
    result = preview_rules(
        _shop(tmp_path),
        "apphome_commerceml",
        current=None,
        candidate={"price_type": {"id": "web"}},
    )
    assert result["adds"] == 0
    assert result["changes"] == 2
    assert result["with_price_after"] == 2


def test_changed_samples_show_before_and_after(tmp_path):
    result = preview_rules(
        _shop(tmp_path),
        "apphome_commerceml",
        current=None,
        candidate={"price_type": {"id": "web"}},
    )
    sample = next(item for item in result["samples"] if item["name"] == "Стул")
    assert sample["price_before"] == "500"
    assert sample["price"] == "900"


def test_no_price_types_no_suggestions(tmp_path):
    """У Tilda типов цен нет вовсе, и спрашивать про них нечего."""
    feed = tmp_path / "feed.json"
    feed.write_text('{"products": [], "parts": []}', encoding="utf-8")
    assert suggest_price_types(feed, "tilda") == []


def test_prices_come_back_as_decimal_strings(tmp_path):
    """Строкой, а не float: 1800.00 не должно превратиться в 1799.9999999."""
    found = suggest_price_types(_shop(tmp_path), "apphome_commerceml")
    for item in found:
        for sample in item["samples"]:
            assert isinstance(sample["price"], str)
            assert Decimal(sample["price"]) > 0
