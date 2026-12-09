from decimal import Decimal
from pathlib import Path

import openpyxl

from catalog_importer.importers.xlsx.parser import parse_xlsx
from catalog_importer.importers.xlsx.template import build_template
from catalog_importer.importers.xlsx.v1.common import SYSTEM_HEADERS
from catalog_importer.importers.xlsx.v1.products_sheet import PRODUCTS_SHEET


def _fill_row(ws, row_idx: int, values: dict[str, object]) -> None:
    for header, value in values.items():
        col = SYSTEM_HEADERS.index(header) + 1
        ws.cell(row=row_idx, column=col, value=value)


def test_integration_full_catalog(tmp_path: Path) -> None:
    out = tmp_path / "template.xlsx"
    build_template(out)
    wb = openpyxl.load_workbook(out)
    ws = wb[PRODUCTS_SHEET]

    char_start_col = len(SYSTEM_HEADERS) + 1
    ws.cell(row=1, column=char_start_col, value="Цвет")
    ws.cell(row=1, column=char_start_col + 1, value="Размер*")
    ws.cell(row=1, column=char_start_col + 2, value="Материал!")

    rows_data = [
        {
            "Артикул": "STUL-001",
            "Артикул модели": "STUL",
            "Название": "Стул дубовый",
            "Категория": "Мебель/Стулья",
            "Бренд": "IKEA",
            "Цена": "4500,50",
            "Старая цена": "5000",
            "Остаток": "",
            "Ед. измерения": "шт",
            "Фото 1": "https://example.com/stul-1.jpg",
            "Фото 2": "https://example.com/stul-2.jpg",
            "Товар на заказ": "нет",
            "Опубликовать": "да",
            "О товаре": "Коротко о стуле",
            "Комплектация": "Стул",
            "Гарантия": "1 год",
            "Дополнительная информация": "Для дома",
            "Описание": "Прочный стул",
        },
        {
            "Артикул": "STUL-002",
            "Артикул модели": "STUL",
            "Название": "Стул сосновый",
            "Категория": "Мебель/Стулья",
            "Бренд": "IKEA",
            "Цена": 3200,
            "Остаток": 3,
            "Товар на заказ": "нет",
            "Опубликовать": "да",
            "Описание": None,
        },
        {
            "Артикул": "LAMP-A19",
            "Артикул модели": None,
            "Название": "Лампа A19 9W",
            "Категория": "Свет/Лампы",
            "Бренд": "Philips",
            "Цена": 250,
            "Остаток": 0,
            "Товар на заказ": "да",
            "Опубликовать": "да",
            "Описание": "LED 9W",
        },
    ]
    char_values = [
        ("Коричневый", "45x45x90", "Дуб"),
        ("Светлый", "45x45x90", "Сосна"),
        (None, None, None),
    ]

    for row_idx, (data, chars) in enumerate(zip(rows_data, char_values), start=2):
        _fill_row(ws, row_idx, data)
        for offset, value in enumerate(chars):
            if value is not None:
                ws.cell(row=row_idx, column=char_start_col + offset, value=value)

    wb.save(out)
    wb.close()

    rows, errors = parse_xlsx(out)

    assert errors == []
    assert len(rows) == 3
    assert rows[0].sku == "STUL-001"
    assert rows[0].price == Decimal("4500.50")
    assert rows[0].old_price == Decimal("5000")
    assert rows[0].quantity is None
    assert rows[0].unit == "шт"
    assert rows[0].image_urls == (
        "https://example.com/stul-1.jpg",
        "https://example.com/stul-2.jpg",
    )
    assert rows[0].is_custom is False
    assert rows[0].is_published is True
    assert rows[0].about_product == "Коротко о стуле"
    assert rows[0].equipment == "Стул"
    assert rows[0].warranty == "1 год"
    assert rows[0].extra_info == "Для дома"
    assert {c.name: c.value for c in rows[0].characteristics} == {
        "Цвет": "Коричневый",
        "Размер": "45x45x90",
        "Материал": "Дуб",
    }
    assert {
        c.name: c.is_axis for c in rows[0].characteristics
    } == {
        "Цвет": True,
        "Размер": True,
        "Материал": False,
    }
    assert rows[1].description is None
    assert rows[1].quantity == Decimal("3")
    assert rows[2].quantity == Decimal("0")
    assert rows[2].is_custom is True
    assert rows[2].characteristics == ()


def test_integration_mixed_errors(tmp_path: Path) -> None:
    out = tmp_path / "template.xlsx"
    build_template(out)
    wb = openpyxl.load_workbook(out)
    ws = wb[PRODUCTS_SHEET]

    sku_col = SYSTEM_HEADERS.index("Артикул") + 1
    name_col = SYSTEM_HEADERS.index("Название") + 1
    price_col = SYSTEM_HEADERS.index("Цена") + 1

    ws.cell(row=2, column=sku_col, value="A-1")
    ws.cell(row=2, column=name_col, value="A")
    ws.cell(row=2, column=price_col, value=100)

    ws.cell(row=3, column=sku_col, value="A-2")
    ws.cell(row=3, column=name_col, value="B")
    ws.cell(row=3, column=price_col, value="abc")

    ws.cell(row=4, column=sku_col, value="A-1")
    ws.cell(row=4, column=name_col, value="C")
    ws.cell(row=4, column=price_col, value=200)

    wb.save(out)
    wb.close()

    rows, errors = parse_xlsx(out)

    assert [row.sku for row in rows] == ["A-1"]
    assert len(errors) == 2
    assert any("Цена" in str(error) and "3" in str(error) for error in errors)
    assert any("дубл" in str(error).lower() and "4" in str(error) for error in errors)
