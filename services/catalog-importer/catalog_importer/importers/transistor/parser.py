from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from decimal import Decimal, InvalidOperation
from pathlib import Path

from catalog_importer.importers.common.category_path import build_raw_path
from catalog_importer.importers.xlsx.product_row import (
    Characteristic,
    FormatNotRecognized,
    ImportValidationError,
    IssueCode,
    ParseIssue,
    ProductRow,
)

_ACCEPTED_SUFFIXES = (".xml",)

# Справочники, которые формат требует рядом с products.xml, в той же папке.
# Этот же кортеж читает транспорт (`ImportParser.companion_files`), чтобы
# скачать соседние файлы: список имён один на разбор и на скачивание, иначе
# они разъедутся и парсер будет искать файл, которого никто не качал.
_GROUPS_FILE = "groups.xml"
_BRANDS_FILE = "brands.xml"
_SERIES_FILE = "series.xml"
_UNITS_FILE = "units.xml"
_STATUSES_FILE = "statuses.xml"
COMPANION_FILES: tuple[str, ...] = (
    _GROUPS_FILE,
    _BRANDS_FILE,
    _SERIES_FILE,
    _UNITS_FILE,
    _STATUSES_FILE,
)

# Корень выгрузки Transistor/Arlight (API v3). Чужой корень — не сломанный наш
# файл, а другой формат: разница видна только здесь, дальше от неё остаётся
# текст ошибки, из которого экран уже не поймёт, что предлагать.
_ROOT_TAG = "data"

# Цена, которая едет в каталог. `my` — закупочная цена дилера (стабильно 0.55
# от retail), её публиковать нельзя ни при каких условиях.
_PRICE_TYPE = "retail"

# Снятый с производства товар: у него нет ни цен, ни остатков — в каталоге ему
# делать нечего.
_OBSOLETE = "-1"

# Сколько уровней дерева групп едет в путь категории. Маппинг категорий у нас
# идёт по точному пути без наследования от родителя, поэтому глубина — это
# прямо количество строк ручной разметки: 13 на первом уровне, 150 на втором,
# 838 на третьем. Третий уровень у поставщика часто не категория, а типоразмер
# («Заглушки для ARH»), которого в нашем каталоге нет.
_CATEGORY_DEPTH = 2

# Предел подъёма по дереву групп — защита от зацикленного parent.
_MAX_GROUP_DEPTH = 16

# Характеристики, вытащенные регулярками из названия и описания. В выгрузке
# характеристик нет вообще (ни одного <param>), а фильтровать каталог по
# мощности и IP покупателю надо — поэтому значения ВЫВЕДЕНЫ, а не присланы.
# Если поставщик когда-нибудь даст файл с параметрами по артикулам, эти надо
# заменить, а не смешивать с настоящими.
#
# Напряжение и мощность стоят особняком и оставлены сознательно: у блока
# питания в названии выход (24V), у светильника — сеть (230V), так что один
# фильтр «Напряжение» их смешивает. Решено, что приблизительный фильтр лучше
# отсутствующего — в этой нише 12/24/48 В против 230 В ищут постоянно, а
# значение мы пишем ровно такое, какое поставщик написал на коробке. Это
# обсуждалось и выбрано, а не осталось недодуманным: если менять — то потому,
# что фильтр повёл себя плохо на живых людях, и тогда достаточно вычеркнуть
# две строки отсюда.
_EXTRACTED: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("Степень защиты", re.compile(r"\bIP\s?(\d{2})\b", re.I), "IP{}"),
    (
        "Цветовая температура",
        re.compile(r"\b(?:White|Warm|Day|Neutral)(\d{4})\b|\b(\d{4})\s?K\b", re.I),
        "{} K",
    ),
    ("Напряжение", re.compile(r"(?<![\w.])(\d{1,3})\s?V\b", re.I), "{} В"),
    ("Мощность на метр", re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)?)\s?W/m\b", re.I), "{} Вт/м"),
    ("Мощность", re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)?)\s?W(?![/\w])", re.I), "{} Вт"),
    ("Индекс цветопередачи", re.compile(r"CRI\s?>?\s?(\d{2,3})"), "{}"),
    ("Угол свечения", re.compile(r"[Уу]гол(?:\s+свечения)?\s+(\d{1,3})\s?°"), "{}°"),
    (
        "Минимальный отрезок",
        re.compile(r"[Мм]ин(?:имальный)?\.?\s+отрезок\s+([\d.,]+)\s?мм"),
        "{} мм",
    ),
)

# Код метра в справочнике единиц: габариты упаковки приезжают в метрах, а
# читаются людьми в миллиметрах.
_METRE_CODE = "6"

# Типы файлов, которые идут в карточку фотографиями, в порядке показа.
# `draw` (чертёж) и `photo-pack` (фото коробки) приезжают с mime image/*, но
# фотографией товара не являются: первой картинкой такой файл встать не должен,
# а в галерее он только мешает. `datasheet`/`ies`/`3ds` — не изображения вовсе.
_PHOTO_TYPES: tuple[str, ...] = (
    "photo-main",
    "img.main",
    "photo",
    "image",
    "photo-applications",
)

# Сколько фотографий берём с товара. Ограничение не поставщика — у него их
# бывает больше двадцати, — а наше: каждая картинка это скачивание с их
# сервера и заливка в S3 на 15 тысяч товаров.
_MAX_PHOTOS = 10

# Коды статуса производства, означающие «товар под заказ»: у него может быть
# остаток 0, и это не «нет в наличии», а «привезём».
_CUSTOM_PRODUCTION_STATUSES = frozenset({"3", "9"})


def parse_transistor(path: str | Path) -> tuple[list[ProductRow], list[ParseIssue]]:
    """Разобрать выгрузку Transistor (Arlight) вместе со справочниками.

    Справочники — отдельные файлы того же API (`groups.xml`, `brands.xml`,
    `units.xml`, `series.xml`, `statuses.xml`), и парсер ищет их **рядом** с
    products.xml, в той же папке. Без `groups.xml` категории остаются числами,
    поэтому он обязателен; остальные необязательны — без них товар потеряет
    подпись, но не потеряется сам.
    """
    file_path = _validated_path(path)
    context, root = _open_products(file_path)
    dictionaries = _read_dictionaries(file_path.parent)

    rows: list[ProductRow] = []
    errors: list[ParseIssue] = []
    seen = 0
    for row_number, product in enumerate(_stream_products(context, root), start=1):
        seen += 1
        if _text(product, "obsolete") != _OBSOLETE:
            row, row_errors = _parse_product(
                product, dictionaries, row_number=row_number
            )
            errors.extend(row_errors)
            if row is not None:
                rows.append(row)
        product.clear()
        root.clear()
    if seen == 0:
        raise ImportValidationError("В выгрузке нет ни одного товара (<product>)")
    return rows, errors


def _validated_path(path: str | Path) -> Path:
    file_path = Path(path)
    suffix = file_path.suffix.lower()
    if suffix not in _ACCEPTED_SUFFIXES:
        raise ImportValidationError(
            f"Выгрузка Transistor принимает только .xml, получено {suffix or '<none>'}"
        )
    return file_path


def _open_products(file_path: Path) -> tuple[Iterator[tuple[str, ET.Element]], ET.Element]:
    """Открыть выгрузку потоком и сразу проверить корень.

    Разбор потоковый, а не `ET.parse`: products.xml поставщика весит больше ста
    мегабайт, и целиком собранное дерево — это гигабайт с лишним в памяти
    воркера, который в контейнере с `mem_limit` просто не переживёт импорт.

    Корень проверяется здесь, до чтения справочников: чужой формат должен
    называться чужим форматом, а не жаловаться на отсутствующий рядом
    groups.xml.
    """
    context = ET.iterparse(file_path, events=("start", "end"))
    try:
        _, root = next(iter(context))
    except StopIteration as exc:
        raise ImportValidationError("Пустой XML") from exc
    except ET.ParseError as exc:
        raise ImportValidationError(f"Некорректный XML: {exc}") from exc
    if root.tag != _ROOT_TAG:
        raise FormatNotRecognized(
            f"Мы такой формат ещё не знаем: файл начинается с «{root.tag}»"
        )
    return context, root


def _stream_products(
    context: Iterator[tuple[str, ET.Element]], root: ET.Element
) -> Iterator[ET.Element]:
    try:
        for event, element in context:
            if event == "end" and element.tag == "product" and element is not root:
                yield element
    except ET.ParseError as exc:
        raise ImportValidationError(f"Некорректный XML: {exc}") from exc


class _Group:
    __slots__ = ("name", "parent")

    def __init__(self, name: str, parent: str) -> None:
        self.name = name
        self.parent = parent


class _Dictionaries:
    """Справочники выгрузки: коды → человеческие значения."""

    __slots__ = ("units", "brands", "groups", "series", "statuses")

    def __init__(
        self,
        *,
        units: dict[str, str],
        brands: dict[str, str],
        groups: dict[str, _Group],
        series: dict[str, str],
        statuses: dict[str, str],
    ) -> None:
        self.units = units
        self.brands = brands
        self.groups = groups
        self.series = series
        self.statuses = statuses

    def group_path(self, group_id: str) -> str | None:
        """Путь категории от корня, обрезанный до `_CATEGORY_DEPTH` уровней."""
        segments: list[str] = []
        seen: set[str] = set()
        current = group_id
        while current in self.groups and current not in seen:
            seen.add(current)
            if len(segments) >= _MAX_GROUP_DEPTH:
                break
            segments.append(self.groups[current].name)
            current = self.groups[current].parent
        if not segments:
            return None
        return build_raw_path(reversed(segments[-_CATEGORY_DEPTH:]))


def _read_dictionaries(directory: Path) -> _Dictionaries:
    groups_path = directory / _GROUPS_FILE
    if not groups_path.exists():
        raise ImportValidationError(
            "Рядом с products.xml нет groups.xml — без справочника групп "
            "категории товаров остаются числами"
        )
    return _Dictionaries(
        units=_read_simple(directory / _UNITS_FILE, "units", "unit", "descript"),
        brands=_read_simple(directory / _BRANDS_FILE, "brands", "brand", "name"),
        groups=_read_groups(groups_path),
        series=_read_simple(
            directory / _SERIES_FILE, "series", "serie", "name", normalize_codes=False
        ),
        statuses=_read_statuses(directory / _STATUSES_FILE),
    )


def _read_groups(path: Path) -> dict[str, _Group]:
    root = _dictionary_root(path)
    holder = None if root is None else root.find("groups")
    if holder is None:
        return {}
    groups: dict[str, _Group] = {}
    for element in holder.findall("group"):
        code = _normalized_code(_text(element, "id"))
        name = _text(element, "name")
        if code and name:
            groups[code] = _Group(name=name, parent=_normalized_code(_text(element, "parent")))
    return groups


def _read_statuses(path: Path) -> dict[str, str]:
    """Статусы ключуются парой (тип, код): id `-1` есть и у arrival, и у possible."""
    root = _dictionary_root(path)
    holder = None if root is None else root.find("statuses")
    if holder is None:
        return {}
    statuses: dict[str, str] = {}
    for element in holder.findall("status"):
        kind = _text(element, "type")
        code = _text(element, "id")
        name = _text(element, "name")
        if kind and code and name:
            statuses[f"{kind}:{code}"] = name
    return statuses


def _dictionary_root(path: Path) -> ET.Element | None:
    if not path.exists():
        return None
    try:
        return ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise ImportValidationError(f"Некорректный XML в {path.name}: {exc}") from exc


def _read_simple(
    path: Path,
    container: str,
    item: str,
    value_tag: str,
    *,
    normalize_codes: bool = True,
) -> dict[str, str]:
    """Справочник вида id → значение. Отсутствующий файл — пустой справочник."""
    root = _dictionary_root(path)
    holder = None if root is None else root.find(container)
    if holder is None:
        return {}
    result: dict[str, str] = {}
    for element in holder.findall(item):
        raw_code = _text(element, "id")
        code = _normalized_code(raw_code) if normalize_codes else raw_code
        value = _text(element, value_tag)
        if code and value and value != "-":
            result[code] = value
    return result


def _normalized_code(code: str | None) -> str:
    """Код справочника без ведущих нулей: в остатках метр записан как `006`."""
    if not code:
        return ""
    stripped = code.strip().lstrip("0")
    return stripped or "0"


def _text(element: ET.Element | None, tag: str) -> str:
    if element is None:
        return ""
    found = element.find(tag)
    if found is None or found.text is None:
        return ""
    return found.text.strip()


def _parse_product(
    product: ET.Element,
    dictionaries: _Dictionaries,
    *,
    row_number: int,
) -> tuple[ProductRow | None, list[ParseIssue]]:
    sku = _text(product, "article")
    name = _text(product, "name")
    subject = f"Товар {sku or row_number}"
    if not sku or not name:
        return None, [
            ParseIssue(
                code=IssueCode.ROW_INVALID,
                subject=subject,
                text="пустой артикул или название",
                sku=sku,
                name=name,
            )
        ]

    price = _price(product)
    if price is None:
        return None, [
            ParseIssue(
                code=IssueCode.PRICE_MISSING,
                subject=subject,
                text="цена пуста",
                sku=sku,
                name=name,
            )
        ]

    issues: list[ParseIssue] = []
    category_source, group_issue = _category(
        product, dictionaries, subject=subject, sku=sku, name=name
    )
    if group_issue is not None:
        issues.append(group_issue)

    unit_code = _normalized_code(_text(product, "unit"))
    brand_code = _normalized_code(_text(product, "brand"))
    production = _text_of_status(product, "production")
    row = ProductRow(
        row_number=row_number,
        sku=sku,
        name=name,
        price=price,
        old_price=None,
        quantity=_quantity(product),
        unit=dictionaries.units.get(unit_code),
        group_key=None,
        category_source=category_source,
        brand=dictionaries.brands.get(brand_code),
        image_urls=_image_urls(product),
        about_product=None,
        equipment=None,
        warranty=_warranty(_text(product, "warranty")),
        extra_info=dictionaries.statuses.get(f"production:{production}") if production else None,
        description=_description(product),
        is_custom=production in _CUSTOM_PRODUCTION_STATUSES,
        is_published=True,
        characteristics=_characteristics(product, dictionaries),
    )
    return row, issues


def _category(
    product: ET.Element,
    dictionaries: _Dictionaries,
    *,
    subject: str,
    sku: str,
    name: str,
) -> tuple[str | None, ParseIssue | None]:
    """Путь категории по ОСНОВНОЙ группе товара (`isMain`).

    Неизвестная группа не роняет товар: он уедет в pending_category и будет
    размечен руками, а вот потерять его нельзя — справочник групп отдаёт
    поставщик, и его отставание от выгрузки не вина товара.
    """
    groups = product.find("groups")
    if groups is None:
        return None, None
    elements = groups.findall("group")
    if not elements:
        return None, None
    main = next((g for g in elements if g.get("isMain")), elements[0])
    group_id = _normalized_code(main.text)
    if not group_id:
        return None, None
    path = dictionaries.group_path(group_id)
    if path is not None:
        return path, None
    return None, ParseIssue(
        code=IssueCode.REFERENCE_MISSING,
        subject=subject,
        text=f"группа {group_id} не найдена в справочнике групп",
        sku=sku,
        name=name,
        blocking=False,
    )


def _characteristics(
    product: ET.Element, dictionaries: _Dictionaries
) -> tuple[Characteristic, ...]:
    """Характеристики товара.

    Серия — подпись линейки, а не ось вариации: на серию приходится в медиане
    шесть товаров, а в самой крупной — больше тысячи, так что собрать по ней
    одну карточку нельзя.
    """
    characteristics: list[Characteristic] = []
    serie = dictionaries.series.get(_text(product, "serie"))
    if serie:
        characteristics.append(Characteristic(name="Серия", value=serie))

    haystack = f"{_text(product, 'name')}\n{_product_text(product, 'descript')}"
    for title, pattern, template in _EXTRACTED:
        match = pattern.search(haystack)
        if match is None:
            continue
        value = next((group for group in match.groups() if group), None)
        if value:
            characteristics.append(
                Characteristic(name=title, value=template.format(value.replace(",", ".")))
            )

    characteristics.extend(_package_characteristics(product, dictionaries))
    country = _text(product, "country")
    if country:
        characteristics.append(Characteristic(name="Страна изготовителя", value=country))
    return tuple(characteristics)


def _image_urls(product: ET.Element) -> tuple[str, ...]:
    """Фотографии товара: сначала главная, дальше по типу и порядку в выгрузке.

    Порядок важен: обложка карточки — это первый элемент, и если наверх встанет
    фото применения или чертёж, в списке товаров будет интерьер вместо товара.
    """
    files = product.find("files")
    if files is None:
        return ()
    ranked: list[tuple[int, int, str]] = []
    for order, file in enumerate(files.findall("file")):
        kind = (file.get("type") or "").strip()
        if kind not in _PHOTO_TYPES:
            continue
        if not (file.get("mime") or "").startswith("image/"):
            continue
        url = (file.text or "").strip()
        if url:
            ranked.append((_PHOTO_TYPES.index(kind), order, url))
    ranked.sort()

    urls: list[str] = []
    for _, _, url in ranked:
        # Один файл бывает и главным, и обычным фото — в галерее он нужен один.
        if url not in urls:
            urls.append(url)
    return tuple(urls[:_MAX_PHOTOS])


def _package_characteristics(
    product: ET.Element, dictionaries: _Dictionaries
) -> list[Characteristic]:
    """Норма упаковки, габариты и вес.

    Норма упаковки — единственное место, где покупатель видит, что лента
    режется бобиной по 20 м: кратности заказа в платформе нет, и выдумывать её
    в импорте мы не стали.
    """
    package = product.find("package")
    if package is None:
        return []
    result: list[Characteristic] = []

    qty = package.find("qty")
    if qty is not None and (qty.text or "").strip():
        unit = dictionaries.units.get(_normalized_code(qty.get("unit")), "")
        result.append(
            Characteristic(
                name="Норма упаковки", value=f"{qty.text.strip()} {unit}".strip()
            )
        )

    sizes = [_millimetres(package.find(side)) for side in ("length", "width", "height")]
    if all(size is not None for size in sizes):
        result.append(
            Characteristic(name="Габариты упаковки", value=" × ".join(sizes) + " мм")
        )

    weight = package.find("weight")
    if weight is not None and (weight.text or "").strip():
        unit = dictionaries.units.get(_normalized_code(weight.get("unit")), "")
        result.append(
            Characteristic(
                name="Вес упаковки", value=f"{weight.text.strip()} {unit}".strip()
            )
        )
    return result


def _millimetres(side: ET.Element | None) -> str | None:
    """Метры выгрузки в миллиметры карточки: 0.147 → «147»."""
    if side is None or not (side.text or "").strip():
        return None
    if _normalized_code(side.get("unit")) != _METRE_CODE:
        return None
    value = _decimal(side.text)
    if value is None:
        return None
    millimetres = format(value * 1000, "f")
    # Обрезаем нули только в дробной части: у целого «280» они значащие.
    if "." in millimetres:
        millimetres = millimetres.rstrip("0").rstrip(".")
    return millimetres or "0"


def _product_text(product: ET.Element, kind: str) -> str:
    texts = product.find("texts")
    if texts is None:
        return ""
    for text in texts.findall("text"):
        if text.get("type") == kind:
            return (text.text or "").strip()
    return ""


def _description(product: ET.Element) -> str | None:
    """Описание и «Применение» — один текст карточки.

    Отдельного поля под «Применение» у товара нет, а `extra_info` занят
    статусом и ограничен 300 символами, тогда как это связный абзац.
    """
    parts = [_product_text(product, "descript"), _product_text(product, "application")]
    joined = "\n\n".join(part for part in parts if part)
    return joined or None


def _text_of_status(product: ET.Element, kind: str) -> str:
    statuses = product.find("statuses")
    if statuses is None:
        return ""
    for status in statuses.findall("status"):
        if status.get("type") == kind:
            return (status.text or "").strip()
    return ""


def _warranty(months_raw: str) -> str | None:
    """Гарантия в месяцах — в то, как её читают люди: 60 → «5 лет»."""
    if not months_raw.isdigit():
        return None
    months = int(months_raw)
    if months <= 0:
        return None
    if months % 12 == 0:
        return f"{months // 12} {_plural(months // 12, 'год', 'года', 'лет')}"
    return f"{months} {_plural(months, 'месяц', 'месяца', 'месяцев')}"


def _plural(count: int, one: str, few: str, many: str) -> str:
    if count % 10 == 1 and count % 100 != 11:
        return one
    if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
        return few
    return many


def _price(product: ET.Element) -> Decimal | None:
    prices = product.find("prices")
    if prices is None:
        return None
    for price in prices.findall("price"):
        if price.get("type") != _PRICE_TYPE:
            continue
        return _decimal(price.text)
    return None


def _quantity(product: ET.Element) -> Decimal | None:
    """Остаток `stock type="free"`. Его нет вовсе — товар «под заказ» (None)."""
    instock = product.find("instock")
    if instock is None:
        return None
    for stock in instock.findall("stock"):
        if stock.get("type") != "free":
            continue
        return _decimal(stock.text)
    return None


def _decimal(raw: str | None) -> Decimal | None:
    if raw is None or not raw.strip():
        return None
    try:
        return Decimal(raw.strip().replace(",", "."))
    except InvalidOperation:
        return None
