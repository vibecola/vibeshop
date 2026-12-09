from __future__ import annotations

import xml.etree.ElementTree as ET
from decimal import Decimal
from pathlib import Path

from catalog_importer.importers.common.category_path import build_raw_path
from catalog_importer.importers.common.html import html_to_text

# TODO: при росте объёмов фидов перейти на потоковый xml.etree.ElementTree.iterparse,
# чтобы не держать всё дерево в памяти (фиды бывают десятки МБ).
from catalog_importer.importers.xlsx.product_row import (
    Characteristic,
    FormatNotRecognized,
    ImportValidationError,
    IssueCode,
    ParseIssue,
    ProductRow,
)
from catalog_importer.importers.xlsx.v1.common import (
    MissingValueError,
    parse_decimal,
    parse_optional_decimal,
    parse_optional_str,
    parse_required_str,
)

_ACCEPTED_SUFFIXES = (".yml", ".xml")

# Корни, по которым файл опознаётся как YML. Всё остальное — чужой формат, а не
# испорченный наш: см. FormatNotRecognized.
_YML_ROOTS = ("yml_catalog", "shop")

# Предел глубины обхода дерева категорий (защита от патологического ввода).
_MAX_CATEGORY_DEPTH = 64

# Дочерние элементы offer, которые попадают в характеристики под своим именем.
_EXTRA_CHARACTERISTICS: tuple[tuple[str, str], ...] = (
    ("country_of_origin", "Страна происхождения"),
    ("dimensions", "Габариты"),
)


def parse_yml(path: str | Path) -> tuple[list[ProductRow], list[ParseIssue]]:
    file_path = Path(path)
    if file_path.suffix.lower() not in _ACCEPTED_SUFFIXES:
        suffix = file_path.suffix or "<none>"
        raise ImportValidationError(f"YML принимает только .yml/.xml, получено {suffix}")

    try:
        tree = ET.parse(file_path)
    except ET.ParseError as exc:
        raise ImportValidationError(f"Некорректный XML: {exc}") from exc

    root = tree.getroot()
    if root.tag not in _YML_ROOTS:
        # Корень чужой — это не сломанный YML, это не YML. Разница видна только
        # здесь, и только здесь её можно назвать: дальше остаётся текст ошибки,
        # из которого экран уже не поймёт, что предлагать.
        # Имена тегов в тексте — намеренно только чужое, наше не называем.
        # «Мы читаем YML» компания проверит у поставщика, а «нужен yml_catalog
        # или shop» она проверить не может: это наш словарь, а не её.
        raise FormatNotRecognized(
            f"Мы такой формат ещё не знаем: файл начинается с «{root.tag}», "
            "а мы читаем выгрузки в формате YML"
        )

    shop = root.find("shop") if root.tag == "yml_catalog" else root
    if shop is None:
        raise ImportValidationError("В YML отсутствует элемент <shop>")

    offers = shop.find("offers")
    if offers is None:
        raise ImportValidationError("В YML отсутствует элемент <offers>")

    categories = _read_categories(shop)
    paths, errors = _build_category_paths(categories)

    rows: list[ProductRow] = []
    for index, offer in enumerate(offers.findall("offer"), start=1):
        row, offer_errors = _parse_offer(offer, paths, row_number=index)
        if offer_errors:
            errors.extend(offer_errors)
        if row is not None:
            rows.append(row)

    return rows, errors


def _read_categories(shop: ET.Element) -> dict[str, tuple[str, str | None]]:
    """Читает дерево категорий в плоский словарь {id: (name, parent_id)}."""
    categories: dict[str, tuple[str, str | None]] = {}
    container = shop.find("categories")
    if container is None:
        return categories
    for category in container.findall("category"):
        category_id = (category.get("id") or "").strip()
        name = (category.text or "").strip()
        parent_raw = (category.get("parentId") or "").strip()
        parent_id = parent_raw or None
        if category_id and name:
            categories[category_id] = (name, parent_id)
    return categories


def _build_category_paths(
    categories: dict[str, tuple[str, str | None]],
) -> tuple[dict[str, str], list[ParseIssue]]:
    """Разворачивает {id: (name, parent)} в {id: raw_path} (корень→лист).

    Для каждого id идёт вверх по родителям, собирая имена. Устойчивость:
    - цикл в дереве → обход останавливается, берётся собранная часть + одно
      предупреждение;
    - родитель отсутствует в дереве → путь усечён до валидной части +
      предупреждение;
    - превышение предела глубины → путь усечён + предупреждение.
    Предупреждения дедуплицируются по проблемному УЗЛУ (а не по листу): один
    битый/зациклённый предок, общий для целого поддерева, даёт одно
    предупреждение, а не по штуке на каждого потомка.
    """
    paths: dict[str, str] = {}
    warnings: list[ParseIssue] = []
    warned: set[tuple[str, str]] = set()

    def warn(kind: str, node: str, subject: str, text: str) -> None:
        key = (kind, node)
        if key not in warned:
            warned.add(key)
            warnings.append(
                ParseIssue(
                    code=IssueCode.CATEGORY_PATH_TRUNCATED,
                    subject=subject,
                    text=text,
                    # Предложения этой категории приедут, просто в укороченной.
                    blocking=False,
                )
            )

    for category_id in categories:
        # Собираем сегменты лист→корень, затем разворачиваем в корень→лист.
        segments: list[str] = []
        visited: set[str] = set()
        current: str | None = category_id
        depth = 0
        while current is not None:
            if current in visited:
                # `visited` защищает от бесконечного цикла; `current` замыкает петлю.
                warn(
                    "cycle",
                    current,
                    f"Категория {current}",
                    "цикл в дереве категорий, путь усечён",
                )
                break
            if depth >= _MAX_CATEGORY_DEPTH:
                # depth-cap — отдельный случай: легальная, но чрезмерно глубокая
                # ацикличная цепочка (не цикл). Обе защиты нужны.
                warn(
                    "depth",
                    current,
                    f"Категория {current}",
                    f"превышена глубина дерева ({_MAX_CATEGORY_DEPTH}), путь усечён",
                )
                break
            entry = categories.get(current)
            if entry is None:
                # `current` — отсутствующий родитель; дедуп по нему, чтобы общий
                # битый предок не плодил предупреждение на каждого потомка.
                warn(
                    "missing",
                    current,
                    "Категория",
                    f"родитель {current} не найден в дереве, путь усечён",
                )
                break
            visited.add(current)
            name, parent_id = entry
            segments.append(name)
            current = parent_id
            depth += 1
        segments.reverse()
        paths[category_id] = build_raw_path(segments)
    return paths, warnings


def _parse_offer(
    offer: ET.Element,
    paths: dict[str, str],
    *,
    row_number: int,
) -> tuple[ProductRow | None, list[ParseIssue]]:
    offer_id = (offer.get("id") or "").strip()
    label = offer_id or f"#{row_number}"
    errors: list[ParseIssue] = []
    subject = f"Offer {label}"

    sku = parse_optional_str(offer.findtext("vendorCode")) or offer_id
    if not sku:
        errors.append(
            ParseIssue(
                code=IssueCode.SKU_MISSING, subject=subject, text="нет vendorCode и id"
            )
        )

    try:
        name = parse_required_str(offer.findtext("name"))
    except ValueError:
        name = ""
        errors.append(
            ParseIssue(code=IssueCode.NAME_MISSING, subject=subject, text="пустое name")
        )

    try:
        price = parse_decimal(offer.findtext("price"))
    except ValueError as exc:
        price = Decimal("0")
        # Пустая цена и «договорная» в поле цены — разные беды с разными
        # выходами, см. IssueCode.
        code = (
            IssueCode.PRICE_MISSING
            if isinstance(exc, MissingValueError)
            else IssueCode.PRICE_INVALID
        )
        errors.append(ParseIssue(code=code, subject=subject, text=f"цена — {exc}"))

    try:
        old_price = parse_optional_decimal(offer.findtext("oldprice"), field_name="oldprice")
    except ValueError as exc:
        old_price = None
        errors.append(
            ParseIssue(code=IssueCode.VALUE_INVALID, subject=subject, text=str(exc))
        )

    try:
        quantity = parse_optional_decimal(offer.findtext("count"), field_name="count")
    except ValueError as exc:
        quantity = None
        errors.append(
            ParseIssue(code=IssueCode.VALUE_INVALID, subject=subject, text=str(exc))
        )

    if errors:
        return None, errors

    description = parse_optional_str(offer.findtext("description"))
    if description is not None:
        description = html_to_text(description)

    category_id = parse_optional_str(offer.findtext("categoryId"))
    category_source = paths.get(category_id) if category_id else None

    product = ProductRow(
        row_number=row_number,
        sku=sku,
        name=name,
        price=price,
        old_price=old_price,
        quantity=quantity,
        unit=None,
        group_key=None,
        category_source=category_source,
        brand=parse_optional_str(offer.findtext("vendor")),
        image_urls=_image_urls(offer),
        about_product=None,
        equipment=None,
        warranty=None,
        extra_info=None,
        description=description,
        is_custom=False,
        is_published=_is_published(offer),
        characteristics=_characteristics(offer),
    )
    return product, []


def _image_urls(offer: ET.Element) -> tuple[str, ...]:
    urls: list[str] = []
    for picture in offer.findall("picture"):
        value = parse_optional_str(picture.text)
        if value is not None:
            urls.append(value)
    return tuple(urls)


def _is_published(offer: ET.Element) -> bool:
    available = offer.get("available")
    if available is not None and available.strip().lower() == "false":
        return False
    return True


def _characteristics(offer: ET.Element) -> tuple[Characteristic, ...]:
    characteristics: list[Characteristic] = []
    for param in offer.findall("param"):
        name = parse_optional_str(param.get("name"))
        value = parse_optional_str(param.text)
        if name is not None and value is not None:
            characteristics.append(Characteristic(name=name, value=value))
    for tag, name in _EXTRA_CHARACTERISTICS:
        value = parse_optional_str(offer.findtext(tag))
        if value is not None:
            characteristics.append(Characteristic(name=name, value=value))
    return tuple(characteristics)
