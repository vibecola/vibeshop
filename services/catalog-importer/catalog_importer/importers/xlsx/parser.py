from pathlib import Path

from openpyxl import load_workbook

from catalog_importer.importers.xlsx import meta, v1
from catalog_importer.importers.xlsx.product_row import (
    ImportValidationError,
    ParseIssue,
    ProductRow,
)

_VERSION_DISPATCH = {1: v1.parse}


def parse_xlsx(path: str | Path) -> tuple[list[ProductRow], list[ParseIssue]]:
    """Парсит XLSX-файл шаблона BuildShop.

    Открывает книгу, определяет версию через meta.read_version(),
    диспатчит на соответствующий версионный обработчик и возвращает
    (rows, errors). Книга закрывается в блоке finally.

    Args:
        path: путь к XLSX-файлу (str или Path).

    Returns:
        Кортеж (list[ProductRow], list[ParseIssue]), где второй элемент —
        список ошибок строк данных, каждая с кодом причины.

    Raises:
        ImportValidationError: при структурных проблемах файла
            (отсутствие листа, неизвестная версия и т.п.).
    """
    wb = load_workbook(filename=str(path), read_only=True, data_only=True)
    try:
        version = meta.read_version(wb)
        handler = _VERSION_DISPATCH.get(version)
        if handler is None:
            raise ImportValidationError(
                f"Нет обработчика для версии {version}."
            )
        return handler(wb)
    finally:
        wb.close()
