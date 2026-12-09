import hashlib
import json
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from catalog_importer.importers.apphome_commerceml import (
    APPHOME_COMMERCE_ML_SLUG,
    parse_apphome_commerceml,
    parse_commerceml_directory,
)
from catalog_importer.importers.xlsx import ImportValidationError

_OPEN = '<КоммерческаяИнформация xmlns="urn:1C.ru:commerceml_3">'
_CLOSE = "</КоммерческаяИнформация>"


def _write(root: Path, relative: str, body: str | bytes) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
    return path


def _sample_package(tmp_path: Path, *, with_manifest: bool) -> Path:
    root = tmp_path / "snapshot"
    prefix = "webdata/APB2C"
    _write(
        root,
        f"{prefix}/groups/groups.xml",
        _OPEN
        + """
        <Классификатор><Группы><Группа><Ид>root</Ид><Наименование>Мебель</Наименование>
        <Группы><Группа><Ид>chairs</Ид><Наименование>Стулья</Наименование></Группа></Группы>
        </Группа></Группы></Классификатор>
        """
        + _CLOSE,
    )
    _write(
        root,
        f"{prefix}/units/units.xml",
        _OPEN
        + """
        <Классификатор><ЕдиницыИзмерения><ЕдиницаИзмерения>
        <Ид>796 </Ид><НаименованиеКраткое>шт</НаименованиеКраткое>
        </ЕдиницаИзмерения></ЕдиницыИзмерения></Классификатор>
        """
        + _CLOSE,
    )
    _write(
        root,
        f"{prefix}/priceLists/types.xml",
        _OPEN
        + """
        <Классификатор><ТипыЦен>
        <ТипЦены><Ид>retail</Ид><Наименование>Розничная RUB</Наименование></ТипЦены>
        <ТипЦены><Ид>site</Ид><Наименование>Цена для сайта RUB</Наименование></ТипЦены>
        </ТипыЦен></Классификатор>
        """
        + _CLOSE,
    )
    _write(
        root,
        f"{prefix}/propertiesGoods/properties.xml",
        _OPEN
        + """
        <Классификатор><Свойства><Свойство><Ид>color</Ид><Наименование>Цвет</Наименование>
        <ВариантыЗначений><Справочник><ИдЗначения>brown</ИдЗначения>
        <Значение>Коричневый</Значение></Справочник></ВариантыЗначений>
        </Свойство></Свойства></Классификатор>
        """
        + _CLOSE,
    )
    _write(
        root,
        f"{prefix}/prices/prices.xml",
        _OPEN
        + """
        <ПакетПредложений><Предложения><Предложение><Ид>product-1</Ид><Цены>
        <Цена><ИдТипаЦены>retail</ИдТипаЦены><ЦенаЗаЕдиницу>1200</ЦенаЗаЕдиницу></Цена>
        <Цена><ИдТипаЦены>site</ИдТипаЦены><ЦенаЗаЕдиницу>1000</ЦенаЗаЕдиницу></Цена>
        </Цены></Предложение></Предложения></ПакетПредложений>
        """
        + _CLOSE,
    )
    _write(
        root,
        f"{prefix}/rests/rests.xml",
        _OPEN
        + """
        <ПакетПредложений><Предложения><Предложение><Ид>product-1</Ид><Остатки>
        <Остаток><Склад><Количество>2</Количество></Склад></Остаток>
        <Остаток><Склад><Количество>3.5</Количество></Склад></Остаток>
        </Остатки></Предложение></Предложения></ПакетПредложений>
        """
        + _CLOSE,
    )
    _write(
        root,
        f"{prefix}/goods/goods.xml",
        _OPEN
        + """
        <Каталог СодержитТолькоИзменения="true"><Товары>
        <Товар><Ид>product-1</Ид><ПометкаУдаления>false</ПометкаУдаления>
        <Артикул>CHAIR-1</Артикул><Наименование>Стул</Наименование>
        <БазоваяЕдиница>796 </БазоваяЕдиница><Группы><Ид>chairs</Ид></Группы>
        <Описание>&lt;p&gt;Удобный &lt;b&gt;стул&lt;/b&gt;&lt;/p&gt;</Описание>
        <Картинка>import_files/aa/photo.jpg</Картинка><Страна>ВЬЕТНАМ</Страна>
        <Изготовитель><Наименование>AppHome</Наименование></Изготовитель>
        <ЗначенияСвойств><ЗначенияСвойства><Ид>color</Ид><Значение>brown</Значение>
        </ЗначенияСвойства></ЗначенияСвойств>
        <ЗначенияРеквизитов>
        <ЗначениеРеквизита><Наименование>Краткое описание</Наименование>
        <Значение>Для кухни</Значение></ЗначениеРеквизита>
        <ЗначениеРеквизита><Наименование>Коллекция</Наименование><Значение>Loft</Значение></ЗначениеРеквизита>
        </ЗначенияРеквизитов><Вес>4.2</Вес></Товар>
        <Товар><Ид>deleted</Ид><ПометкаУдаления>true</ПометкаУдаления>
        <Артикул>OLD</Артикул><Наименование>Удалённый</Наименование></Товар>
        </Товары></Каталог>
        """
        + _CLOSE,
    )
    image = _write(root, f"{prefix}/goods/import_files/aa/photo.jpg", b"jpeg")

    if not with_manifest:
        return root

    files = []
    for item in sorted(root.rglob("*")):
        if not item.is_file():
            continue
        relative = item.relative_to(root).as_posix()
        body = item.read_bytes()
        files.append(
            {
                "file_id": "image-id" if item == image else relative.replace("/", "-"),
                "relative_path": relative,
                "mime_type": "image/jpeg" if item == image else "application/xml",
                "size": len(body),
                "md5_checksum": hashlib.md5(body, usedforsecurity=False).hexdigest(),
                "modified_time": "2026-08-19T10:00:00Z",
                "resource_key": "rk" if item == image else None,
            }
        )
    manifest = root / "drive-manifest.json"
    manifest.write_text(json.dumps({"files": files}), encoding="utf-8")
    return manifest


def test_slug_is_stable() -> None:
    assert APPHOME_COMMERCE_ML_SLUG == "apphome_commerceml"


def test_parse_local_commerceml_directory(tmp_path: Path) -> None:
    rows, errors = parse_commerceml_directory(_sample_package(tmp_path, with_manifest=False))

    assert errors == []
    assert len(rows) == 1
    row = rows[0]
    assert row.sku == "CHAIR-1"
    assert row.name == "Стул"
    assert row.price == Decimal("1000")
    assert row.old_price == Decimal("1200")
    assert row.quantity == Decimal("5.5")
    assert row.unit == "шт"
    assert row.category_source == "Мебель > Стулья"
    assert row.brand == "AppHome"
    assert row.description == "Удобный стул"
    assert row.about_product == "Для кухни"
    assert Path(row.image_urls[0]).name == "photo.jpg"
    assert {(item.name, item.value) for item in row.characteristics} >= {
        ("Цвет", "Коричневый"),
        ("Коллекция", "Loft"),
        ("Страна", "ВЬЕТНАМ"),
        ("Вес, кг", "4.2"),
    }


def test_manifest_images_become_strict_drive_sources(tmp_path: Path) -> None:
    rows, errors = parse_apphome_commerceml(_sample_package(tmp_path, with_manifest=True))

    assert errors == []
    parsed = urlparse(rows[0].image_urls[0])
    query = parse_qs(parsed.query)
    assert parsed.scheme == "gdrive"
    assert parsed.netloc == "image-id"
    assert query["name"] == ["photo.jpg"]
    assert query["mime"] == ["image/jpeg"]
    assert query["resourcekey"] == ["rk"]


def test_manifest_rejects_path_traversal(tmp_path: Path) -> None:
    manifest = tmp_path / "drive-manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "files": [
                    {
                        "file_id": "bad",
                        "relative_path": "../goods.xml",
                        "mime_type": "application/xml",
                        "size": 1,
                        "md5_checksum": "0" * 32,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ImportValidationError, match="Небезопасный путь"):
        parse_apphome_commerceml(manifest)


# --- Коды причин (NEC-548) -------------------------------------------------


def _minimal(tmp_path: Path, goods_body: str, extra: dict[str, str] | None = None) -> Path:
    root = tmp_path / "min"
    _write(
        root,
        "goods/goods.xml",
        _OPEN + f"<Каталог><Товары>{goods_body}</Товары></Каталог>" + _CLOSE,
    )
    for relative, body in (extra or {}).items():
        _write(root, relative, _OPEN + body + _CLOSE)
    return root


def _codes(tmp_path: Path, goods_body: str, extra: dict[str, str] | None = None) -> set[str]:
    _, errors = parse_commerceml_directory(_minimal(tmp_path, goods_body, extra))
    return {issue.code for issue in errors}


def test_product_without_any_identifier_is_coded_sku_missing(tmp_path):
    codes = _codes(tmp_path, "<Товар><Наименование>Стул</Наименование></Товар>")
    assert "sku_missing" in codes


def test_product_without_name_is_coded_name_missing(tmp_path):
    codes = _codes(tmp_path, "<Товар><Ид>p1</Ид><Артикул>A-1</Артикул></Товар>")
    assert "name_missing" in codes


def test_product_without_any_price_is_coded_price_missing(tmp_path):
    """У 1С цена лежит в отдельном файле, и её может не быть вовсе."""
    codes = _codes(
        tmp_path,
        "<Товар><Ид>p1</Ид><Артикул>A-1</Артикул><Наименование>Стул</Наименование></Товар>",
    )
    assert "price_missing" in codes


def test_unreadable_price_value_is_coded_price_invalid(tmp_path):
    codes = _codes(
        tmp_path,
        "<Товар><Ид>p1</Ид><Артикул>A-1</Артикул><Наименование>Стул</Наименование></Товар>",
        {
            "prices/prices.xml": "<ПакетПредложений><Предложения><Предложение><Ид>p1</Ид>"
            "<Цены><Цена><ИдТипаЦены>retail</ИдТипаЦены>"
            "<ЦенаЗаЕдиницу>договорная</ЦенаЗаЕдиницу></Цена></Цены>"
            "</Предложение></Предложения></ПакетПредложений>"
        },
    )
    assert "price_invalid" in codes


def test_unreadable_stock_is_coded_value_invalid(tmp_path):
    codes = _codes(
        tmp_path,
        "<Товар><Ид>p1</Ид><Артикул>A-1</Артикул><Наименование>Стул</Наименование></Товар>",
        {
            "rests/rests.xml": "<ПакетПредложений><Предложения><Предложение><Ид>p1</Ид>"
            "<Остатки><Остаток><Склад><Количество>много</Количество></Склад></Остаток></Остатки>"
            "</Предложение></Предложения></ПакетПредложений>"
        },
    )
    assert "value_invalid" in codes
