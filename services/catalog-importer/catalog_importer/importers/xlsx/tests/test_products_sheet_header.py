import openpyxl
import pytest

from catalog_importer.importers.xlsx.product_row import ImportValidationError
from catalog_importer.importers.xlsx.v1.products_sheet import parse


def _ws(build_xlsx, rows):
    path = build_xlsx({"Товары": rows})
    wb = openpyxl.load_workbook(path, data_only=True)
    return wb["Товары"]


def test_parse_raises_when_no_header(build_xlsx):
    ws = _ws(build_xlsx, [[]])
    with pytest.raises(ImportValidationError, match="шапк"):
        parse(ws)


def test_parse_raises_when_required_system_header_missing(build_xlsx):
    # нет «Артикул»
    ws = _ws(build_xlsx, [["Название", "Цена"]])
    with pytest.raises(ImportValidationError, match="Артикул"):
        parse(ws)


def test_parse_raises_when_duplicate_system_header(build_xlsx):
    ws = _ws(build_xlsx, [["Артикул", "Название", "Цена", "Цена"]])
    with pytest.raises(ImportValidationError, match="(?i)дубл"):
        parse(ws)


def test_parse_raises_when_duplicate_characteristic_header(build_xlsx):
    ws = _ws(build_xlsx, [["Артикул", "Название", "Цена", "Цвет", "Цвет"]])
    with pytest.raises(ImportValidationError, match="(?i)дубл"):
        parse(ws)


def test_parse_accepts_minimal_header_no_data(build_xlsx):
    ws = _ws(build_xlsx, [["Артикул", "Название", "Цена"]])
    rows, errors = parse(ws)
    assert rows == []
    assert errors == []


def test_parse_ignores_columns_with_empty_header(build_xlsx):
    # пустая шапка между непустыми → парсер останавливает чтение шапки на пустой
    ws = _ws(
        build_xlsx,
        [
            ["Артикул", "Название", "Цена", None, "Цвет"],
            ["A-1", "Стул", "100", "x", "Красный"],
        ],
    )
    rows, errors = parse(ws)
    assert errors == []
    assert len(rows) == 1
    # «Цвет» после пустой шапки не учитывается
    assert rows[0].characteristics == ()
