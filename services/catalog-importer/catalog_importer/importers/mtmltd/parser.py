from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from catalog_importer.importers.xlsx.product_row import (
    Characteristic,
    ImportValidationError,
    IssueCode,
    ParseIssue,
    ProductRow,
)

_ENCODING = "cp1251"
_ACCEPTED_SUFFIX = ".txt"
_CATEGORY_SOURCE = "Керамическая плитка"
_PRODUCT_FIELDS = 16

_SECTION_MANUFACTURERS = "##Справочник производителей"
_SECTION_COUNTRIES = "##Справочник стран"
_SECTION_PURPOSES = "##Справочник назначений"
_SECTION_STYLES = "##Справочник стилей"
_SECTION_COLORS = "##Справочник цветовая гамма"
_SECTION_SURFACES = "##Справочник структура поверхности"
_SECTION_SIZES = "##Справочник размеров"
_SECTION_PRODUCTS = "##Элемент коллекции"
_SECTION_COLLECTIONS = "##Коллекция"


@dataclass(frozen=True, slots=True)
class _Collection:
    name: str
    manufacturer_id: str
    country_code: str


@dataclass(frozen=True, slots=True)
class _Dictionaries:
    manufacturers: dict[str, str]
    countries: dict[str, str]
    purposes: dict[str, str]
    styles: dict[str, str]
    colors: dict[str, str]
    surfaces: dict[str, str]
    sizes: dict[str, str]
    collections: dict[str, _Collection]


def parse_mtmltd_txt(path: str | Path) -> tuple[list[ProductRow], list[ParseIssue]]:
    file_path = _validated_path(path)
    text = _read_text(file_path)
    sections = _read_sections(text)
    dictionaries = _build_dictionaries(sections)
    product_lines = sections.get(_SECTION_PRODUCTS, [])

    rows: list[ProductRow] = []
    errors: list[ParseIssue] = []
    for row_number, line in enumerate(product_lines, start=1):
        product, row_errors = _parse_product_line(
            line, row_number=row_number, dictionaries=dictionaries
        )
        errors.extend(row_errors)
        if product is not None:
            rows.append(product)
    return rows, errors


def read_product_collection_ids(path: str | Path) -> dict[str, str]:
    """sku -> collection_id, для скрипта подбора фото (без резолва справочников)."""
    file_path = _validated_path(path)
    text = _read_text(file_path)
    product_lines = _read_sections(text).get(_SECTION_PRODUCTS, [])

    result: dict[str, str] = {}
    for line in product_lines:
        fields = line.split(",")
        if len(fields) != _PRODUCT_FIELDS:
            continue
        sku = fields[0].strip()
        collection_id = fields[2].strip()
        if sku and collection_id:
            result[sku] = collection_id
    return result


def _validated_path(path: str | Path) -> Path:
    file_path = Path(path)
    if file_path.suffix.lower() != _ACCEPTED_SUFFIX:
        suffix = file_path.suffix or "<none>"
        raise ImportValidationError(f"mtmltd принимает только .txt, получено {suffix}")
    return file_path


def _read_text(file_path: Path) -> str:
    try:
        return file_path.read_bytes().decode(_ENCODING)
    except UnicodeDecodeError as exc:
        raise ImportValidationError(
            f"mtmltd: не удалось декодировать файл как {_ENCODING}: {exc}"
        ) from exc


def _read_sections(text: str) -> dict[str, list[str]]:
    """Группирует строки файла по заголовкам `##...`.

    Заголовок, не входящий в известный набор (например
    `##Справочник тематик`), всё равно переключает текущую секцию — иначе его
    строки ошибочно попали бы в предыдущую секцию.
    """
    sections: dict[str, list[str]] = {}
    current_header: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("##"):
            current_header = line
            sections.setdefault(current_header, [])
            continue
        if current_header is not None:
            sections[current_header].append(raw_line)
    return sections


def _build_dictionaries(sections: dict[str, list[str]]) -> _Dictionaries:
    return _Dictionaries(
        manufacturers=_parse_id_name_dict(sections.get(_SECTION_MANUFACTURERS, [])),
        countries=_parse_id_name_dict(sections.get(_SECTION_COUNTRIES, [])),
        purposes=_parse_id_name_dict(sections.get(_SECTION_PURPOSES, [])),
        styles=_parse_id_name_dict(sections.get(_SECTION_STYLES, [])),
        colors=_parse_id_name_dict(sections.get(_SECTION_COLORS, [])),
        surfaces=_parse_id_name_dict(sections.get(_SECTION_SURFACES, [])),
        sizes=_parse_id_name_dict(sections.get(_SECTION_SIZES, [])),
        collections=_parse_collections(sections.get(_SECTION_COLLECTIONS, [])),
    )


def _parse_id_name_dict(lines: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in lines:
        parts = line.split(",", 1)
        key = parts[0].strip()
        if not key:
            continue
        result[key] = parts[1].strip() if len(parts) > 1 else ""
    return result


def _parse_collections(lines: list[str]) -> dict[str, _Collection]:
    result: dict[str, _Collection] = {}
    for line in lines:
        parts = line.split(",")
        if len(parts) < 4:
            continue
        collection_id = parts[0].strip()
        if not collection_id:
            continue
        result[collection_id] = _Collection(
            name=parts[1].strip(),
            manufacturer_id=parts[2].strip(),
            country_code=parts[3].strip(),
        )
    return result


def _split_ids(raw: str) -> list[str]:
    return [part.strip() for part in raw.split(";")]


def _resolve_soft(ids: list[str], dictionary: dict[str, str]) -> str | None:
    """Резолвит каждый id через справочник; невалидные/пустые id пропускаются.

    Несколько найденных значений соединяются через `/`, в порядке встречи id.
    """
    values = [name for id_ in ids if id_ and (name := dictionary.get(id_))]
    return "/".join(values) if values else None


def _purpose_style_values(
    raw: str, purposes: dict[str, str], styles: dict[str, str]
) -> tuple[str | None, str | None]:
    ids = _split_ids(raw)
    while len(ids) < 5:
        ids.append("")
    purpose_value = _resolve_soft(ids[:5], purposes)
    # Позиция 3 (4-й id, "предпоследний" из 5) в стиль не идёт.
    style_ids = [ids[0], ids[1], ids[2], ids[4]]
    style_value = _resolve_soft(style_ids, styles)
    return purpose_value, style_value


def _parse_money(raw: str) -> Decimal | None:
    text = raw.strip().replace(",", ".")
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _resolve_price(old_raw: str, new_raw: str) -> tuple[Decimal, Decimal | None]:
    old_price = _parse_money(old_raw)
    new_price = _parse_money(new_raw)
    if new_price is not None and new_price > 0:
        if old_price is not None and old_price > 0 and old_price != new_price:
            return new_price, old_price
        return new_price, None
    return old_price or Decimal("0"), None


def _parse_quantity(raw: str) -> Decimal:
    return _parse_money(raw) or Decimal("0")


def _parse_product_line(
    line: str,
    *,
    row_number: int,
    dictionaries: _Dictionaries,
) -> tuple[ProductRow | None, list[ParseIssue]]:
    fields = line.split(",")
    if len(fields) != _PRODUCT_FIELDS:
        return None, [
            ParseIssue(
                code=IssueCode.ROW_INVALID,
                subject=f"Строка {row_number}",
                text=f"ожидалось {_PRODUCT_FIELDS} полей, получено {len(fields)}",
            )
        ]

    (
        raw_id,
        raw_name,
        raw_collection_id,
        raw_purpose_style,
        raw_colors,
        raw_surfaces,
        raw_size,
        raw_old_price,
        _raw_unit_old,
        raw_new_price,
        raw_unit,
        _raw_flag,
        raw_qty_main,
        _raw_unused,
        raw_qty_krasnodar,
        _raw_image_url,
    ) = fields

    sku = raw_id.strip()
    name = raw_name.strip()
    if not sku or not name:
        return None, [
            ParseIssue(
                code=IssueCode.ROW_INVALID,
                subject=f"Строка {row_number}",
                text="пустой id или название",
            )
        ]

    errors: list[ParseIssue] = []
    collection_id = raw_collection_id.strip()
    collection = dictionaries.collections.get(collection_id)
    if collection is None:
        errors.append(
            ParseIssue(
                code=IssueCode.REFERENCE_MISSING,
                subject=f"Строка {row_number} (id {sku})",
                text=f"коллекция {collection_id!r} не найдена в справочнике",
            )
        )

    purpose_value, style_value = _purpose_style_values(
        raw_purpose_style, dictionaries.purposes, dictionaries.styles
    )
    color_value = _resolve_soft(_split_ids(raw_colors), dictionaries.colors)
    surface_value = _resolve_soft(_split_ids(raw_surfaces), dictionaries.surfaces)
    size_value = dictionaries.sizes.get(raw_size.strip()) or None

    price, old_price = _resolve_price(raw_old_price, raw_new_price)
    quantity = _parse_quantity(raw_qty_main) + _parse_quantity(raw_qty_krasnodar)
    unit = raw_unit.strip() or None

    brand: str | None = None
    characteristics: list[Characteristic] = []
    if collection is not None:
        if collection.name:
            characteristics.append(Characteristic(name="Коллекция", value=collection.name))
        brand = dictionaries.manufacturers.get(collection.manufacturer_id) or None
        if brand:
            characteristics.append(Characteristic(name="Производитель", value=brand))
        country_value = dictionaries.countries.get(collection.country_code) or None
        if country_value:
            characteristics.append(Characteristic(name="Страна производства", value=country_value))

    if purpose_value:
        characteristics.append(Characteristic(name="Назначение", value=purpose_value))
    if style_value:
        characteristics.append(Characteristic(name="Стиль", value=style_value))
    if color_value:
        characteristics.append(Characteristic(name="Цвет", value=color_value))
    if surface_value:
        characteristics.append(Characteristic(name="Структура поверхности", value=surface_value))
    if size_value:
        characteristics.append(Characteristic(name="Размер", value=size_value))

    product = ProductRow(
        row_number=row_number,
        sku=sku,
        name=name,
        price=price,
        old_price=old_price,
        quantity=quantity,
        unit=unit,
        group_key=collection_id,
        category_source=_CATEGORY_SOURCE,
        brand=brand,
        image_urls=(),
        about_product=None,
        equipment=None,
        warranty=None,
        extra_info=None,
        description=None,
        is_custom=False,
        is_published=True,
        characteristics=tuple(characteristics),
    )
    return product, errors
