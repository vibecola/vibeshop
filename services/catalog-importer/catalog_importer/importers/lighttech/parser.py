from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from catalog_importer.importers.common.category_path import slash_path_to_raw
from catalog_importer.importers.common.html import html_to_text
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
)


class LightTechFileType(StrEnum):
    ELEKTROSTANDARD = "elektrostandard"
    EUROSVET = "eurosvet"


_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS = {"main": _MAIN_NS}

_SHEET_NAME = "Sheetname"

_ELEKTROSTANDARD_SIGNATURE = frozenset(
    {
        "Код номенклатуры",
        "Артикул",
        "Наименование",
        "Полное наименование",
        "Цена",
        "Кратность отгрузки",
        "SEO название для сайта",
        "Цена, руб.",
        "Изображение 12",
    }
)
_EUROSVET_SIGNATURE = frozenset(
    {
        "Код номенклатуры",
        "Артикул",
        "Наименование",
        "Полное наименование",
        "Цена",
        "Url",
        "Торговая марка",
        "SEO название для сайта",
    }
)

_REQUIRED_HEADERS = ("Артикул", "SEO название для сайта", "Цена")
_IMAGE_HEADERS = tuple(f"Изображение {i}" for i in range(1, 15))
_FALLBACK_IMAGE_HEADER = "Изображения номенклатуры на сайте"
_NON_CHARACTERISTIC_HEADERS = frozenset(
    {
        "Код номенклатуры",
        "Артикул",
        "Наименование",
        "Полное наименование",
        "Цена",
        "Старая цена",
        "Наличие",
        "Ед. измерения",
        "Кратность отгрузки",
        "РЦ/Цена за рулон",
        "Url",
        "Торговая марка",
        "Категория",
        "Примечание по наличию",
        "Ожидаемая дата поступления",
        "Изображения номенклатуры",
        "Бренд",
        "Штрихкод",
        "SEO название",
        "SEO название для сайта",
        "Описание",
        "Комплектация",
        "Группа",
        "3D модель",
        "Код ТН ВЭД",
        "Гарантийный срок, мес.",
        "Материал изделия",
        "Товары в коллекции",
        "Торговая группа",
        "Тип изделия",
        "Цена, руб.",
        "Цвет изделия",
        "Гарантийный срок до 01.07.2020, мес.",
        _FALLBACK_IMAGE_HEADER,
        *_IMAGE_HEADERS,
    }
)
_AXIS_EXCLUDED_EXACT = frozenset(
    {
        "Код номенклатуры",
        "Артикул",
        "Полное наименование",
        "Цена",
        "Старая цена",
        "Кратность отгрузки",
        "Ед. измерения",
        "РЦ/Цена за рулон",
        "Url",
        "Наличие",
        "Примечание по наличию",
        "Ожидаемая дата поступления",
        "Изображения номенклатуры",
        "Изображения номенклатуры на сайте",
        "Штрихкод",
        "SEO название",
        "SEO название для сайта",
        "Описание",
        "3D модель",
        "Код ТН ВЭД",
        "Гарантийный срок, мес.",
        "Цена, руб.",
    }
)
_AXIS_EXCLUDED_PREFIXES = ("Упаковка:", "Изображение ")
_NON_CHARACTERISTIC_PREFIXES = ("Упаковка:", "Изображение ")
_FILTER_AXIS_MARKERS = ("[для фильтров]", "(для фильтров)")


@dataclass(frozen=True, slots=True)
class _SheetRows:
    title: str
    rows: tuple[tuple[int, dict[int, str]], ...]


@dataclass(frozen=True, slots=True)
class _DraftRow:
    product: ProductRow
    original_sku: str


def parse_lighttech_xlsx(path: str | Path) -> tuple[list[ProductRow], list[ParseIssue]]:
    file_path = Path(path)
    if file_path.suffix.lower() != ".xlsx":
        suffix = file_path.suffix or "<none>"
        raise ImportValidationError(f"ЛайтТех принимает только .xlsx, получено {suffix}")

    sheets = _read_xlsx(file_path)
    headers = _read_header(sheets)
    _detect_from_headers(headers)
    return _parse_lighttech_price_sheet(sheets, headers)


def detect_lighttech_file_type(path: str | Path) -> LightTechFileType:
    sheets = _read_xlsx(Path(path))
    return _detect_from_headers(_read_header(sheets))


def _read_xlsx(path: Path) -> dict[str, _SheetRows]:
    try:
        with ZipFile(path) as archive:
            shared_strings = _read_shared_strings(archive)
            sheet_targets = _read_sheet_targets(archive)
            sheets: dict[str, _SheetRows] = {}
            for title, target in sheet_targets.items():
                rows = tuple(_read_sheet_rows(archive, target, shared_strings))
                sheets[title] = _SheetRows(title=title, rows=rows)
            return sheets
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
    return tuple(_rich_text(si) for si in root.findall("main:si", _NS))


def _read_sheet_targets(archive: ZipFile) -> dict[str, str]:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    targets_by_id = {rel.attrib["Id"]: _resolve_xl_target(rel.attrib["Target"]) for rel in rels}

    targets: dict[str, str] = {}
    for sheet in workbook.findall("main:sheets/main:sheet", _NS):
        rel_id = sheet.attrib[f"{{{_REL_NS}}}id"]
        targets[sheet.attrib["name"]] = targets_by_id[rel_id]
    return targets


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
        return _rich_text(cell.find("main:is", _NS))

    raw = cell.find("main:v", _NS)
    return "" if raw is None or raw.text is None else str(raw.text)


def _rich_text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return "".join(text.text or "" for text in element.findall(".//main:t", _NS))


def _read_header(sheets: dict[str, _SheetRows]) -> tuple[str, ...]:
    sheet = sheets.get(_SHEET_NAME)
    if sheet is None:
        raise ImportValidationError(f"Лист «{_SHEET_NAME}» не найден.")
    if not sheet.rows:
        raise ImportValidationError(f"Лист «{_SHEET_NAME}» не содержит шапки.")

    _, raw_header = sheet.rows[0]
    if not raw_header:
        raise ImportValidationError(f"Лист «{_SHEET_NAME}» не содержит шапки.")
    max_idx = max(raw_header)
    headers = [raw_header.get(idx, "").strip() for idx in range(max_idx + 1)]
    while headers and not headers[-1]:
        headers.pop()
    if not headers:
        raise ImportValidationError(f"Лист «{_SHEET_NAME}» не содержит шапки.")
    return tuple(headers)


def _detect_from_headers(headers: tuple[str, ...]) -> LightTechFileType:
    header_set = set(headers)
    if _ELEKTROSTANDARD_SIGNATURE.issubset(header_set):
        return LightTechFileType.ELEKTROSTANDARD
    if _EUROSVET_SIGNATURE.issubset(header_set) and "Кратность отгрузки" not in header_set:
        return LightTechFileType.EUROSVET
    raise ImportValidationError("Файл не похож на поддерживаемый прайс ЛайтТех.")


def _parse_lighttech_price_sheet(
    sheets: dict[str, _SheetRows],
    headers: tuple[str, ...],
) -> tuple[list[ProductRow], list[ParseIssue]]:
    header_idx = _header_indexes(headers)
    missing = [header for header in _REQUIRED_HEADERS if header not in header_idx]
    if missing:
        raise ImportValidationError(
            "В прайсе ЛайтТех отсутствуют обязательные колонки: " + ", ".join(missing)
        )

    drafts: list[_DraftRow] = []
    errors: list[ParseIssue] = []
    sheet = sheets[_SHEET_NAME]

    for row_number, raw in sheet.rows[1:]:
        if _is_blank(raw):
            continue

        draft, row_errors = _parse_lighttech_row(row_number, raw, headers, header_idx)
        if row_errors:
            # Одна ошибка на строку: виноватое поле не одно, а выход общий.
            errors.append(
                ParseIssue(
                    code=IssueCode.ROW_INVALID,
                    subject=f"Строка {row_number}",
                    text="; ".join(row_errors),
                )
            )
            continue
        if draft is not None:
            drafts.append(draft)

    rows = _apply_sku_grouping(drafts)
    rows = _apply_variation_axes(rows, _filter_axis_names(headers))
    return rows, errors


def _header_indexes(headers: tuple[str, ...]) -> dict[str, int]:
    result: dict[str, int] = {}
    for idx, header in enumerate(headers):
        if not header:
            continue
        result.setdefault(header, idx)
    return result


def _is_blank(raw: dict[int, str]) -> bool:
    return not any(value.strip() for value in raw.values())


def _parse_lighttech_row(
    row_number: int,
    raw: dict[int, str],
    headers: tuple[str, ...],
    header_idx: dict[str, int],
) -> tuple[_DraftRow | None, list[str]]:
    row_errors: list[str] = []

    try:
        original_sku = parse_required_str(_get(raw, header_idx, "Артикул"))
    except ValueError:
        original_sku = ""
        row_errors.append("Артикул пуст")

    try:
        name = parse_required_str(_get(raw, header_idx, "SEO название для сайта"))
    except ValueError:
        name = ""
        row_errors.append("SEO название для сайта пусто")

    try:
        price = parse_decimal(_get(raw, header_idx, "Цена"))
    except ValueError as exc:
        price = Decimal("0")
        row_errors.append(f"Цена: {exc}")

    try:
        old_price = parse_optional_decimal(
            _get(raw, header_idx, "Старая цена"),
            field_name="Старая цена",
        )
    except ValueError as exc:
        old_price = None
        row_errors.append(str(exc))

    try:
        quantity = parse_optional_decimal(
            _get(raw, header_idx, "Наличие"),
            field_name="Наличие",
        )
    except ValueError as exc:
        quantity = None
        row_errors.append(str(exc))

    if row_errors:
        return None, row_errors

    product = ProductRow(
        row_number=row_number,
        sku=original_sku,
        name=name,
        price=price,
        old_price=old_price,
        quantity=quantity,
        unit=parse_optional_str(_get(raw, header_idx, "Ед. измерения")),
        group_key=None,
        category_source=_category_source(raw, header_idx),
        brand=parse_optional_str(_get(raw, header_idx, "Бренд")),
        image_urls=_image_urls(raw, header_idx),
        about_product=None,
        equipment=parse_optional_str(_get(raw, header_idx, "Комплектация")),
        warranty=parse_optional_str(_get(raw, header_idx, "Гарантийный срок, мес.")),
        extra_info=None,
        description=_description(raw, header_idx),
        is_custom=False,
        is_published=True,
        characteristics=_characteristics(raw, headers, header_idx),
    )
    return _DraftRow(product=product, original_sku=original_sku), []


def _get(raw: dict[int, str], header_idx: dict[str, int], header: str) -> str | None:
    idx = header_idx.get(header)
    if idx is None:
        return None
    return raw.get(idx)


def _category_source(raw: dict[int, str], header_idx: dict[str, int]) -> str | None:
    category = parse_optional_str(
        _get(raw, header_idx, "Тип изделия") or _get(raw, header_idx, "Торговая группа")
    )
    if category is None:
        return None
    capitalized = category[:1].upper() + category[1:]
    return slash_path_to_raw(capitalized)


def _description(raw: dict[int, str], header_idx: dict[str, int]) -> str | None:
    description = parse_optional_str(_get(raw, header_idx, "Описание"))
    if description is None:
        return None
    return html_to_text(description)


def _image_urls(raw: dict[int, str], header_idx: dict[str, int]) -> tuple[str, ...]:
    urls = [
        value
        for header in _IMAGE_HEADERS
        if (value := parse_optional_str(_get(raw, header_idx, header))) is not None
    ]
    if urls:
        return tuple(urls)

    fallback = parse_optional_str(_get(raw, header_idx, _FALLBACK_IMAGE_HEADER))
    if fallback is None:
        return ()
    return tuple(part.strip() for part in fallback.split(";") if part.strip())


def _characteristics(
    raw: dict[int, str],
    headers: tuple[str, ...],
    header_idx: dict[str, int],
) -> tuple[Characteristic, ...]:
    characteristics: dict[str, tuple[int, Characteristic]] = {}
    for idx, header in enumerate(headers):
        if not header or _is_non_characteristic(header):
            continue
        value = parse_optional_str(raw.get(idx))
        if value is not None:
            name = _characteristic_name(header)
            priority = 2 if _is_filter_axis_candidate(header) else 1
            existing = characteristics.get(name)
            if existing is None or priority > existing[0]:
                characteristics[name] = (
                    priority,
                    Characteristic(name=name, value=value),
                )
    return tuple(characteristic for _, characteristic in characteristics.values())


def _is_non_characteristic(header: str) -> bool:
    if header in _NON_CHARACTERISTIC_HEADERS:
        return True
    return any(header.startswith(prefix) for prefix in _NON_CHARACTERISTIC_PREFIXES)


def _apply_sku_grouping(drafts: list[_DraftRow]) -> list[ProductRow]:
    counts = Counter(draft.original_sku for draft in drafts)
    seen: defaultdict[str, int] = defaultdict(int)
    rows: list[ProductRow] = []

    for draft in drafts:
        original_sku = draft.original_sku
        if counts[original_sku] <= 1:
            rows.append(draft.product)
            continue

        seen[original_sku] += 1
        rows.append(
            replace(
                draft.product,
                sku=f"{original_sku}/{seen[original_sku]}",
                group_key=original_sku,
            )
        )
    return rows


def _apply_variation_axes(
    rows: list[ProductRow],
    filter_axis_names: set[str],
) -> list[ProductRow]:
    rows_by_group: dict[str, list[ProductRow]] = defaultdict(list)
    for row in rows:
        if row.group_key:
            rows_by_group[row.group_key].append(row)

    axes_by_group: dict[str, set[str]] = {}
    for group_key, group_rows in rows_by_group.items():
        if len(group_rows) < 2:
            continue

        values_by_name: dict[str, set[str]] = defaultdict(set)
        for row in group_rows:
            for characteristic in row.characteristics:
                if characteristic.name not in filter_axis_names:
                    continue
                values_by_name[characteristic.name].add(characteristic.value)

        axes = {name for name, values in values_by_name.items() if len(values) > 1}
        if axes:
            axes_by_group[group_key] = axes

    if not axes_by_group:
        return rows

    updated: list[ProductRow] = []
    for row in rows:
        axes = axes_by_group.get(row.group_key or "", set())
        if not axes:
            updated.append(row)
            continue
        updated.append(
            replace(
                row,
                characteristics=tuple(
                    replace(characteristic, is_axis=characteristic.name in axes)
                    for characteristic in row.characteristics
                ),
            )
        )
    return updated


def _is_axis_excluded(name: str) -> bool:
    if name in _AXIS_EXCLUDED_EXACT:
        return True
    return any(name.startswith(prefix) for prefix in _AXIS_EXCLUDED_PREFIXES)


def _is_filter_axis_candidate(name: str) -> bool:
    if _is_axis_excluded(name):
        return False
    return any(marker in name for marker in _FILTER_AXIS_MARKERS)


def _characteristic_name(header: str) -> str:
    name = header
    for marker in _FILTER_AXIS_MARKERS:
        name = name.replace(f" {marker}", "").replace(marker, "")
    return name.strip()


def _filter_axis_names(headers: tuple[str, ...]) -> set[str]:
    return {
        _characteristic_name(header)
        for header in headers
        if _is_filter_axis_candidate(header) and not _is_non_characteristic(header)
    }
