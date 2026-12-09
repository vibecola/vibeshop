from __future__ import annotations

import json
import sys
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

import openpyxl

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from catalog_importer.importers.xlsx import (  # noqa: E402
    ImportValidationError,
    build_template,
    parse_xlsx,
)
from catalog_importer.importers.xlsx.meta import INSTRUCTION_SHEET  # noqa: E402
from catalog_importer.importers.xlsx.v1.common import SYSTEM_HEADERS  # noqa: E402
from catalog_importer.importers.xlsx.v1.products_sheet import (  # noqa: E402
    PRODUCTS_SHEET,
)

OUT_DIR = PROJECT_ROOT / "var" / "xlsx-parser-samples"


def _json_default(value: object) -> str:
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _set(ws, row_idx: int, header: str, value: object) -> None:
    col = SYSTEM_HEADERS.index(header) + 1
    ws.cell(row=row_idx, column=col, value=value)


def _fill_row(ws, row_idx: int, values: dict[str, object]) -> None:
    for header, value in values.items():
        _set(ws, row_idx, header, value)


def _create_template(path: Path):
    build_template(path)
    wb = openpyxl.load_workbook(path)
    return wb, wb[PRODUCTS_SHEET]


def _save(wb, path: Path) -> Path:
    wb.save(path)
    wb.close()
    return path


def sample_full_import() -> Path:
    path = OUT_DIR / "01_full_import.xlsx"
    wb, ws = _create_template(path)
    char_start = len(SYSTEM_HEADERS) + 1
    ws.cell(row=1, column=char_start, value="Цвет*")
    ws.cell(row=1, column=char_start + 1, value="Размер*")
    ws.cell(row=1, column=char_start + 2, value="Материал!")

    rows = [
        (
            {
                "Артикул": "SOFA-LUNA-GREY-M",
                "Артикул модели": "SOFA-LUNA",
                "Название": "Диван Луна серый M",
                "Категория": "Мебель / Диваны",
                "Бренд": "Lazzoni",
                "Цена": "45000,50",
                "Старая цена": "52000",
                "Остаток": 3,
                "Ед. измерения": "шт",
                "Фото 1": "https://example.com/sofa-grey-main.jpg",
                "Фото 2": "https://example.com/sofa-grey-side.jpg",
                "Товар на заказ": "нет",
                "Опубликовать": "да",
                "О товаре": "Мягкий диван для гостиной.",
                "Комплектация": "Диван, 2 подушки",
                "Гарантия": "18 месяцев",
                "Дополнительная информация": "Ткань легко чистится.",
                "Описание": "Подробное описание дивана.",
            },
            ("Серый", "M", "Велюр"),
        ),
        (
            {
                "Артикул": "SOFA-LUNA-BLUE-L",
                "Артикул модели": "SOFA-LUNA",
                "Название": "Диван Луна синий L",
                "Категория": "Мебель / Диваны",
                "Бренд": "Lazzoni",
                "Цена": 47000,
                "Остаток": 0,
                "Ед. измерения": "шт",
                "Фото 1": "https://example.com/sofa-blue-main.jpg",
                "Товар на заказ": "да",
                "Опубликовать": "нет",
            },
            ("Синий", "L", "Велюр"),
        ),
        (
            {
                "Артикул": "LAMP-A19",
                "Название": "Лампа A19 9W",
                "Категория": "Свет / Лампы",
                "Бренд": "Philips",
                "Цена": 250,
                "Остаток": "",
                "Опубликовать": "да",
            },
            (None, None, None),
        ),
    ]

    for row_idx, (values, chars) in enumerate(rows, start=2):
        _fill_row(ws, row_idx, values)
        for offset, value in enumerate(chars):
            ws.cell(row=row_idx, column=char_start + offset, value=value)

    return _save(wb, path)


def sample_auto_axis() -> Path:
    path = OUT_DIR / "02_auto_axis.xlsx"
    wb, ws = _create_template(path)
    char_start = len(SYSTEM_HEADERS) + 1
    ws.cell(row=1, column=char_start, value="Цвет")
    ws.cell(row=1, column=char_start + 1, value="Вес")
    ws.cell(row=1, column=char_start + 2, value="Материал")

    rows = [
        ("BOX-RED-S", "Коробка красная", "Красный", "1 кг", "Картон"),
        ("BOX-BLUE-M", "Коробка синяя", "Синий", "1.4 кг", "Картон"),
    ]
    for row_idx, (sku, name, color, weight, material) in enumerate(rows, start=2):
        _fill_row(
            ws,
            row_idx,
            {
                "Артикул": sku,
                "Артикул модели": "BOX",
                "Название": name,
                "Цена": 100,
            },
        )
        ws.cell(row=row_idx, column=char_start, value=color)
        ws.cell(row=row_idx, column=char_start + 1, value=weight)
        ws.cell(row=row_idx, column=char_start + 2, value=material)

    return _save(wb, path)


def sample_axis_symbols() -> Path:
    path = OUT_DIR / "03_axis_symbols.xlsx"
    wb, ws = _create_template(path)
    char_start = len(SYSTEM_HEADERS) + 1
    ws.cell(row=1, column=char_start, value="Материал*")
    ws.cell(row=1, column=char_start + 1, value="Размер!")
    ws.cell(row=1, column=char_start + 2, value="Вес!")

    rows = [
        ("CHAIR-OAK-S", "Стул дуб S", "Дуб", "S", "4 кг"),
        ("CHAIR-OAK-M", "Стул дуб M", "Дуб", "M", "4.5 кг"),
    ]
    for row_idx, (sku, name, material, size, weight) in enumerate(rows, start=2):
        _fill_row(
            ws,
            row_idx,
            {
                "Артикул": sku,
                "Артикул модели": "CHAIR-OAK",
                "Название": name,
                "Цена": 5000,
            },
        )
        ws.cell(row=row_idx, column=char_start, value=material)
        ws.cell(row=row_idx, column=char_start + 1, value=size)
        ws.cell(row=row_idx, column=char_start + 2, value=weight)

    return _save(wb, path)


def broken_invalid_rows() -> Path:
    path = OUT_DIR / "04_broken_invalid_rows.xlsx"
    wb, ws = _create_template(path)
    _fill_row(ws, 2, {"Артикул": "OK-1", "Название": "Валидный товар", "Цена": 100})
    _fill_row(ws, 3, {"Артикул": "BAD-PRICE", "Название": "Плохая цена", "Цена": "abc"})
    _fill_row(
        ws, 4, {"Артикул": "BAD-STOCK", "Название": "Минус остаток", "Цена": 100, "Остаток": -1}
    )
    _fill_row(ws, 5, {"Артикул": "OK-1", "Название": "Дубль", "Цена": 200})
    _fill_row(ws, 6, {"Название": "Без артикула", "Цена": 300})
    _fill_row(
        ws,
        7,
        {
            "Артикул": "BAD-YESNO",
            "Название": "Плохой да/нет",
            "Цена": 100,
            "Товар на заказ": "может быть",
        },
    )
    return _save(wb, path)


def broken_duplicate_headers() -> Path:
    path = OUT_DIR / "05_broken_duplicate_headers.xlsx"
    wb, ws = _create_template(path)
    ws.cell(row=1, column=SYSTEM_HEADERS.index("Цена") + 1, value="Артикул")
    return _save(wb, path)


def broken_missing_version() -> Path:
    path = OUT_DIR / "06_broken_missing_version.xlsx"
    wb, ws = _create_template(path)
    wb.remove(wb[INSTRUCTION_SHEET])
    return _save(wb, path)


def broken_duplicate_characteristic_after_marker() -> Path:
    path = OUT_DIR / "07_broken_duplicate_characteristic_marker.xlsx"
    wb, ws = _create_template(path)
    char_start = len(SYSTEM_HEADERS) + 1
    ws.cell(row=1, column=char_start, value="Цвет")
    ws.cell(row=1, column=char_start + 1, value="Цвет*")
    _fill_row(ws, 2, {"Артикул": "A-1", "Название": "Товар", "Цена": 100})
    ws.cell(row=2, column=char_start, value="Красный")
    ws.cell(row=2, column=char_start + 1, value="Синий")
    return _save(wb, path)


def generate() -> list[Path]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    return [
        sample_full_import(),
        sample_auto_axis(),
        sample_axis_symbols(),
        broken_invalid_rows(),
        broken_duplicate_headers(),
        broken_missing_version(),
        broken_duplicate_characteristic_after_marker(),
    ]


def main() -> int:
    payload = []
    for path in generate():
        item = {"file": str(path.relative_to(PROJECT_ROOT))}
        try:
            rows, errors = parse_xlsx(path)
        except ImportValidationError as exc:
            item["structural_error"] = str(exc)
        else:
            item["rows_count"] = len(rows)
            item["errors"] = errors
            item["rows"] = [asdict(row) for row in rows]
        payload.append(item)

    print(json.dumps(payload, ensure_ascii=False, indent=2, default=_json_default))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
