from collections import Counter
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from catalog_importer.importers.lighttech import (
    LightTechFileType,
    detect_lighttech_file_type,
    parse_lighttech_xlsx,
)


def _write_xlsx(path: Path, headers: list[str], rows: list[list[object]]) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheetname"
    ws.append(headers)
    for row in rows:
        ws.append(row)
    wb.save(path)
    return path


def _elektrostandard_headers() -> list[str]:
    return [
        "Код номенклатуры",
        "Артикул",
        "Наименование",
        "Полное наименование",
        "Цена",
        "Старая цена",
        "Кратность отгрузки",
        "Ед. измерения",
        "Url",
        "Торговая марка",
        "Коллекция",
        "Категория",
        "Наличие",
        "Изображения номенклатуры на сайте",
        "Упаковка: Вес, кг",
        "Штрихкод",
        "SEO название",
        "SEO название для сайта",
        "Описание",
        "Комплектация",
        "Группа",
        "3D модель",
        "Код ТН ВЭД",
        "Бренд",
        "Гарантийный срок, мес.",
        "Товары в коллекции",
        "Торговая группа",
        "Тип изделия",
        "Материал изделия",
        "Материал",
        "Материал [для фильтров]",
        "Цвет изделия",
        "Цвет",
        "Цвет [для фильтров]",
        "Цена, руб.",
        *[f"Изображение {i}" for i in range(1, 13)],
    ]


def _row(
    *,
    sku: str = "A-1",
    name: str = "SEO товар",
    price: object = "100",
    old_price: object = "",
    quantity: object = "5",
    image_1: object = "https://cdn.example.test/1.jpg",
    image_2: object = "",
    description: object = (
        "&lt;p&gt;Первый абзац&lt;/p&gt;&lt;p&gt;Второй абзац&lt;/p&gt;"
        "&lt;ul&gt;&lt;li&gt;Пункт 1&lt;/li&gt;&lt;li&gt;Пункт 2&lt;/li&gt;&lt;/ul&gt;"
    ),
    material: object = "Металл",
    color: object = "Черный",
    filter_color: object = "черный",
    barcode: object = "111",
) -> list[object]:
    return [
        "code-1",
        sku,
        "Наименование товара",
        "Полное наименование товара",
        price,
        old_price,
        "1",
        "Штука",
        "https://example.test/product",
        "Elektrostandard",
        "Коллекция",
        "Новинка",
        quantity,
        "https://fallback.test/1.jpg;https://fallback.test/2.jpg",
        "1.2",
        barcode,
        "SEO товар",
        name,
        description,
        "Светильник, инструкция",
        "Китай",
        "https://example.test/model.glb",
        "9405110033",
        "Elektrostandard",
        "60",
        "Товар 1; Товар 2",
        "Свет",
        "потолочный светильник",
        material,
        material,
        material.lower(),
        color,
        color,
        filter_color,
        price,
        image_1,
        image_2,
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
    ]


def test_detect_lighttech_file_type_elektrostandard(tmp_path: Path) -> None:
    path = _write_xlsx(tmp_path / "elektro.xlsx", _elektrostandard_headers(), [_row()])

    assert detect_lighttech_file_type(path) is LightTechFileType.ELEKTROSTANDARD


def test_parse_lighttech_xlsx_maps_eurosvet_product_row(
    tmp_path: Path,
) -> None:
    headers = [
        "Код номенклатуры",
        "Артикул",
        "Наименование",
        "Полное наименование",
        "Цена",
        "Старая цена",
        "Url",
        "Торговая марка",
        "Категория",
        "Наличие",
        "SEO название для сайта",
        "Описание",
        "Бренд",
        "Гарантийный срок, мес.",
        "Тип изделия",
        "Цвет [для фильтров]",
        "Изображение 13",
        "Изображение 14",
    ]
    path = _write_xlsx(
        tmp_path / "eurosvet.xlsx",
        headers,
        [
            [
                "c1",
                "E-1",
                "n",
                "f",
                "100",
                "120",
                "https://example.test/product",
                "Eurosvet",
                "Новинка",
                "10",
                "SEO Eurosvet",
                "&lt;p&gt;Описание&lt;/p&gt;",
                "Eurosvet",
                "36",
                "подвесной светильник",
                "белый",
                "https://cdn.example.test/13.jpg",
                "https://cdn.example.test/14.jpg",
            ]
        ],
    )

    assert detect_lighttech_file_type(path) is LightTechFileType.EUROSVET
    rows, errors = parse_lighttech_xlsx(path)

    assert errors == []
    assert len(rows) == 1
    row = rows[0]
    assert row.sku == "E-1"
    assert row.name == "SEO Eurosvet"
    assert row.price == Decimal("100")
    assert row.old_price == Decimal("120")
    assert row.quantity == Decimal("10")
    assert row.category_source == "Подвесной светильник"
    assert row.brand == "Eurosvet"
    assert row.warranty == "36"
    assert row.description == "Описание"
    assert row.image_urls == (
        "https://cdn.example.test/13.jpg",
        "https://cdn.example.test/14.jpg",
    )
    assert {c.name for c in row.characteristics} == {"Цвет"}


def test_parse_lighttech_xlsx_maps_elektrostandard_product_row(
    tmp_path: Path,
) -> None:
    path = _write_xlsx(
        tmp_path / "elektro.xlsx",
        _elektrostandard_headers(),
        [_row(price="123.45", old_price="150", quantity="7")],
    )

    rows, errors = parse_lighttech_xlsx(path)

    assert errors == []
    assert len(rows) == 1
    row = rows[0]
    assert row.sku == "A-1"
    assert row.group_key is None
    assert row.name == "SEO товар"
    assert row.price == Decimal("123.45")
    assert row.old_price == Decimal("150")
    assert row.quantity == Decimal("7")
    assert row.unit == "Штука"
    assert row.category_source == "Потолочный светильник"
    assert row.brand == "Elektrostandard"
    assert row.image_urls == ("https://cdn.example.test/1.jpg",)
    assert row.description == "Первый абзац\n\nВторой абзац\n\n- Пункт 1\n- Пункт 2"
    assert row.equipment == "Светильник, инструкция"
    assert row.warranty == "60"
    assert row.is_custom is False
    assert row.is_published is True

    characteristic_names = {characteristic.name for characteristic in row.characteristics}
    assert "Код номенклатуры" not in characteristic_names
    assert "Наименование" not in characteristic_names
    assert "Полное наименование" not in characteristic_names
    assert "Упаковка: Вес, кг" not in characteristic_names
    assert "Штрихкод" not in characteristic_names
    assert "SEO название" not in characteristic_names
    assert "Комплектация" not in characteristic_names
    assert "Группа" not in characteristic_names
    assert "3D модель" not in characteristic_names
    assert "Код ТН ВЭД" not in characteristic_names
    assert "Товары в коллекции" not in characteristic_names
    assert "Торговая группа" not in characteristic_names
    assert "Тип изделия" not in characteristic_names
    assert "Цвет изделия" not in characteristic_names
    assert "Материал изделия" not in characteristic_names
    assert "Материал" in characteristic_names
    assert "Материал [для фильтров]" not in characteristic_names

    characteristic_counts = Counter(
        characteristic.name for characteristic in row.characteristics
    )
    assert characteristic_counts["Материал"] == 1
    assert characteristic_counts["Цвет"] == 1


def test_parse_lighttech_xlsx_uses_fallback_images(tmp_path: Path) -> None:
    path = _write_xlsx(
        tmp_path / "elektro.xlsx",
        _elektrostandard_headers(),
        [_row(image_1="", image_2="")],
    )

    rows, errors = parse_lighttech_xlsx(path)

    assert errors == []
    assert rows[0].image_urls == (
        "https://fallback.test/1.jpg",
        "https://fallback.test/2.jpg",
    )


def test_parse_lighttech_xlsx_groups_repeated_sku_and_marks_axes(
    tmp_path: Path,
) -> None:
    path = _write_xlsx(
        tmp_path / "elektro.xlsx",
        _elektrostandard_headers(),
        [
            _row(sku="DUP", color="Черный", barcode="111"),
            _row(sku="DUP", color="Белый", filter_color="белый", barcode="222"),
            _row(sku="SINGLE", color="Красный", barcode="333"),
        ],
    )

    rows, errors = parse_lighttech_xlsx(path)

    assert errors == []
    assert [row.sku for row in rows] == ["DUP/1", "DUP/2", "SINGLE"]
    assert [row.group_key for row in rows] == ["DUP", "DUP", None]

    first_axes = {c.name for c in rows[0].characteristics if c.is_axis}
    second_axes = {c.name for c in rows[1].characteristics if c.is_axis}
    single_axes = {c.name for c in rows[2].characteristics if c.is_axis}
    assert first_axes == {"Цвет"}
    assert second_axes == {"Цвет"}
    assert single_axes == set()


def test_parse_lighttech_xlsx_collects_row_errors(tmp_path: Path) -> None:
    path = _write_xlsx(
        tmp_path / "elektro.xlsx",
        _elektrostandard_headers(),
        [
            _row(sku="", price="bad"),
            _row(sku="A-2", name="", quantity="many"),
            _row(sku="A-3", price="10"),
        ],
    )

    rows, errors = parse_lighttech_xlsx(path)

    assert [row.sku for row in rows] == ["A-3"]
    assert len(errors) == 2
    assert "Артикул пуст" in str(errors[0])
    assert "Цена" in str(errors[0])
    assert "SEO название для сайта пусто" in str(errors[1])
    assert "Наличие" in str(errors[1])


def test_parse_lighttech_xlsx_smoke_real_elektrostandard_file() -> None:
    path = (
        Path(__file__).resolve().parents[1]
        / "ЛайтТех"
        / "prices-elektrostandard-rur-utf-8.xlsx"
    )
    if not path.exists():
        pytest.skip("Реальный прайс ЛайтТех отсутствует локально")

    rows, errors = parse_lighttech_xlsx(path)

    assert errors == []
    assert len(rows) > 2000
    assert any(row.group_key for row in rows)


def test_parse_lighttech_xlsx_smoke_real_eurosvet_file() -> None:
    path = (
        Path(__file__).resolve().parents[1]
        / "ЛайтТех"
        / "prices-eurosvet-rur-utf-8.xlsx"
    )
    if not path.exists():
        pytest.skip("Реальный прайс ЛайтТех Eurosvet отсутствует локально")

    rows, errors = parse_lighttech_xlsx(path)

    assert len(errors) == 1
    assert "Строка 26: Цена: цена пуста" in [str(e) for e in errors]
    assert len(rows) > 1700
    assert any(row.group_key for row in rows)
    assert all(row.category_source != "Новинка" for row in rows)


def test_lighttech_row_errors_are_coded_row_invalid(tmp_path: Path) -> None:
    path = _write_xlsx(
        tmp_path / "elektro.xlsx",
        _elektrostandard_headers(),
        [_row(sku="", price="bad")],
    )
    _, [issue] = parse_lighttech_xlsx(path)
    assert issue.code == "row_invalid"
