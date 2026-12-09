from pathlib import Path
from zipfile import ZipFile

import openpyxl

from catalog_importer.importers.xlsx.meta import (
    INSTRUCTION_SHEET,
    read_version,
)
from catalog_importer.importers.xlsx.parser import parse_xlsx
from catalog_importer.importers.xlsx.template import build_template
from catalog_importer.importers.xlsx.v1.common import SYSTEM_HEADERS
from catalog_importer.importers.xlsx.v1.products_sheet import PRODUCTS_SHEET


def test_build_template_creates_file(tmp_path: Path):
    out = tmp_path / "tmpl.xlsx"
    build_template(out)
    assert out.exists()


def test_template_has_both_sheets(tmp_path: Path):
    out = tmp_path / "tmpl.xlsx"
    build_template(out)
    wb = openpyxl.load_workbook(out)
    assert INSTRUCTION_SHEET in wb.sheetnames
    assert PRODUCTS_SHEET in wb.sheetnames


def test_template_version_round_trips(tmp_path: Path):
    out = tmp_path / "tmpl.xlsx"
    build_template(out)
    wb = openpyxl.load_workbook(out, data_only=True)
    assert read_version(wb) == 1


def test_template_products_header_starts_with_system_columns(tmp_path: Path):
    out = tmp_path / "tmpl.xlsx"
    build_template(out)
    wb = openpyxl.load_workbook(out)
    ws = wb[PRODUCTS_SHEET]
    header = [ws.cell(row=1, column=c).value for c in range(1, len(SYSTEM_HEADERS) + 1)]
    assert tuple(header) == SYSTEM_HEADERS
    assert "В наличии" not in header
    assert "Остаток" in header
    assert all(f"Фото {i}" in header for i in range(1, 9))


def test_template_has_characteristic_placeholders(tmp_path: Path):
    out = tmp_path / "tmpl.xlsx"
    build_template(out)
    wb = openpyxl.load_workbook(out)
    ws = wb[PRODUCTS_SHEET]
    placeholders = [
        ws.cell(row=1, column=c).value
        for c in range(len(SYSTEM_HEADERS) + 1, len(SYSTEM_HEADERS) + 6)
    ]
    assert all(
        p and str(p).startswith("Характеристика") for p in placeholders
    )


def test_template_headers_have_comments_and_wide_columns(tmp_path: Path):
    out = tmp_path / "tmpl.xlsx"
    build_template(out)
    wb = openpyxl.load_workbook(out)
    ws = wb[PRODUCTS_SHEET]

    for col in range(1, len(SYSTEM_HEADERS) + 1):
        cell = ws.cell(row=1, column=col)
        assert cell.comment is not None
        assert ws.column_dimensions[cell.column_letter].width >= 14

    with ZipFile(out) as xlsx:
        vml = xlsx.read("xl/drawings/commentsDrawing1.vml").decode("utf-8")
    assert "width:430px;height:150px" in vml


def test_template_has_dropdowns_and_numeric_validations(tmp_path: Path):
    out = tmp_path / "tmpl.xlsx"
    build_template(out)
    wb = openpyxl.load_workbook(out)
    ws = wb[PRODUCTS_SHEET]

    validations = list(ws.data_validations.dataValidation)
    assert any(v.type == "list" and "да,нет" in str(v.formula1) for v in validations)
    assert any(v.type == "list" and "шт" in str(v.formula1) for v in validations)
    assert any(
        v.type == "decimal"
        and v.operator == "greaterThanOrEqual"
        and str(v.formula1) == "0"
        for v in validations
    )
    assert any(
        v.type == "textLength"
        and v.operator == "lessThanOrEqual"
        and str(v.formula1) == "300"
        for v in validations
    )


def test_template_instruction_sheet_protected(tmp_path: Path):
    out = tmp_path / "tmpl.xlsx"
    build_template(out)
    wb = openpyxl.load_workbook(out)
    ws = wb[INSTRUCTION_SHEET]
    assert ws.protection.sheet is True


def test_empty_template_parses_with_zero_rows(tmp_path: Path):
    out = tmp_path / "tmpl.xlsx"
    build_template(out)
    rows, errors = parse_xlsx(out)
    assert rows == []
    assert errors == []


def test_template_can_be_filled_and_reparsed(tmp_path: Path):
    out = tmp_path / "tmpl.xlsx"
    build_template(out)
    wb = openpyxl.load_workbook(out)
    ws = wb[PRODUCTS_SHEET]
    # шапка содержит системные колонки на позициях 1..len(SYSTEM_HEADERS)
    sku_col = SYSTEM_HEADERS.index("Артикул") + 1
    name_col = SYSTEM_HEADERS.index("Название") + 1
    price_col = SYSTEM_HEADERS.index("Цена") + 1
    ws.cell(row=2, column=sku_col, value="A-1")
    ws.cell(row=2, column=name_col, value="Стул")
    ws.cell(row=2, column=price_col, value=100)
    wb.save(out)

    rows, errors = parse_xlsx(out)
    assert errors == []
    assert len(rows) == 1
    assert rows[0].sku == "A-1"


def test_template_limits_match_api(tmp_path: Path):
    """Проверки ввода в шаблоне — те же пределы, что у api-server.

    Шаблон разрешал в «О товаре» 500 знаков при пределе API 400: Excel строку
    пропускал, импорт ронял. Модели api-server читаются текстом — сервис
    отсюда не импортируется; в образе, где соседа нет, тест пропускается.
    """
    import re

    import pytest

    models = Path(__file__).resolve().parents[5] / "api-server" / "app" / "models" / "products.py"
    if not models.exists():
        pytest.skip("api-server рядом нет")
    source = models.read_text(encoding="utf-8")

    def api_limit(field: str) -> int:
        match = re.search(rf"^\s+{field}: .*?max_length=(\d+)", source, re.MULTILINE)
        assert match, field
        return int(match.group(1))

    out = tmp_path / "tmpl.xlsx"
    build_template(out)
    ws = openpyxl.load_workbook(out)[PRODUCTS_SHEET]
    header = {cell.value: cell.column_letter for cell in ws[1]}
    limits = {}
    for dv in ws.data_validations.dataValidation:
        if dv.type != "textLength":
            continue
        for rng in str(dv.sqref).split():
            limits[rng[0] if rng[1].isdigit() else rng[:2]] = int(dv.formula1)

    expected = {
        "Название": api_limit("name"),
        "Артикул": api_limit("sku"),
        "Артикул модели": api_limit("group_key"),
        "Бренд": api_limit("brand"),
        "О товаре": api_limit("about_product"),
        "Комплектация": api_limit("equipment"),
        "Гарантия": api_limit("warranty"),
        "Дополнительная информация": api_limit("extra_info"),
    }
    assert {name: limits.get(header[name]) for name in expected} == expected
