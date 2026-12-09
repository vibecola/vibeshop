from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from catalog_importer.importers.common.category_path import slash_path_to_raw
from catalog_importer.importers.xlsx.product_row import (
    Characteristic,
    ImportValidationError,
    IssueCode,
    ParseIssue,
    ProductRow,
)
from catalog_importer.importers.xlsx.v1.common import (
    parse_decimal,
    parse_optional_decimal,
    parse_optional_str,
    parse_required_str,
    parse_yesno,
)

_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS = {"main": _MAIN_NS}

_PRODUCTS_SHEET = "Товары"
_CHARS_SHEET = "Характеристики"

_PHOTO_HEADERS: tuple[str, ...] = tuple(f"Фото {i}" for i in range(1, 9))

_REQUIRED_PRODUCT_HEADERS = ("Артикул", "Название", "Цена")
_REQUIRED_CHARS_HEADERS = ("Артикул товара", "Характеристика", "Значение")


@dataclass(frozen=True, slots=True)
class _SheetRows:
    title: str
    rows: tuple[tuple[int, dict[int, str]], ...]


@dataclass(frozen=True, slots=True)
class _CharRow:
    sku: str
    name: str
    value: str
    is_axis: bool


def parse_legacy_xlsx(path: str | Path) -> tuple[list[ProductRow], list[ParseIssue]]:
    file_path = Path(path)
    if file_path.suffix.lower() != ".xlsx":
        suffix = file_path.suffix or "<none>"
        raise ImportValidationError(f"Шаблон BuildShop принимает только .xlsx, получено {suffix}")

    sheets = _read_xlsx(file_path)

    if _PRODUCTS_SHEET not in sheets:
        raise ImportValidationError(f"Лист «{_PRODUCTS_SHEET}» не найден.")
    if _CHARS_SHEET not in sheets:
        raise ImportValidationError(f"Лист «{_CHARS_SHEET}» не найден.")

    chars_by_sku = _parse_chars_sheet(sheets[_CHARS_SHEET])
    return _parse_products_sheet(sheets[_PRODUCTS_SHEET], chars_by_sku)


# ---------------------------------------------------------------------------
# Чтение сырых данных из XLSX-архива
# ---------------------------------------------------------------------------


def _read_xlsx(path: Path) -> dict[str, _SheetRows]:
    try:
        with ZipFile(path) as archive:
            shared_strings = _read_shared_strings(archive)
            sheet_targets = _read_sheet_targets(archive)
            return {
                title: _SheetRows(
                    title=title,
                    rows=tuple(_read_sheet_rows(archive, target, shared_strings)),
                )
                for title, target in sheet_targets.items()
            }
    except BadZipFile as exc:
        raise ImportValidationError("Файл не является корректным .xlsx архивом.") from exc
    except KeyError as exc:
        raise ImportValidationError(f"Некорректная структура .xlsx: {exc}") from exc
    except ET.ParseError as exc:
        raise ImportValidationError(f"Некорректный XML внутри .xlsx: {exc}") from exc


def _read_shared_strings(archive: ZipFile) -> tuple[str, ...]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return ()
    root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    return tuple(
        "".join(t.text or "" for t in si.findall(".//main:t", _NS))
        for si in root.findall("main:si", _NS)
    )


def _read_sheet_targets(archive: ZipFile) -> dict[str, str]:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    targets_by_id = {rel.attrib["Id"]: _resolve_xl_target(rel.attrib["Target"]) for rel in rels}
    result: dict[str, str] = {}
    for sheet in workbook.findall("main:sheets/main:sheet", _NS):
        rel_id = sheet.attrib[f"{{{_REL_NS}}}id"]
        result[sheet.attrib["name"]] = targets_by_id[rel_id]
    return result


def _resolve_xl_target(target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    if target.startswith("xl/"):
        return target
    return f"xl/{target}"


def _read_sheet_rows(
    archive: ZipFile,
    target: str,
    shared_strings: tuple[str, ...],
) -> list[tuple[int, dict[int, str]]]:
    root = ET.fromstring(archive.read(target))
    rows: list[tuple[int, dict[int, str]]] = []
    for row in root.findall(".//main:sheetData/main:row", _NS):
        values: dict[int, str] = {}
        for cell in row.findall("main:c", _NS):
            idx = _column_index(cell.attrib.get("r", ""))
            if idx is None:
                continue
            value = _cell_value(cell, shared_strings).strip()
            if value:
                values[idx] = value
        rows.append((int(row.attrib.get("r", "0")), values))
    return rows


def _column_index(cell_ref: str) -> int | None:
    match = re.match(r"([A-Z]+)", cell_ref)
    if match is None:
        return None
    result = 0
    for char in match.group(1):
        result = result * 26 + ord(char) - ord("A") + 1
    return result - 1


def _cell_value(cell: ET.Element, shared_strings: tuple[str, ...]) -> str:
    cell_type = cell.attrib.get("t")
    if cell_type == "s":
        raw = cell.find("main:v", _NS)
        if raw is None or raw.text is None:
            return ""
        return shared_strings[int(raw.text)]
    if cell_type == "inlineStr":
        is_elem = cell.find("main:is", _NS)
        if is_elem is None:
            return ""
        return "".join(t.text or "" for t in is_elem.findall(".//main:t", _NS))
    raw = cell.find("main:v", _NS)
    return "" if raw is None or raw.text is None else str(raw.text)


# ---------------------------------------------------------------------------
# Парсинг листа «Характеристики»
# ---------------------------------------------------------------------------


def _parse_chars_sheet(sheet: _SheetRows) -> dict[str, list[_CharRow]]:
    if not sheet.rows:
        return {}

    _, raw_header = sheet.rows[0]
    headers = _make_header_map(raw_header)

    missing = [h for h in _REQUIRED_CHARS_HEADERS if h not in headers]
    if missing:
        raise ImportValidationError(
            "В листе «Характеристики» отсутствуют обязательные колонки: " + ", ".join(missing)
        )

    result: dict[str, list[_CharRow]] = defaultdict(list)
    for row_number, raw in sheet.rows[1:]:
        if not any(raw.values()):
            continue

        sku = parse_optional_str(_get(raw, headers, "Артикул товара"))
        name = parse_optional_str(_get(raw, headers, "Характеристика"))
        value = parse_optional_str(_get(raw, headers, "Значение"))
        axis_raw = parse_optional_str(_get(raw, headers, "Ось вариации"))

        if not sku or not name or not value:
            continue

        try:
            is_axis = bool(parse_yesno(axis_raw))
        except ValueError:
            is_axis = False

        result[sku].append(_CharRow(sku=sku, name=name, value=value, is_axis=is_axis))

    return dict(result)


# ---------------------------------------------------------------------------
# Парсинг листа «Товары»
# ---------------------------------------------------------------------------


def _parse_products_sheet(
    sheet: _SheetRows,
    chars_by_sku: dict[str, list[_CharRow]],
) -> tuple[list[ProductRow], list[ParseIssue]]:
    if not sheet.rows:
        raise ImportValidationError(f"Лист «{_PRODUCTS_SHEET}» пуст.")

    _, raw_header = sheet.rows[0]
    headers = _make_header_map(raw_header)

    missing = [h for h in _REQUIRED_PRODUCT_HEADERS if h not in headers]
    if missing:
        raise ImportValidationError(
            f"В листе «{_PRODUCTS_SHEET}» отсутствуют обязательные колонки: " + ", ".join(missing)
        )

    rows: list[ProductRow] = []
    errors: list[ParseIssue] = []

    for row_number, raw in sheet.rows[1:]:
        if not any(raw.values()):
            continue

        row, row_errors = _parse_product_row(row_number, raw, headers, chars_by_sku)
        if row_errors:
            # Одна ошибка на строку: виноватое поле не одно, а выход общий.
            errors.append(
                ParseIssue(
                    code=IssueCode.ROW_INVALID,
                    subject=f"Строка {row_number}",
                    text="; ".join(row_errors),
                )
            )
        elif row is not None:
            rows.append(row)

    rows = _apply_group_keys(rows)
    return rows, errors


def _parse_product_row(
    row_number: int,
    raw: dict[int, str],
    headers: dict[str, int],
    chars_by_sku: dict[str, list[_CharRow]],
) -> tuple[ProductRow | None, list[str]]:
    row_errors: list[str] = []

    try:
        sku = parse_required_str(_get(raw, headers, "Артикул"))
    except ValueError:
        row_errors.append("Артикул пуст")
        sku = ""

    try:
        name = parse_required_str(_get(raw, headers, "Название"))
    except ValueError:
        row_errors.append("Название пусто")
        name = ""

    try:
        price = parse_decimal(_get(raw, headers, "Цена"))
    except ValueError as exc:
        row_errors.append(f"Цена: {exc}")
        price = Decimal("0")

    if row_errors:
        return None, row_errors

    try:
        old_price = parse_optional_decimal(
            _get(raw, headers, "Старая цена"), field_name="Старая цена"
        )
    except ValueError as exc:
        old_price = None
        row_errors.append(str(exc))

    quantity = _parse_quantity(raw, headers, row_errors)

    try:
        is_custom_raw = parse_optional_str(_get(raw, headers, "На заказ"))
        is_custom = bool(parse_yesno(is_custom_raw)) if is_custom_raw else False
    except ValueError:
        is_custom = False

    characteristics = tuple(
        Characteristic(name=ch.name, value=ch.value, is_axis=ch.is_axis)
        for ch in chars_by_sku.get(sku, [])
    )

    product = ProductRow(
        row_number=row_number,
        sku=sku,
        name=name,
        price=price,
        old_price=old_price,
        quantity=quantity,
        unit=parse_optional_str(_get(raw, headers, "Ед. измерения")),
        group_key=parse_optional_str(_get(raw, headers, "Группа")),
        category_source=slash_path_to_raw(_get(raw, headers, "Категория")),
        brand=parse_optional_str(_get(raw, headers, "Бренд")),
        image_urls=_image_urls(raw, headers),
        about_product=parse_optional_str(_get(raw, headers, "О товаре")),
        equipment=parse_optional_str(_get(raw, headers, "Комплектация")),
        warranty=parse_optional_str(_get(raw, headers, "Гарантия")),
        extra_info=parse_optional_str(_get(raw, headers, "Доп. информация")),
        description=parse_optional_str(_get(raw, headers, "Описание")),
        is_custom=is_custom,
        is_published=True,
        characteristics=characteristics,
    )
    return product, row_errors


def _parse_quantity(
    raw: dict[int, str],
    headers: dict[str, int],
    row_errors: list[str],
) -> Decimal | None:
    qty_raw = _get(raw, headers, "Количество")
    if qty_raw is not None:
        try:
            return parse_optional_decimal(qty_raw, field_name="Количество")
        except ValueError as exc:
            row_errors.append(str(exc))
            return None

    in_stock_raw = parse_optional_str(_get(raw, headers, "В наличии"))
    if in_stock_raw is not None:
        try:
            in_stock = parse_yesno(in_stock_raw)
            if in_stock is False:
                return Decimal("0")
        except ValueError:
            pass

    return None


def _image_urls(raw: dict[int, str], headers: dict[str, int]) -> tuple[str, ...]:
    return tuple(
        url
        for header in _PHOTO_HEADERS
        if (url := parse_optional_str(_get(raw, headers, header))) is not None
    )


# ---------------------------------------------------------------------------
# Постобработка: group_key зачищается для одиночных товаров
# ---------------------------------------------------------------------------


def _apply_group_keys(rows: list[ProductRow]) -> list[ProductRow]:
    group_counts = Counter(row.group_key for row in rows if row.group_key is not None)
    return [
        row
        if (row.group_key is None or group_counts[row.group_key] > 1)
        else replace(row, group_key=None)
        for row in rows
    ]


# ---------------------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------------------


def _make_header_map(raw: dict[int, str]) -> dict[str, int]:
    result: dict[str, int] = {}
    for idx, value in raw.items():
        header = value.strip()
        if header:
            result.setdefault(header, idx)
    return result


def _get(raw: dict[int, str], headers: dict[str, int], header: str) -> str | None:
    idx = headers.get(header)
    if idx is None:
        return None
    return raw.get(idx)
