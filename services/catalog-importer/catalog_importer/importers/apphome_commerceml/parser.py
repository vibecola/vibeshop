from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlencode

from catalog_importer.importers.common.category_path import build_raw_path
from catalog_importer.importers.common.html import html_to_text
from catalog_importer.importers.source_rules import SKU_SOURCES, CommerceMlRules
from catalog_importer.importers.xlsx.product_row import (
    Characteristic,
    ImportValidationError,
    IssueCode,
    ParseIssue,
    ProductRow,
)

APPHOME_COMMERCE_ML_SLUG = "apphome_commerceml"
_MANIFEST_NAME = "drive-manifest.json"
_ZERO_UUID = "00000000-0000-0000-0000-000000000000"
_MAX_CATEGORY_DEPTH = 64

_INTERNAL_REQUISITES = frozenset(
    {
        "видноменклатуры",
        "типноменклатуры",
        "полное наименование",
        "код",
        "описаниевформатеhtml",
        "описаниефайла",
        "альтернативное наименование",
    }
)


@dataclass(frozen=True, slots=True)
class _DriveEntry:
    file_id: str
    relative_path: str
    mime_type: str
    size: int
    md5_checksum: str
    resource_key: str | None


@dataclass(frozen=True, slots=True)
class _Package:
    root: Path
    xml_files: tuple[Path, ...]
    relative_by_path: dict[Path, str]
    drive_entries: dict[str, _DriveEntry]


def parse_apphome_commerceml(
    path: str | Path,
    *,
    rules: CommerceMlRules | None = None,
) -> tuple[list[ProductRow], list[ParseIssue]]:
    """Разобрать снимок персонального CommerceML 3.1 каталога AppHome.

    В production парсер получает ``drive-manifest.json`` безопасного снимка.
    XML уже лежат рядом с манифестом, а картинки остаются в Google Drive и
    превращаются в строгие ``gdrive://`` ссылки для image-worker.
    """
    manifest_path = Path(path)
    if manifest_path.name != _MANIFEST_NAME:
        raise ImportValidationError(
            f"AppHome CommerceML ожидает {_MANIFEST_NAME}, получено {manifest_path.name}"
        )
    package = _package_from_manifest(manifest_path)
    return _parse_package(package, rules or CommerceMlRules())


def parse_commerceml_directory(
    path: str | Path,
    *,
    rules: CommerceMlRules | None = None,
) -> tuple[list[ProductRow], list[ParseIssue]]:
    """Разобрать локальную папку CommerceML (диагностика и тестовые прогоны)."""
    root = Path(path).resolve()
    if not root.is_dir():
        raise ImportValidationError(f"Папка CommerceML не найдена: {root}")
    xml_files = tuple(sorted(root.rglob("*.xml")))
    package = _Package(
        root=root,
        xml_files=xml_files,
        relative_by_path={item.resolve(): item.relative_to(root).as_posix() for item in xml_files},
        drive_entries={},
    )
    return _parse_package(package, rules or CommerceMlRules())


def _package_from_manifest(path: Path) -> _Package:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ImportValidationError(f"Некорректный Drive-манифест: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("files"), list):
        raise ImportValidationError("В Drive-манифесте отсутствует список files")

    root = path.resolve().parent
    relative_by_path: dict[Path, str] = {}
    drive_entries: dict[str, _DriveEntry] = {}
    xml_files: list[Path] = []

    for raw in payload["files"]:
        if not isinstance(raw, dict):
            raise ImportValidationError("Некорректная запись files в Drive-манифесте")
        relative = _safe_relative_path(str(raw.get("relative_path") or ""))
        key = relative.as_posix().casefold()
        try:
            entry = _DriveEntry(
                file_id=str(raw["file_id"]),
                relative_path=relative.as_posix(),
                mime_type=str(raw.get("mime_type") or "application/octet-stream"),
                size=int(raw["size"]),
                md5_checksum=str(raw["md5_checksum"]).lower(),
                resource_key=(str(raw["resource_key"]) if raw.get("resource_key") else None),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ImportValidationError(
                f"Некорректная запись Drive-манифеста: {relative.as_posix()}"
            ) from exc
        drive_entries[key] = entry
        if relative.suffix.lower() == ".xml":
            local = root.joinpath(*relative.parts).resolve()
            if not local.is_relative_to(root) or not local.is_file():
                raise ImportValidationError(f"XML из манифеста не скачан: {relative}")
            xml_files.append(local)
            relative_by_path[local] = relative.as_posix()

    return _Package(
        root=root,
        xml_files=tuple(sorted(xml_files)),
        relative_by_path=relative_by_path,
        drive_entries=drive_entries,
    )


def _parse_package(
    package: _Package, rules: CommerceMlRules
) -> tuple[list[ProductRow], list[ParseIssue]]:
    by_kind: dict[str, list[Path]] = {}
    for path in package.xml_files:
        kind = path.parent.name.casefold()
        by_kind.setdefault(kind, []).append(path)

    goods_files = by_kind.get("goods", [])
    if not goods_files:
        raise ImportValidationError("В CommerceML отсутствуют XML-файлы goods")

    errors: list[ParseIssue] = []
    categories = _read_category_paths(by_kind.get("groups", []), errors)
    units = _read_units(by_kind.get("units", []))
    properties = _read_properties(by_kind.get("propertiesgoods", []))
    price_types = _read_price_types(by_kind.get("pricelists", []))
    prices = _read_prices(by_kind.get("prices", []), errors)
    quantities = _read_quantities(by_kind.get("rests", []), errors, rules.warehouses)

    rows: list[ProductRow] = []
    row_number = 0
    for goods_file in goods_files:
        for product in _iter_elements(goods_file, "Товар"):
            row_number += 1
            row, row_errors = _parse_product(
                product,
                package=package,
                goods_file=goods_file,
                row_number=row_number,
                categories=categories,
                units=units,
                properties=properties,
                price_types=price_types,
                prices=prices,
                quantities=quantities,
                rules=rules,
            )
            errors.extend(row_errors)
            if row is not None:
                rows.append(row)

    return rows, errors


def _parse_product(
    product: ET.Element,
    *,
    package: _Package,
    goods_file: Path,
    row_number: int,
    categories: dict[str, str],
    units: dict[str, str],
    properties: dict[str, tuple[str, dict[str, str]]],
    price_types: dict[str, str],
    prices: dict[str, dict[str, Decimal]],
    quantities: dict[str, Decimal],
    rules: CommerceMlRules,
) -> tuple[ProductRow | None, list[ParseIssue]]:
    product_id = _child_text(product, "Ид")
    label = product_id or f"#{row_number}"
    if _as_bool(_child_text(product, "ПометкаУдаления")):
        return None, []

    requisites = _named_values(product, "ЗначенияРеквизитов", "ЗначениеРеквизита")
    sku = _select_sku(product, requisites, product_id, rules.sku_field)
    name = _child_text(product, "Наименование") or requisites.get("Полное наименование")
    errors: list[ParseIssue] = []
    subject = f"Товар {label}"
    if not sku:
        # Правило сузило поиск — сужается и жалоба. «Отсутствуют Артикул, Код и
        # Ид» после `sku_field` неправда: два поля из трёх мы и не смотрели, а
        # компания пойдёт проверять в 1С все три.
        missing = (
            f"отсутствует {rules.sku_field}"
            if rules.sku_field
            else "отсутствуют Артикул, Код и Ид"
        )
        errors.append(
            ParseIssue(code=IssueCode.SKU_MISSING, subject=subject, text=missing)
        )
    if not name:
        errors.append(
            ParseIssue(
                code=IssueCode.NAME_MISSING, subject=subject, text="отсутствует Наименование"
            )
        )

    product_prices = prices.get(product_id, {})
    price, old_price = _select_prices(product_prices, price_types, rules)
    if price is None:
        errors.append(
            ParseIssue(code=IssueCode.PRICE_MISSING, subject=subject, text="отсутствует цена")
        )
    if errors:
        return None, errors

    group_ids = _container_texts(product, "Группы", "Ид")
    category_source = next((categories[item] for item in group_ids if item in categories), None)
    manufacturer = _child(product, "Изготовитель")
    brand = _child_text(manufacturer, "Наименование") if manufacturer is not None else None

    description = _child_text(product, "Описание") or requisites.get("ОписаниеВФорматеHTML")
    if description:
        description = html_to_text(description)

    characteristics = _product_characteristics(product, requisites, properties)
    return ProductRow(
        row_number=row_number,
        sku=sku,
        name=name,
        price=price,
        old_price=old_price,
        quantity=quantities.get(product_id),
        unit=units.get((_child_text(product, "БазоваяЕдиница") or "").strip()),
        group_key=None,
        category_source=category_source,
        brand=brand,
        image_urls=_image_sources(product, package, goods_file),
        about_product=requisites.get("Краткое описание"),
        equipment=None,
        warranty=None,
        extra_info=None,
        description=description,
        is_custom=False,
        is_published=True,
        characteristics=characteristics,
    ), []


def _product_characteristics(
    product: ET.Element,
    requisites: dict[str, str],
    properties: dict[str, tuple[str, dict[str, str]]],
) -> tuple[Characteristic, ...]:
    result: list[Characteristic] = []
    seen: set[str] = set()

    def add(name: str | None, value: str | None) -> None:
        clean_name = (name or "").strip()
        clean_value = (value or "").strip()
        key = clean_name.casefold()
        if not clean_name or not clean_value or clean_value == _ZERO_UUID or key in seen:
            return
        seen.add(key)
        result.append(Characteristic(name=clean_name, value=clean_value))

    values = _child(product, "ЗначенияСвойств")
    if values is not None:
        for item in _children(values, "ЗначенияСвойства"):
            property_id = _child_text(item, "Ид") or ""
            value = _child_text(item, "Значение")
            definition = properties.get(property_id)
            if definition is None:
                continue
            name, variants = definition
            add(name, variants.get(value or "", value))

    for name, value in requisites.items():
        if name.casefold() not in _INTERNAL_REQUISITES and name != "Краткое описание":
            add(name, value)

    add("Страна", _child_text(product, "Страна"))
    dimension_fields = (
        ("Вес", "Вес, кг"),
        ("Ширина", "Ширина"),
        ("Длина", "Длина"),
        ("Высота", "Высота"),
    )
    for tag, name in dimension_fields:
        value = _child_text(product, tag)
        if value and _decimal(value) not in {None, Decimal("0")}:
            add(name, value)
    return tuple(result)


def _select_sku(
    product: ET.Element,
    requisites: dict[str, str],
    product_id: str | None,
    source: str | None,
) -> str | None:
    """Артикул: названное правилом поле, иначе прежний порядок.

    Порядок по умолчанию (`Артикул` → реквизит `Код` → `Ид`) ошибается заметно:
    товар без всего этого даёт `sku_missing`, а не чужое число. Поэтому правило
    здесь добавляет выбор, а не чинит молчаливую беду, как у цены и остатков.
    """
    if source == "Ид":
        return product_id
    if source == "Код":
        return requisites.get("Код")
    if source == "Артикул":
        return _child_text(product, "Артикул")
    return _child_text(product, "Артикул") or requisites.get("Код") or product_id


def _select_prices(
    values: dict[str, Decimal],
    price_types: dict[str, str],
    rules: CommerceMlRules,
) -> tuple[Decimal | None, Decimal | None]:
    """Цена и зачёркнутая цена — по правилу магазина, иначе по угадыванию.

    Угадывание тут молчаливое и потому опасное: не найдя ни «для сайта», ни
    «рознич», прежний код брал ПЕРВУЮ ПОПАВШУЮСЯ цену. У магазина с типами
    «Опт 1» и «Интернет-магазин» это оптовая цена в розничном каталоге, и
    заметить это можно только сравнив витрину с 1С вручную.

    Названный правилом тип, которого в товаре нет, ценой не подменяется: это
    `price_missing` и повод посмотреть на выгрузку, а не тихо взять чужое число.
    """
    if not values:
        return None, None

    if rules.price_type:
        price = values.get(rules.price_type)
    else:
        site_ids = [
            key for key, name in price_types.items() if "для сайта" in name.casefold()
        ]
        price = next((values[key] for key in site_ids if key in values), None)
        if price is None:
            price = next(iter(values.values()))
    if price is None:
        return None, None

    if rules.old_price_type:
        old = values.get(rules.old_price_type)
    else:
        retail_ids = [
            key for key, name in price_types.items() if "рознич" in name.casefold()
        ]
        old = next((values[key] for key in retail_ids if key in values), None)
    # Зачёркнутая цена обязана быть выше текущей: иначе это не скидка, а
    # просто другой прайс, и показывать его перечёркнутым — враньё на карточке.
    old_price = old if old is not None and old > price else None
    return price, old_price


def _read_prices(files: list[Path], errors: list[ParseIssue]) -> dict[str, dict[str, Decimal]]:
    result: dict[str, dict[str, Decimal]] = {}
    for path in files:
        for offer in _iter_elements(path, "Предложение"):
            product_id = _child_text(offer, "Ид")
            container = _child(offer, "Цены")
            if not product_id or container is None:
                continue
            for item in _children(container, "Цена"):
                type_id = _child_text(item, "ИдТипаЦены")
                value = _decimal(_child_text(item, "ЦенаЗаЕдиницу"))
                if type_id and value is not None:
                    result.setdefault(product_id, {})[type_id] = value
                elif type_id:
                    errors.append(
                        ParseIssue(
                            code=IssueCode.PRICE_INVALID,
                            subject=f"Цена товара {product_id}",
                            text="некорректное значение",
                        )
                    )
    return result


def _read_quantities(
    files: list[Path],
    errors: list[ParseIssue],
    warehouses: tuple[str, ...] = (),
) -> dict[str, Decimal]:
    """Остаток товара. Без правила складываются все склады — как раньше.

    «Как раньше» здесь тоже молчаливая беда: у магазина со складами «Витрина» и
    «Резерв» на витрину уезжает количество, которого там нет, и покупатель
    заказывает то, чего не отгрузят. Правило `stock.warehouses` сужает сумму до
    названных складов.
    """
    wanted = frozenset(warehouses)
    result: dict[str, Decimal] = {}
    for path in files:
        for offer in _iter_elements(path, "Предложение"):
            product_id = _child_text(offer, "Ид")
            stocks = _child(offer, "Остатки")
            if not product_id or stocks is None:
                continue
            total = Decimal("0")
            valid = False
            for stock in stocks.iter():
                if _local_name(stock.tag) != "Количество":
                    continue
                if wanted and _stock_warehouse(stocks, stock) not in wanted:
                    continue
                value = _decimal(stock.text)
                if value is None:
                    errors.append(
                        ParseIssue(
                            code=IssueCode.VALUE_INVALID,
                            subject=f"Остаток товара {product_id}",
                            text="некорректное количество",
                            # Товар приедет, просто без этой строки остатка.
                            blocking=False,
                        )
                    )
                    continue
                total += value
                valid = True
            if valid:
                result[product_id] = total
    return result


def collect_price_types(path: str | Path) -> dict[str, str]:
    """Справочник `ТипыЦен` выгрузки: ид → название, как их назвал магазин.

    Публичная обёртка над `_read_price_types` для подбора правила: ид типа
    цены это GUID, и показать человеку надо именно названия из его файла.
    Ошибку чтения глушим — подбор правила не обязан работать там, где не
    работает разбор, и падать ради подсказки незачем.
    """
    try:
        package = _package_for(path)
    except ImportValidationError:
        return {}
    return _read_price_types(_by_kind(package).get("pricelists", []))


def collect_warehouses(path: str | Path) -> list[dict]:
    """Склады выгрузки: ид, название (если объявлено) и сколько на нём лежит.

    Ид склада в 1С — такой же GUID, как ид типа цены, и требовать его руками
    значит не предлагать правило вовсе. Названия берём из справочника
    `Склады`, а сам список — **из остатков**: фильтр `stock.warehouses`
    работает по ид, встреченным там, и склад, которого нет в справочнике,
    промолчав, мы бы вычли из суммы, не дав его выбрать.

    Числа считаем те же, что увидит каталог: у скольких товаров на складе есть
    остаток и сколько его всего. У магазина со складами «Витрина» 7 и «Резерв»
    40 выбор виден числом, и объяснять его словами не нужно.
    """
    try:
        package = _package_for(path)
    except ImportValidationError:
        return []

    by_kind = _by_kind(package)
    names = _read_warehouse_names(package.xml_files)
    found: dict[str, dict] = {}
    for file_path in by_kind.get("rests", []):
        for offer in _iter_elements(file_path, "Предложение"):
            stocks = _child(offer, "Остатки")
            if stocks is None:
                continue
            per_offer: dict[str, Decimal] = {}
            for stock in stocks.iter():
                if _local_name(stock.tag) != "Количество":
                    continue
                warehouse_id = _stock_warehouse(stocks, stock)
                value = _decimal(stock.text)
                if not warehouse_id or value is None:
                    continue
                per_offer[warehouse_id] = per_offer.get(warehouse_id, Decimal("0")) + value
            for warehouse_id, value in per_offer.items():
                entry = found.setdefault(
                    warehouse_id,
                    {
                        "id": warehouse_id,
                        "name": names.get(warehouse_id),
                        "products": 0,
                        "quantity": Decimal("0"),
                    },
                )
                entry["products"] += 1
                entry["quantity"] += value

    # Объявленные — в порядке справочника, остальные следом в порядке встречи:
    # список читают глазами, и порядок магазина понятнее алфавита.
    order = {warehouse_id: index for index, warehouse_id in enumerate(names)}
    return sorted(
        found.values(),
        key=lambda item: order.get(item["id"], len(order)),
    )


def collect_sku_coverage(path: str | Path) -> tuple[int, dict[str, int]]:
    """Сколько товаров и у скольких из них заполнено каждое поле артикула.

    `Ид` есть всегда, `Артикул` часто пуст, а `Код` лежит в реквизитах не у
    всех. Выбор поля вслепую даёт каталог без артикулов, а это уже не
    настройка, а поломка — поэтому рядом с каждым полем стоит его число.
    """
    try:
        package = _package_for(path)
    except ImportValidationError:
        return 0, {}

    total = 0
    covers = {source: 0 for source in SKU_SOURCES}
    for file_path in _by_kind(package).get("goods", []):
        for product in _iter_elements(file_path, "Товар"):
            if _as_bool(_child_text(product, "ПометкаУдаления")):
                continue
            total += 1
            requisites = _named_values(product, "ЗначенияРеквизитов", "ЗначениеРеквизита")
            product_id = _child_text(product, "Ид")
            for source in SKU_SOURCES:
                if _select_sku(product, requisites, product_id, source):
                    covers[source] += 1
    return total, covers


def _by_kind(package: _Package) -> dict[str, list[Path]]:
    """Файлы пакета по имени папки — тем же способом, что и разбор."""
    result: dict[str, list[Path]] = {}
    for item in package.xml_files:
        result.setdefault(item.parent.name.casefold(), []).append(item)
    return result


def _read_warehouse_names(files: list[Path]) -> dict[str, str]:
    """Справочник `Склады`. Ищем по всем файлам: разные выгрузки кладут его то
    в классификатор, то рядом с остатками.

    `Наименование` здесь обязательно, и это же отсекает лишнее: `Склад` внутри
    остатков несёт только ид и количество."""
    result: dict[str, str] = {}
    for path in files:
        for item in _iter_elements(path, "Склад"):
            warehouse_id = _child_text(item, "Ид")
            name = _child_text(item, "Наименование")
            if warehouse_id and name:
                result.setdefault(warehouse_id, name)
    return result


def _package_for(path: str | Path) -> _Package:
    """Пакет по манифесту или по папке — тем же путём, что и разбор."""
    target = Path(path)
    if target.is_dir():
        xml_files = tuple(sorted(target.resolve().rglob("*.xml")))
        return _Package(
            root=target.resolve(),
            xml_files=xml_files,
            relative_by_path={},
            drive_entries={},
        )
    return _package_from_manifest(target)


def _stock_warehouse(stocks: ET.Element, quantity: ET.Element) -> str | None:
    """Ид склада, к которому относится это `Количество`.

    Ищем родителя обходом, а не по фиксированному пути: у разных версий
    CommerceML остатки вложены по-разному (встречаются и `Остаток/Склад/Количество`,
    и `Склад/Количество`), а само `Количество` мы и так находим обходом
    всего поддерева.
    """
    for parent in stocks.iter():
        if quantity not in list(parent):
            continue
        warehouse_id = _child_text(parent, "Ид")
        if warehouse_id:
            return warehouse_id
    return None


def _read_price_types(files: list[Path]) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in files:
        for item in _iter_elements(path, "ТипЦены"):
            type_id = _child_text(item, "Ид")
            name = _child_text(item, "Наименование")
            if type_id and name:
                result[type_id] = name
    return result


def _read_units(files: list[Path]) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in files:
        for item in _iter_elements(path, "ЕдиницаИзмерения"):
            unit_id = (_child_text(item, "Ид") or "").strip()
            name = _child_text(item, "НаименованиеКраткое")
            if unit_id and name:
                result[unit_id] = name
    return result


def _read_properties(files: list[Path]) -> dict[str, tuple[str, dict[str, str]]]:
    result: dict[str, tuple[str, dict[str, str]]] = {}
    for path in files:
        for item in _iter_elements(path, "Свойство"):
            property_id = _child_text(item, "Ид")
            name = _child_text(item, "Наименование")
            if not property_id or not name:
                continue
            variants: dict[str, str] = {}
            for variant in item.iter():
                if _local_name(variant.tag) != "Справочник":
                    continue
                variant_id = _child_text(variant, "ИдЗначения")
                value = _child_text(variant, "Значение")
                if variant_id and value:
                    variants[variant_id] = value
            result[property_id] = (name, variants)
    return result


def _read_category_paths(files: list[Path], errors: list[ParseIssue]) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in files:
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError as exc:
            raise ImportValidationError(f"Некорректный CommerceML XML {path.name}: {exc}") from exc
        for container in root.iter():
            if _local_name(container.tag) != "Группы":
                continue
            if any(_local_name(child.tag) == "Группа" for child in container):
                _walk_groups(container, (), result, errors, 0)
                break
    return result


def _walk_groups(
    container: ET.Element,
    parents: tuple[str, ...],
    result: dict[str, str],
    errors: list[ParseIssue],
    depth: int,
) -> None:
    if depth >= _MAX_CATEGORY_DEPTH:
        errors.append(
            ParseIssue(
                code=IssueCode.CATEGORY_PATH_TRUNCATED,
                text=f"Дерево групп глубже {_MAX_CATEGORY_DEPTH}, ветка усечена",
                # Товары этой ветки приедут, просто в укороченной категории.
                blocking=False,
            )
        )
        return
    for group in _children(container, "Группа"):
        group_id = _child_text(group, "Ид")
        name = _child_text(group, "Наименование")
        next_parents = (*parents, name) if name else parents
        if group_id and name and not _as_bool(_child_text(group, "ПометкаУдаления")):
            result[group_id] = build_raw_path(next_parents)
        nested = _child(group, "Группы")
        if nested is not None:
            _walk_groups(nested, next_parents, result, errors, depth + 1)


def _image_sources(
    product: ET.Element, package: _Package, goods_file: Path
) -> tuple[str, ...]:
    result: list[str] = []
    goods_relative = package.relative_by_path.get(goods_file.resolve())
    for image in _children(product, "Картинка"):
        raw = (image.text or "").split("#", 1)[0].strip().replace("\\", "/")
        if not raw:
            continue
        relative = _safe_relative_path(raw)
        if goods_relative:
            relative = PurePosixPath(goods_relative).parent / relative
        key = relative.as_posix().casefold()
        entry = package.drive_entries.get(key)
        if entry is not None:
            result.append(_drive_source_url(entry))
            continue
        local = goods_file.parent.joinpath(*_safe_relative_path(raw).parts).resolve()
        if local.is_relative_to(package.root) and local.is_file():
            result.append(str(local))
    return tuple(dict.fromkeys(result))


def _drive_source_url(entry: _DriveEntry) -> str:
    query = {
        "name": PurePosixPath(entry.relative_path).name,
        "size": str(entry.size),
        "md5": entry.md5_checksum,
        "mime": entry.mime_type,
    }
    if entry.resource_key:
        query["resourcekey"] = entry.resource_key
    return f"gdrive://{quote(entry.file_id, safe='-_')}?{urlencode(query)}"


def _named_values(product: ET.Element, container_tag: str, item_tag: str) -> dict[str, str]:
    result: dict[str, str] = {}
    container = _child(product, container_tag)
    if container is None:
        return result
    for item in _children(container, item_tag):
        name = _child_text(item, "Наименование")
        value = _child_text(item, "Значение")
        if name and value:
            result[name] = value
    return result


def _container_texts(element: ET.Element, container_tag: str, item_tag: str) -> list[str]:
    container = _child(element, container_tag)
    if container is None:
        return []
    return [value for item in _children(container, item_tag) if (value := _text(item))]


def _iter_elements(path: Path, tag: str):
    try:
        for _, element in ET.iterparse(path, events=("end",)):
            if _local_name(element.tag) == tag:
                yield element
                element.clear()
    except ET.ParseError as exc:
        raise ImportValidationError(f"Некорректный CommerceML XML {path.name}: {exc}") from exc


def _child(element: ET.Element | None, tag: str) -> ET.Element | None:
    if element is None:
        return None
    return next((item for item in element if _local_name(item.tag) == tag), None)


def _children(element: ET.Element, tag: str) -> list[ET.Element]:
    return [item for item in element if _local_name(item.tag) == tag]


def _child_text(element: ET.Element | None, tag: str) -> str | None:
    return _text(_child(element, tag))


def _text(element: ET.Element | None) -> str | None:
    value = (element.text or "").strip() if element is not None else ""
    return value or None


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _decimal(value: str | None) -> Decimal | None:
    if value is None:
        return None
    normalized = value.replace("\xa0", "").replace(" ", "").replace(",", ".").strip()
    try:
        return Decimal(normalized)
    except (InvalidOperation, ValueError):
        return None


def _as_bool(value: str | None) -> bool:
    return (value or "").strip().casefold() in {"true", "1", "да"}


def _safe_relative_path(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if not value or path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ImportValidationError(f"Небезопасный путь в CommerceML: {value!r}")
    return path
