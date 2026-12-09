from openpyxl import Workbook

from catalog_importer.importers.xlsx.product_row import (
    ImportValidationError,
    ParseIssue,
    ProductRow,
)
from catalog_importer.importers.xlsx.v1 import products_sheet


def parse(wb: Workbook) -> tuple[list[ProductRow], list[ParseIssue]]:
    """Парсит книгу формата v1.

    Проверяет наличие листа «Товары» и делегирует парсинг
    products_sheet.parse().

    Raises:
        ImportValidationError: если лист «Товары» отсутствует.
    """
    if products_sheet.PRODUCTS_SHEET not in wb.sheetnames:
        raise ImportValidationError(
            f"Лист «{products_sheet.PRODUCTS_SHEET}» не найден."
        )
    return products_sheet.parse(wb[products_sheet.PRODUCTS_SHEET])
