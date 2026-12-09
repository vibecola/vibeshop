"""Коды причин у парсера старого шаблона BuildShop (NEC-548).

Собственных тестов у `legacy` до сих пор не было. Здесь ровно тот минимум,
который держит контракт ошибок: строка отдаётся с кодом, а не голым текстом.
"""

from pathlib import Path

from openpyxl import Workbook

from catalog_importer.importers.legacy import parse_legacy_xlsx


def _write_legacy(path: Path, product_rows: list[list[object]]) -> Path:
    wb = Workbook()
    products = wb.active
    products.title = "Товары"
    products.append(["Артикул", "Название", "Цена"])
    for row in product_rows:
        products.append(row)

    chars = wb.create_sheet("Характеристики")
    chars.append(["Артикул товара", "Характеристика", "Значение"])

    wb.save(path)
    return path


def test_valid_row_parses_without_errors(tmp_path: Path) -> None:
    path = _write_legacy(tmp_path / "legacy.xlsx", [["A-1", "Стул", "100"]])
    rows, errors = parse_legacy_xlsx(path)
    assert [row.sku for row in rows] == ["A-1"]
    assert errors == []


def test_row_with_problems_is_coded_row_invalid(tmp_path: Path) -> None:
    """Шаблон склеивает все беды строки в одну ошибку, виноватое поле не одно."""
    path = _write_legacy(tmp_path / "legacy.xlsx", [["", "", "abc"]])
    rows, [issue] = parse_legacy_xlsx(path)
    assert rows == []
    assert issue.code == "row_invalid"
    assert issue.subject == "Строка 2"
    assert "Артикул пуст" in str(issue)
