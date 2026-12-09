import math

from openpyxl import Workbook

from catalog_importer.importers.xlsx.product_row import ImportValidationError

SUPPORTED_VERSIONS: frozenset[int] = frozenset({1})

INSTRUCTION_SHEET = "Инструкция"
VERSION_ANCHOR = "Версия шаблона:"


def read_version(wb: Workbook) -> int:
    if INSTRUCTION_SHEET not in wb.sheetnames:
        raise ImportValidationError(
            f"Лист «{INSTRUCTION_SHEET}» не найден. "
            "Файл не похож на официальный шаблон."
        )
    ws = wb[INSTRUCTION_SHEET]

    for row in ws.iter_rows(values_only=True):
        for idx, cell in enumerate(row):
            if isinstance(cell, str) and cell.strip() == VERSION_ANCHOR:
                if idx + 1 >= len(row):
                    raise ImportValidationError(
                        "Версия шаблона не указана рядом с якорем."
                    )
                raw = row[idx + 1]
                # Google Таблицы выгружают числа дробной записью (`<v>2.0</v>`),
                # и openpyxl читает их как float, хотя на экране видно «2».
                if isinstance(raw, float) and math.isfinite(raw):
                    raw = int(raw)
                if not isinstance(raw, int) or isinstance(raw, bool):
                    raise ImportValidationError(
                        f"Версия шаблона должна быть целым числом, получено: {raw!r}"
                    )
                if raw not in SUPPORTED_VERSIONS:
                    raise ImportValidationError(
                        f"Версия шаблона {raw} не поддерживается. "
                        f"Поддерживаются: {sorted(SUPPORTED_VERSIONS)}."
                    )
                return raw

    raise ImportValidationError(
        "Якорь «Версия шаблона:» не найден на листе «Инструкция». "
        "Файл не похож на официальный шаблон."
    )
