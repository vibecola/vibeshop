"""Выгрузка каталога в шаблон и обратная загрузка того же файла."""

from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from catalog_importer.importers.xlsx.export import (
    build_export,
    category_cell,
    characteristic_header,
    folder_cell,
    group_cell,
)
from catalog_importer.importers.xlsx.parser import parse_xlsx
from catalog_importer.importers.xlsx.v1.common import (
    SYSTEM_HEADERS,
    format_category_id,
    parse_category_id,
)
from catalog_importer.importers.xlsx.v1.products_sheet import PRODUCTS_SHEET

PATHS = {42: "Мебель / Диваны", 7: "Свет / Люстры"}
FOLDERS = {"мебель > диваны": "Мебель > Диваны", "краски/лаки": "Краски/Лаки"}


def _product(product_id: int, **overrides) -> dict:
    product = {
        "id": product_id,
        "sku": f"S-{product_id}",
        "name": f"Товар {product_id}",
        "price": Decimal("1990.50"),
        "old_price": None,
        "quantity": None,
        "unit": "шт",
        "brand": "Аскона",
        "is_custom": False,
        "is_published": True,
        "about_product": None,
        "equipment": None,
        "warranty": None,
        "extra_info": None,
        "description": "Описание",
        "group_id": 1000 + product_id,
        "import_group_key": f"S-{product_id}",
        "group_size": 1,
        "category_id": 42,
        "category_source": "import",
        "source_category_norm": "мебель > диваны",
        "images": [],
        "attributes": [],
    }
    product.update(overrides)
    return product


# ── пометка категории ───────────────────────────────────────────────────────


@pytest.mark.parametrize(("cell", "expected"), [
    ("[#42] Мебель / Диваны", 42),
    ("  [# 42 ]", 42),
    ("[#42]", 42),
    ("Диваны", None),
    ("42", None),
    (42, None),
    (None, None),
])
def test_parse_category_id(cell, expected):
    assert parse_category_id(cell) == expected


@pytest.mark.parametrize("cell", ["[#диваны]", "[#]", "[#0] Ноль", "[#12"])
def test_broken_marker_is_an_error_not_a_folder(cell):
    with pytest.raises(ValueError):
        parse_category_id(cell)


def test_format_category_id_round_trips():
    assert parse_category_id(format_category_id(42, "Мебель / Диваны")) == 42
    assert format_category_id(42) == "[#42]"


# ── что пишется в «Категорию» ───────────────────────────────────────────────


def test_folder_product_keeps_folder():
    """Категория от папки — в файле папка: после загрузки товар следует за ней."""
    assert category_cell(_product(1), FOLDERS, PATHS) == "Мебель/Диваны"


def test_pending_folder_product_keeps_folder():
    product = _product(1, category_id=None)
    assert category_cell(product, FOLDERS, PATHS) == "Мебель/Диваны"


def test_manual_product_gets_marker():
    """Разложен человеком — номер: импорт поставит ровно эту категорию."""
    product = _product(1, category_source="manual")
    assert category_cell(product, FOLDERS, PATHS) == "[#42] Мебель / Диваны"


def test_product_without_folder_gets_marker():
    product = _product(1, source_category_norm=None)
    assert category_cell(product, FOLDERS, PATHS) == "[#42] Мебель / Диваны"


def test_folder_without_mapping_row_uses_its_key():
    product = _product(1, source_category_norm="свет > люстры", category_id=7)
    assert category_cell(product, {}, PATHS) == "свет/люстры"


def test_folder_with_slash_in_name_falls_back_to_marker():
    """«Краски/Лаки» из фида шаблон прочёл бы как две папки — пишем номер."""
    product = _product(1, source_category_norm="краски/лаки", category_id=7)
    assert category_cell(product, FOLDERS, PATHS) == "[#7] Свет / Люстры"


def test_uncategorized_product_without_folder_is_empty():
    product = _product(1, category_id=None, source_category_norm=None)
    assert category_cell(product, FOLDERS, PATHS) is None


def test_folder_cell_joins_segments_with_slash():
    assert folder_cell("a > b", "A > B") == "A/B"


# ── «Артикул модели» ────────────────────────────────────────────────────────


@pytest.mark.parametrize(("overrides", "expected"), [
    ({}, None),
    ({"import_group_key": "MODEL-1"}, "MODEL-1"),
    ({"group_size": 3}, "S-1"),
    ({"import_group_key": None}, None),
    ({"import_group_key": None, "group_size": 2}, "группа-1001"),
])
def test_group_cell(overrides, expected):
    assert group_cell(_product(1, **overrides)) == expected


def test_characteristic_named_like_system_column_is_escaped():
    assert characteristic_header("Бренд") == "Бренд!"
    assert characteristic_header("Фото 12") == "Фото 12!"
    assert characteristic_header("Цвет") == "Цвет"


# ── файл целиком ────────────────────────────────────────────────────────────


def _write(tmp_path: Path, products: list[dict]) -> Path:
    path = tmp_path / "export.xlsx"
    path.write_bytes(build_export(products, folders=FOLDERS, paths=PATHS))
    return path


def test_export_round_trips_through_the_parser(tmp_path: Path):
    products = [
        _product(1, images=[f"https://s3/p{i}.jpg" for i in range(11)],
                 attributes=[{"name": "Цвет", "value": "Серый", "axis": True},
                             {"name": "Бренд", "value": "Своя", "axis": False}],
                 import_group_key="DIVAN", group_size=2, quantity=Decimal("3")),
        _product(2, import_group_key="DIVAN", group_size=2, group_id=1001,
                 attributes=[{"name": "Цвет", "value": "Синий", "axis": True}],
                 is_published=False, is_custom=True, images=["https://s3/v2.jpg"]),
        _product(3, category_source="manual", old_price=Decimal("2500")),
        _product(4, category_id=None, source_category_norm=None),
        _product(5, sku=None),
    ]

    rows, errors = parse_xlsx(_write(tmp_path, products))

    assert errors == []
    by_sku = {row.sku: row for row in rows}
    assert set(by_sku) == {"S-1", "S-2", "S-3", "S-4"}

    first = by_sku["S-1"]
    assert first.category_source == "Мебель > Диваны"
    assert first.category_id is None
    assert first.image_urls == tuple(f"https://s3/p{i}.jpg" for i in range(11))
    assert first.group_key == "DIVAN"
    assert first.price == Decimal("1990.5")
    assert first.quantity == Decimal("3")
    assert {(c.name, c.value) for c in first.characteristics} == {
        ("Цвет", "Серый"), ("Бренд", "Своя"),
    }
    # Цвет у вариантов разный — ось находится сама.
    assert any(c.is_axis for c in first.characteristics if c.name == "Цвет")

    second = by_sku["S-2"]
    assert second.is_published is False
    assert second.is_custom is True
    assert second.group_key == "DIVAN"

    manual = by_sku["S-3"]
    assert manual.category_id == 42
    assert manual.category_source is None
    assert manual.old_price == Decimal("2500")

    assert by_sku["S-4"].category_id is None
    assert by_sku["S-4"].category_source is None


def test_export_keeps_template_columns_and_sorts_rows(tmp_path: Path):
    products = [
        _product(1, category_id=None, source_category_norm=None),
        _product(2, category_source="manual"),
        _product(3),
    ]
    wb = openpyxl.load_workbook(_write(tmp_path, products))
    ws = wb[PRODUCTS_SHEET]
    header = [cell.value for cell in ws[1]]
    # Шапка ровно шаблонная: у выгрузки нет своего формата.
    assert header == list(SYSTEM_HEADERS)
    body = [[cell.value for cell in row] for row in ws.iter_rows(min_row=2)]
    category = header.index("Категория")
    # «[#…» по алфавиту раньше кириллицы; без категории — в конце.
    assert [row[0] for row in body] == ["S-2", "S-3", "S-1"]
    assert [row[category] for row in body] == [
        "[#42] Мебель / Диваны", "Мебель/Диваны", None,
    ]


def test_export_without_extra_photos_keeps_template_columns(tmp_path: Path):
    wb = openpyxl.load_workbook(_write(tmp_path, [_product(1)]))
    header = [cell.value for cell in wb[PRODUCTS_SHEET][1]]
    assert "Фото 8" in header
    assert "Фото 9" not in header


def test_empty_export_is_a_valid_template(tmp_path: Path):
    rows, errors = parse_xlsx(_write(tmp_path, []))
    assert rows == []
    assert errors == []


# ── находки QA ──────────────────────────────────────────────────────────────


def test_control_characters_do_not_break_the_export(tmp_path: Path):
    """Один  в описании ронял IllegalCharacterError и всю выгрузку."""
    rows, errors = parse_xlsx(_write(tmp_path, [_product(1, description="допосле")]))
    assert errors == []
    assert rows[0].description == "допосле"


def test_text_starting_with_equals_stays_text(tmp_path: Path):
    """«=1+1» openpyxl записал бы формулой: при чтении — пусто, в Excel — исполнение."""
    product = _product(
        1, name="=1+1", description='=HYPERLINK("http://x","y")',
        attributes=[{"name": "Цвет", "value": "=SUM(A1)", "axis": False}],
    )
    path = _write(tmp_path, [product])
    ws = openpyxl.load_workbook(path)[PRODUCTS_SHEET]
    assert all(cell.data_type != "f" for cell in ws[2])
    rows, errors = parse_xlsx(path)
    assert errors == []
    assert rows[0].name == "=1+1"
    assert rows[0].description == '=HYPERLINK("http://x","y")'
    assert rows[0].characteristics[0].value == "=SUM(A1)"


@pytest.mark.parametrize(("published", "images", "expected"), [
    (True, [], True),
    # Черновик поневоле: фото нет. «Нет» в файле оставило бы его черновиком и
    # после того, как ссылки на фото впишут.
    (False, [], True),
    # Фото есть, а не опубликован — так решил человек.
    (False, ["https://s3/a.jpg"], False),
])
def test_publish_cell(tmp_path: Path, published, images, expected):
    rows, _ = parse_xlsx(_write(tmp_path, [_product(1, is_published=published, images=images)]))
    assert rows[0].is_published is expected


def test_variants_with_different_categories_get_a_warning(tmp_path: Path):
    products = [
        _product(1, import_group_key="M", group_size=2, category_source="manual"),
        _product(2, import_group_key="M", group_size=2, group_id=1001, category_source="manual"),
    ]
    path = _write(tmp_path, products)
    wb = openpyxl.load_workbook(path)
    ws = wb[PRODUCTS_SHEET]
    header = [cell.value for cell in ws[1]]
    ws.cell(row=3, column=header.index("Категория") + 1).value = "[#7]"
    wb.save(path)

    rows, issues = parse_xlsx(path)

    assert len(rows) == 2
    assert [(i.blocking, i.sku) for i in issues] == [(False, "S-2")]
    assert "одна категория на все варианты" in issues[0].text
