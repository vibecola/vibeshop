from dataclasses import replace

from openpyxl.worksheet.worksheet import Worksheet

from catalog_importer.importers.common.category_path import slash_path_to_raw
from catalog_importer.importers.xlsx.product_row import (
    Characteristic,
    ImportValidationError,
    IssueCode,
    ParseIssue,
    ProductRow,
)
from catalog_importer.importers.xlsx.v1.common import (
    PHOTO_HEADER_RE,
    SYSTEM_HEADERS,
    normalize_header,
    parse_category_id,
    parse_decimal,
    parse_optional_decimal,
    parse_optional_str,
    parse_required_str,
    parse_yesno,
)

PRODUCTS_SHEET = "Товары"

REQUIRED_HEADERS: tuple[str, ...] = ("Артикул", "Название", "Цена")
_AUTO_AXIS_EXCLUDED = {
    "артикул",
    "вес",
    "габариты",
    "гарантия",
    "код",
    "масса",
    "страна",
    "штрихкод",
}


def _parse_characteristic_header(header: str) -> tuple[str, bool | None]:
    if header.endswith("*"):
        return header[:-1].strip(), True
    if header.endswith("!"):
        return header[:-1].strip(), False
    return header, None


def _read_header(
    ws: Worksheet,
) -> tuple[dict[str, int], list[tuple[str, int, bool | None]]]:
    """Читает первую строку и возвращает:
      - system_idx: {канонический заголовок -> индекс колонки (0-based)}
      - char_columns: [(имя характеристики, индекс)]

    Останавливает чтение шапки на первой пустой ячейке.
    """
    # Без ws.max_row: в read_only он берётся из `<dimension>`, которого нет в
    # выгрузке Google Таблиц, и там он None. Пустой лист ловит next() ниже.
    raw = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), None)
    if raw is None:
        raise ImportValidationError("Лист «Товары» не содержит шапки.")

    system_idx: dict[str, int] = {}
    char_columns: list[tuple[str, int, bool | None]] = []
    seen_chars: set[str] = set()
    seen_system: set[str] = set()

    for idx, cell in enumerate(raw):
        header = normalize_header(cell)
        if not header:
            break  # пустая шапка завершает чтение
        if header in SYSTEM_HEADERS or PHOTO_HEADER_RE.match(header):
            if header in seen_system:
                raise ImportValidationError(f"Дубль системной колонки «{header}» в шапке.")
            seen_system.add(header)
            system_idx[header] = idx
        else:
            char_name, axis_override = _parse_characteristic_header(header)
            if not char_name:
                raise ImportValidationError("Пустое имя характеристики в шапке.")
            if char_name in seen_chars:
                raise ImportValidationError(f"Дубль колонки-характеристики «{char_name}» в шапке.")
            seen_chars.add(char_name)
            char_columns.append((char_name, idx, axis_override))

    if not system_idx and not char_columns:
        raise ImportValidationError("Лист «Товары» не содержит шапки.")

    missing = [h for h in REQUIRED_HEADERS if h not in system_idx]
    if missing:
        raise ImportValidationError(
            f"В шапке отсутствуют обязательные колонки: {', '.join(missing)}."
        )
    return system_idx, char_columns


def _variation_axes(
    rows: list[ProductRow],
    overrides: dict[str, bool | None],
) -> dict[str, tuple[str, ...]]:
    rows_by_group: dict[str, list[ProductRow]] = {}
    for row in rows:
        if row.group_key:
            rows_by_group.setdefault(row.group_key, []).append(row)

    axes_by_group: dict[str, tuple[str, ...]] = {}
    for group_key, group_rows in rows_by_group.items():
        if len(group_rows) < 2:
            continue

        values_by_name: dict[str, set[str]] = {}
        present_names: set[str] = set()
        for row in group_rows:
            for characteristic in row.characteristics:
                present_names.add(characteristic.name)
                values_by_name.setdefault(characteristic.name, set()).add(characteristic.value)

        axes: list[str] = []
        for name in present_names:
            override = overrides.get(name)
            if override is True:
                axes.append(name)
                continue
            if override is False:
                continue
            if name.lower() in _AUTO_AXIS_EXCLUDED:
                continue
            if len(values_by_name.get(name, set())) > 1:
                axes.append(name)

        if axes:
            axes_by_group[group_key] = tuple(sorted(axes))
    return axes_by_group


def _group_category_conflicts(rows: list[ProductRow]) -> list[ParseIssue]:
    """Варианты одной модели с разными категориями — предупреждение.

    Категория у модели одна на все варианты, и api-server берёт её из первой
    строки. Остальные игнорировались молча: человек менял категорию одному
    варианту в файле выгрузки, импорт отвечал «ок», а товар оставался на месте.
    """
    first: dict[str, ProductRow] = {}
    issues: list[ParseIssue] = []
    for row in rows:
        if not row.group_key:
            continue
        head = first.setdefault(row.group_key, row)
        if (row.category_id, row.category_source) != (head.category_id, head.category_source):
            issues.append(
                ParseIssue(
                    code=IssueCode.VALUE_INVALID,
                    subject=f"Строка {row.row_number}",
                    text=(
                        f"категория отличается от строки {head.row_number} той же модели "
                        f"«{row.group_key}». У модели одна категория на все варианты — "
                        "взята из первой строки"
                    ),
                    sku=row.sku,
                    name=row.name,
                    blocking=False,
                )
            )
    return issues


def _is_blank(values: tuple) -> bool:
    return all(v is None or (isinstance(v, str) and not v.strip()) for v in values)


def _get(values: tuple, idx: int | None):
    if idx is None or idx >= len(values):
        return None
    return values[idx]


def _photo_columns(system_idx: dict[str, int]) -> list[int]:
    """Колонки фото по порядку номера: «Фото 10» после «Фото 9», а не после «Фото 1»."""
    numbered = [
        (int(match.group(1)), idx)
        for header, idx in system_idx.items()
        if (match := PHOTO_HEADER_RE.match(header))
    ]
    return [idx for _, idx in sorted(numbered)]


def parse(ws: Worksheet) -> tuple[list[ProductRow], list[ParseIssue]]:
    system_idx, char_columns = _read_header(ws)
    photo_columns = _photo_columns(system_idx)
    rows: list[ProductRow] = []
    errors: list[ParseIssue] = []
    seen_skus: dict[str, int] = {}  # sku -> row_number первой встречи
    axis_overrides = {name: override for name, _, override in char_columns}

    for row_idx, raw in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if _is_blank(raw):
            continue

        row_errors: list[str] = []

        try:
            sku = parse_required_str(_get(raw, system_idx.get("Артикул")))
        except ValueError:
            sku = None
            row_errors.append("Артикул пуст")

        try:
            name = parse_required_str(_get(raw, system_idx.get("Название")))
        except ValueError:
            name = None
            row_errors.append("Название пусто")

        try:
            price = parse_decimal(_get(raw, system_idx.get("Цена")))
        except ValueError as exc:
            price = None
            row_errors.append(f"Цена: {exc}")

        try:
            old_price = parse_optional_decimal(
                _get(raw, system_idx.get("Старая цена")),
                field_name="Старая цена",
            )
        except ValueError as exc:
            old_price = None
            row_errors.append(str(exc))

        try:
            quantity = parse_optional_decimal(
                _get(raw, system_idx.get("Остаток")),
                field_name="Остаток",
            )
        except ValueError as exc:
            quantity = None
            row_errors.append(str(exc))

        group_key = parse_optional_str(_get(raw, system_idx.get("Артикул модели")))
        category_cell = _get(raw, system_idx.get("Категория"))
        category_source: str | None = None
        category_id: int | None = None
        try:
            category_id = parse_category_id(category_cell)
        except ValueError as exc:
            row_errors.append(f"Категория: {exc}")
        else:
            if category_id is None:
                category_source = slash_path_to_raw(category_cell)
        brand = parse_optional_str(_get(raw, system_idx.get("Бренд")))
        unit = parse_optional_str(_get(raw, system_idx.get("Ед. измерения")))
        image_urls = tuple(
            value
            for idx in photo_columns
            if (value := parse_optional_str(_get(raw, idx))) is not None
        )
        about_product = parse_optional_str(_get(raw, system_idx.get("О товаре")))
        equipment = parse_optional_str(_get(raw, system_idx.get("Комплектация")))
        warranty = parse_optional_str(_get(raw, system_idx.get("Гарантия")))
        extra_info = parse_optional_str(_get(raw, system_idx.get("Дополнительная информация")))
        description = parse_optional_str(_get(raw, system_idx.get("Описание")))

        try:
            is_custom = parse_yesno(_get(raw, system_idx.get("Товар на заказ")))
            if is_custom is None:
                is_custom = False
        except ValueError as exc:
            is_custom = None
            row_errors.append(f"Товар на заказ: {exc}")

        try:
            is_published = parse_yesno(_get(raw, system_idx.get("Опубликовать")))
            if is_published is None:
                is_published = True
        except ValueError as exc:
            is_published = None
            row_errors.append(f"Опубликовать: {exc}")

        characteristics: list[Characteristic] = []
        for char_name, idx, _ in char_columns:
            value = parse_optional_str(_get(raw, idx))
            if value is not None:
                characteristics.append(Characteristic(name=char_name, value=value))

        if row_errors:
            # Одна ошибка на строку: беды перечислены в тексте, но виноватое
            # поле не одно, и выход у них общий — правка строки в файле.
            errors.append(
                ParseIssue(
                    code=IssueCode.ROW_INVALID,
                    subject=f"Строка {row_idx}",
                    text="; ".join(row_errors),
                )
            )
            continue

        if sku in seen_skus:
            errors.append(
                ParseIssue(
                    code=IssueCode.SKU_DUPLICATE,
                    subject=f"Строка {row_idx}",
                    text=(
                        f"дубль Артикула «{sku}» "
                        f"(первое вхождение в строке {seen_skus[sku]})"
                    ),
                )
            )
            continue
        seen_skus[sku] = row_idx

        rows.append(
            ProductRow(
                row_number=row_idx,
                sku=sku,
                name=name,
                price=price,
                old_price=old_price,
                quantity=quantity,
                unit=unit,
                group_key=group_key,
                category_source=category_source,
                brand=brand,
                image_urls=image_urls,
                about_product=about_product,
                equipment=equipment,
                warranty=warranty,
                extra_info=extra_info,
                description=description,
                is_custom=is_custom,
                is_published=is_published,
                characteristics=tuple(characteristics),
                category_id=category_id,
            )
        )

    errors.extend(_group_category_conflicts(rows))
    axes_by_group = _variation_axes(rows, axis_overrides)
    if axes_by_group:
        rows = [
            replace(
                row,
                characteristics=tuple(
                    replace(
                        characteristic,
                        is_axis=characteristic.name in axes_by_group.get(row.group_key or "", ()),
                    )
                    for characteristic in row.characteristics
                ),
            )
            for row in rows
        ]

    return rows, errors
