from collections.abc import Iterable
from pathlib import Path
from typing import Any

import openpyxl
import pytest


@pytest.fixture
def build_xlsx(tmp_path: Path):
    """Сборка XLSX из спецификации листов.

    spec = {
        "Товары": [["Артикул", "Название", ...], ["A-1", "Стул", ...]],
        "Инструкция": [["Версия шаблона:", 1]],
    }
    """

    def _build(spec: dict[str, Iterable[Iterable[Any]]], filename: str = "in.xlsx") -> Path:
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        for sheet_name, rows in spec.items():
            ws = wb.create_sheet(sheet_name)
            for r_idx, row in enumerate(rows, start=1):
                for c_idx, val in enumerate(row, start=1):
                    ws.cell(row=r_idx, column=c_idx, value=val)
        path = tmp_path / filename
        wb.save(path)
        return path

    return _build
