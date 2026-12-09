from __future__ import annotations

import json
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

from catalog_importer.importers.common.category_path import build_raw_path
from catalog_importer.importers.common.html import html_to_text
from catalog_importer.importers.xlsx.product_row import (
    Characteristic,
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
)

_ACCEPTED_SUFFIXES = (".json",)

# Предел глубины обхода дерева разделов (защита от патологического ввода).
_MAX_PART_DEPTH = 64

# Габариты упаковки: Tilda хранит их отдельными числовыми полями (мм / кг).
_PACK_DIMENSIONS: tuple[tuple[str, str], ...] = (
    ("pack_x", "Длина, мм"),
    ("pack_y", "Ширина, мм"),
    ("pack_z", "Высота, мм"),
)

# Правило «цена лежит не в price, а в тексте краткого описания».
# Принимает уже очищенный от HTML текст `descr`, возвращает цену или None.
#
# Существует ради магазинов, которые ведут витрину ценой «от»: поле `price` у
# них пустое, а число написано словами в `descr` — на сайте Tilda рендерится
# именно оно. Общий парсер такого не знает и знать не должен: это соглашение
# конкретного магазина, а не формата. Поэтому правило приходит снаружи —
# покомпанийным парсером-форком (см. `importers/sonandsova`), а по умолчанию
# его нет и поведение `tilda` не меняется ни на байт.
DescrPriceRule = Callable[[str], Decimal | None]

# Правило «оси варианта записаны не в edition.options».
# Принимает (товар, вариант), возвращает дополнительные оси группы.
# Спрашивается ТОЛЬКО когда штатный `edition.options` пуст, поэтому добавить
# оси может, а отобрать или переписать — нет.
EditionAxesRule = Callable[[dict, dict], tuple[Characteristic, ...]]


def parse_tilda(
    path: str | Path,
    *,
    descr_price: DescrPriceRule | None = None,
    edition_axes: EditionAxesRule | None = None,
) -> tuple[list[ProductRow], list[ParseIssue]]:
    """Разбирает ответ Tilda getproductslist (склеенный по срезам в tilda_fetcher).

    `descr_price` — необязательное правило добычи цены из `descr`, см.
    `DescrPriceRule`. Сработавшее правило означает цену «от»: строка помечается
    `is_custom=True` (клиенты рисуют по нему префикс «от»), а `descr` считается
    израсходованным и в `extra_info` не дублируется.

    `edition_axes` — необязательное правило добычи осей варианта, см.
    `EditionAxesRule`.
    """
    file_path = Path(path)
    if file_path.suffix.lower() not in _ACCEPTED_SUFFIXES:
        suffix = file_path.suffix or "<none>"
        raise ImportValidationError(f"Tilda принимает только .json, получено {suffix}")

    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ImportValidationError(f"Некорректный JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise ImportValidationError("Ожидался объект ответа Tilda")

    products = payload.get("products")
    if not isinstance(products, list):
        raise ImportValidationError("В ответе Tilda отсутствует список products")

    paths, errors = _build_part_paths(payload.get("parts") or [])

    rows: list[ProductRow] = []
    row_number = 0
    for product in products:
        if not isinstance(product, dict):
            continue
        row_number += 1
        product_rows, product_errors = _parse_product(
            product,
            paths,
            row_number=row_number,
            descr_price=descr_price,
            edition_axes=edition_axes,
        )
        if product_errors:
            errors.extend(product_errors)
        rows.extend(product_rows)
        # Варианты занимают отдельные строки — нумерация не должна их слипать.
        row_number += max(len(product_rows) - 1, 0)

    return rows, errors


def _build_part_paths(parts: list) -> tuple[dict[str, str], list[ParseIssue]]:
    """Разворачивает разделы магазина в {uid: raw_path}.

    Tilda отдаёт готовый `path` (корень→лист), но он есть не всегда — тогда
    поднимаемся по `parentuid`, как в YML-парсере, с той же защитой от циклов
    и битых ссылок.
    """
    by_uid: dict[str, dict] = {}
    for part in parts:
        if not isinstance(part, dict):
            continue
        uid = _as_key(part.get("uid"))
        if uid:
            by_uid[uid] = part

    paths: dict[str, str] = {}
    warnings: list[ParseIssue] = []
    warned: set[str] = set()

    for uid, part in by_uid.items():
        ready = part.get("path")
        if isinstance(ready, list) and ready:
            segments = [str(item).strip() for item in ready if str(item).strip()]
            if segments:
                paths[uid] = build_raw_path(segments)
                continue

        segments = []
        visited: set[str] = set()
        current: str | None = uid
        depth = 0
        while current is not None:
            if current in visited or depth >= _MAX_PART_DEPTH:
                if current not in warned:
                    warned.add(current)
                    warnings.append(
                        ParseIssue(
                            code=IssueCode.CATEGORY_PATH_TRUNCATED,
                            subject=f"Раздел {current}",
                            text="цикл или слишком глубокое дерево, путь усечён",
                            # Товары этого раздела приедут, просто в укороченной
                            # категории: это предупреждение, а не отказ.
                            blocking=False,
                        )
                    )
                break
            node = by_uid.get(current)
            if node is None:
                if current not in warned:
                    warned.add(current)
                    warnings.append(
                        ParseIssue(
                            code=IssueCode.CATEGORY_PATH_TRUNCATED,
                            subject=f"Раздел {current}",
                            text="родитель не найден, путь усечён",
                            blocking=False,
                        )
                    )
                break
            visited.add(current)
            title = str(node.get("title") or "").strip()
            if title:
                segments.append(title)
            current = _as_key(node.get("parentuid")) or None
            depth += 1
        segments.reverse()
        paths[uid] = build_raw_path(segments)

    return paths, warnings


def _parse_product(
    product: dict,
    paths: dict[str, str],
    *,
    row_number: int,
    descr_price: DescrPriceRule | None = None,
    edition_axes: EditionAxesRule | None = None,
) -> tuple[list[ProductRow], list[ParseIssue]]:
    uid = _as_key(product.get("uid"))
    label = uid or f"#{row_number}"
    errors: list[ParseIssue] = []

    # Название и артикул карточки кладём в КАЖДУЮ ошибку этого товара. Без них
    # экран разбора печатал «Товар 178375301304» — внутренний uid выгрузки, а
    # компания у себя в Tilda видит название и артикул, и по uid свой товар не
    # найдёт. Данные тут же под рукой, и терялись они только по дороге.
    name = parse_optional_str(product.get("title"))
    card_sku = (
        parse_optional_str(product.get("sku"))
        or parse_optional_str(product.get("externalid"))
        or ""
    )
    about = {"sku": card_sku, "name": name or ""}

    if not name:
        return [], [
            ParseIssue(
                code=IssueCode.NAME_MISSING,
                subject=f"Товар {label}",
                text="пустой title",
                **about,
            )
        ]

    # Цена «от» из descr — только когда своей цены нет: правило не должно уметь
    # переписать цену, которую магазин указал явно.
    is_custom = False
    try:
        base_price = parse_decimal(product.get("price"))
    except ValueError as exc:
        fallback = _descr_price(product, descr_price)
        if fallback is None:
            # Пустую цену лечит правило источника, «договорную» в поле цены —
            # только правка выгрузки. Выходы разные, значит и коды разные.
            code = (
                IssueCode.PRICE_MISSING
                if isinstance(exc, MissingValueError)
                else IssueCode.PRICE_INVALID
            )
            return [], [
                ParseIssue(
                    code=code, subject=f"Товар {label}", text=f"цена — {exc}", **about
                )
            ]
        base_price = fallback
        is_custom = True

    try:
        base_old_price = parse_optional_decimal(product.get("priceold"), field_name="priceold")
    except ValueError as exc:
        base_old_price = None
        errors.append(
            ParseIssue(
                code=IssueCode.VALUE_INVALID,
                subject=f"Товар {label}",
                text=str(exc),
                # Товар приедет, просто без старой цены.
                blocking=False,
                **about,
            )
        )

    try:
        base_quantity = parse_optional_decimal(product.get("quantity"), field_name="quantity")
    except ValueError as exc:
        base_quantity = None
        errors.append(
            ParseIssue(
                code=IssueCode.VALUE_INVALID,
                subject=f"Товар {label}",
                text=str(exc),
                # Товар приедет, просто без остатка.
                blocking=False,
                **about,
            )
        )

    description = parse_optional_str(product.get("text"))
    if description is not None:
        description = html_to_text(description)

    gallery = _gallery_urls(product)
    characteristics = _characteristics(product)
    category_source = _category_source(product, paths)
    unit = parse_optional_str(product.get("unit")) or parse_optional_str(product.get("single"))
    # Бренд у Tilda — поле карточки, общее для всех её вариантов. Не в каждом
    # ответе: первая страница раздела его не несла, вторая несла, поэтому
    # отсутствие — это «не указан», а не ошибка.
    brand = parse_optional_str(product.get("brand"))
    # descr, ставший ценой, в extra_info не повторяем — иначе на карточке под
    # ценой «от 145 000 ₽» встанет доп. поле с тем же текстом.
    extra_info = None if is_custom else parse_optional_str(product.get("descr"))

    editions = [e for e in (product.get("editions") or []) if isinstance(e, dict)]
    # Один вариант (или ни одного) — обычный товар без группы: у Tilda edition
    # дублирует карточку, и заводить группу из одного элемента незачем.
    is_grouped = len(editions) > 1

    def build(
        *,
        index: int,
        sku: str,
        price: Decimal,
        old_price: Decimal | None,
        quantity: Decimal | None,
        image_urls: tuple[str, ...],
        axes: tuple[Characteristic, ...],
    ) -> ProductRow:
        return ProductRow(
            row_number=row_number + index,
            sku=sku,
            name=name,
            price=price,
            old_price=old_price,
            quantity=quantity,
            unit=unit,
            group_key=uid if is_grouped else None,
            category_source=category_source,
            brand=brand,
            image_urls=image_urls,
            about_product=None,
            equipment=None,
            warranty=None,
            extra_info=extra_info,
            description=description,
            is_custom=is_custom,
            is_published=True,
            characteristics=(*characteristics, *axes),
        )

    if not is_grouped:
        edition = editions[0] if editions else {}
        sku = _sku(product, edition, uid=uid, suffix=None)
        if not sku:
            # Кодом, а не строкой: строка уезжала бы в `unknown` и
            # группировалась по тексту вместе с чужими бедами.
            return [], [
                ParseIssue(
                    code=IssueCode.SKU_MISSING,
                    subject=f"Товар {label}",
                    text="нет sku, externalid и uid",
                    **about,
                )
            ]
        price, old_price, quantity, edition_errors = _edition_values(
            edition,
            label=label,
            base_price=base_price,
            base_old_price=base_old_price,
            base_quantity=base_quantity,
        )
        errors.extend(edition_errors)
        return [
            build(
                index=0,
                sku=sku,
                price=price,
                old_price=old_price,
                quantity=quantity,
                image_urls=_merge_images(gallery, edition.get("img")),
                axes=(),
            )
        ], errors

    # Собственный sku варианта берём, только если он РАЗЛИЧАЕТ варианты. Tilda
    # нередко копирует артикул карточки во все editions — тогда все варианты
    # получили бы один SKU, api-server сделал бы upsert по нему, и в каталоге
    # остался бы только последний, молча.
    own_skus = [parse_optional_str(e.get("sku")) for e in editions]
    filled = [s for s in own_skus if s]
    editions_have_unique_skus = len(filled) == len(editions) == len(set(filled))

    rows: list[ProductRow] = []
    for index, edition in enumerate(editions):
        edition_uid = _as_key(edition.get("uid")) or str(index + 1)
        sku = _sku(
            product,
            edition,
            uid=uid,
            suffix=edition_uid,
            use_own=editions_have_unique_skus,
        )
        if not sku:
            errors.append(
                ParseIssue(
                    code=IssueCode.SKU_MISSING,
                    subject=f"Товар {label}",
                    text=f"вариант {edition_uid} без sku",
                    **about,
                )
            )
            continue
        price, old_price, quantity, edition_errors = _edition_values(
            edition,
            label=f"{label}/{edition_uid}",
            base_price=base_price,
            base_old_price=base_old_price,
            base_quantity=base_quantity,
        )
        errors.extend(edition_errors)
        rows.append(
            build(
                index=index,
                sku=sku,
                price=price,
                old_price=old_price,
                quantity=quantity,
                image_urls=_merge_images(gallery, edition.get("img")),
                axes=_resolve_axes(product, edition, edition_axes),
            )
        )
    return rows, errors


def _descr_price(product: dict, rule: DescrPriceRule | None) -> Decimal | None:
    """Цена из `descr` по правилу форка. Без правила — всегда None.

    HTML снимаем здесь, а не в каждом правиле: магазины пишут цену жирным
    (`<strong>от 120.000 ₽</strong>`), и разбирать разметку — забота парсера
    формата, а не правила разбора числа. Неположительный результат правила
    отбрасываем: у общего пути это делает `parse_decimal`, и обход шва не
    должен пропускать ноль.
    """
    if rule is None:
        return None
    text = html_to_text(str(product.get("descr") or "")).strip()
    if not text:
        return None
    price = rule(text)
    if price is None or price <= 0:
        return None
    return price


def _edition_values(
    edition: dict,
    *,
    label: str,
    base_price: Decimal,
    base_old_price: Decimal | None,
    base_quantity: Decimal | None,
) -> tuple[Decimal, Decimal | None, Decimal | None, list[ParseIssue]]:
    """Цена/остаток варианта с откатом на значения карточки."""
    errors: list[ParseIssue] = []

    price = base_price
    raw_price = edition.get("price")
    if parse_optional_str(raw_price) is not None:
        try:
            price = parse_decimal(raw_price)
        except ValueError as exc:
            # Сюда попадаем только когда цена варианта непуста (проверено выше),
            # значит это всегда «написано не то», а не «не заполнено».
            errors.append(
                ParseIssue(
                    code=IssueCode.PRICE_INVALID,
                    subject=f"Товар {label}",
                    text=f"цена варианта — {exc}",
                )
            )

    old_price = base_old_price
    try:
        parsed_old = parse_optional_decimal(edition.get("priceold"), field_name="priceold")
    except ValueError as exc:
        errors.append(
            ParseIssue(code=IssueCode.VALUE_INVALID, subject=f"Товар {label}", text=str(exc))
        )
    else:
        if parsed_old is not None:
            old_price = parsed_old

    quantity = base_quantity
    try:
        parsed_quantity = parse_optional_decimal(edition.get("quantity"), field_name="quantity")
    except ValueError as exc:
        errors.append(
            ParseIssue(code=IssueCode.VALUE_INVALID, subject=f"Товар {label}", text=str(exc))
        )
    else:
        if parsed_quantity is not None:
            quantity = parsed_quantity

    return price, old_price, quantity, errors


def _resolve_axes(
    product: dict,
    edition: dict,
    rule: EditionAxesRule | None,
) -> tuple[Characteristic, ...]:
    """Оси варианта: штатный `edition.options`, иначе — правило форка.

    Порядок именно такой: правило не должно перебивать оси, которые магазин
    заполнил как положено. Без осей группа из пяти вариантов выглядит в
    каталоге пятью одинаковыми карточками — отличаются только картинка и
    синтетический суффикс SKU.
    """
    axes = _edition_axes(edition)
    if axes or rule is None:
        return axes
    return rule(product, edition)


def _edition_axes(edition: dict) -> tuple[Characteristic, ...]:
    """Опции варианта («Цвет: Белый») — это оси группы товаров."""
    axes: list[Characteristic] = []
    for option in edition.get("options") or []:
        if not isinstance(option, dict):
            continue
        title = parse_optional_str(option.get("title"))
        value = parse_optional_str(option.get("value"))
        if title and value:
            axes.append(Characteristic(name=title, value=value, is_axis=True))
    return tuple(axes)


def _sku(
    product: dict,
    edition: dict,
    *,
    uid: str,
    suffix: str | None,
    use_own: bool = True,
) -> str:
    """SKU варианта: собственный → артикул карточки+вариант → uid+вариант.

    У Tilda `sku` сплошь и рядом пуст (в разобранном фиде он пуст у всех
    товаров), поэтому цепочка отката обязана заканчиваться на uid — он есть
    всегда и стабилен между синками.

    `use_own=False` — вызывающий уже проверил, что собственные sku вариантов не
    различают их (пустые или одинаковые); тогда идём сразу к схеме с суффиксом,
    иначе варианты схлопнулись бы в один SKU.
    """
    own = parse_optional_str(edition.get("sku")) if use_own else None
    if own:
        return own
    base = parse_optional_str(product.get("sku")) or parse_optional_str(product.get("externalid"))
    base = base or uid
    if not base:
        return ""
    return f"{base}-{suffix}" if suffix else base


def _category_source(product: dict, paths: dict[str, str]) -> str | None:
    """Раздел товара. Товар может лежать в нескольких разделах — берём первый:
    категория в каталоге у товара одна."""
    for uid in _json_list(product.get("partuids")):
        key = _as_key(uid)
        if key and paths.get(key):
            return paths[key]
    return None


def _gallery_urls(product: dict) -> tuple[str, ...]:
    urls: list[str] = []
    for item in _json_list(product.get("gallery")):
        if isinstance(item, dict):
            url = parse_optional_str(item.get("img"))
        else:
            url = parse_optional_str(item)
        if url:
            urls.append(url)
    return tuple(dict.fromkeys(urls))


def _merge_images(gallery: tuple[str, ...], edition_img) -> tuple[str, ...]:
    """Картинка варианта идёт первой — она показывает именно этот вариант."""
    url = parse_optional_str(edition_img)
    if not url:
        return gallery
    return tuple(dict.fromkeys([url, *gallery]))


def _characteristics(product: dict) -> tuple[Characteristic, ...]:
    characteristics: list[Characteristic] = []
    for item in product.get("characteristics") or []:
        if not isinstance(item, dict):
            continue
        name = parse_optional_str(item.get("title"))
        value = parse_optional_str(item.get("value"))
        if name and value:
            characteristics.append(Characteristic(name=name, value=value))

    mark = parse_optional_str(product.get("mark"))
    if mark:
        characteristics.append(Characteristic(name="Метка", value=mark))

    for key, title in _PACK_DIMENSIONS:
        value = _positive_number(product.get(key))
        if value is not None:
            characteristics.append(Characteristic(name=title, value=value))

    weight = _positive_number(product.get("pack_m"))
    if weight is not None:
        characteristics.append(Characteristic(name="Вес, кг", value=weight))

    return tuple(characteristics)


def _positive_number(value) -> str | None:
    """Числовое поле Tilda: 0 и пусто означают «не заполнено»."""
    if value in (None, "", 0):
        return None
    try:
        number = Decimal(str(value))
    except (TypeError, ValueError, ArithmeticError):
        return None
    if number <= 0:
        return None
    return format(number.normalize(), "f")


def _json_list(value) -> list:
    """Поля Tilda `gallery`/`partuids` — это JSON внутри строки."""
    if isinstance(value, list):
        return value
    if not isinstance(value, str) or not value.strip():
        return []
    try:
        parsed = json.loads(value)
    except ValueError:
        return []
    return parsed if isinstance(parsed, list) else []


def _as_key(value) -> str:
    if value is None:
        return ""
    return str(value).strip()
