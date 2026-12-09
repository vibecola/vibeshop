"""Выгрузка каталога компании в официальный шаблон.

Файл такой, чтобы его можно было поправить и загрузить обратно: те же лист,
колонки и проверки ввода, что у пустого шаблона (`template.py`), плюс строки
товаров. Главное здесь — колонка «Категория»:

* товар, чья категория идёт от папки поставщика (или папка ещё ждёт категории),
  выгружается названием папки. После загрузки он остаётся в папке и следует за
  её сопоставлением — перенос папки в другую категорию переносит и его;
* товар, которому категорию выбрал человек, выгружается пометкой
  `[#id] Путь`, и импорт ставит ему ровно эту категорию.

Колонки «Фото 9» и дальше добавляются, когда фото у товара больше восьми:
иначе после обратной загрузки лишние исчезли бы молча.
"""

from __future__ import annotations

import io
from collections import Counter
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

from catalog_importer.importers.common.category_path import (
    PATH_SEP,
    normalize_path,
    slash_path_to_raw,
)
from catalog_importer.importers.xlsx.template import (
    _write_instruction,
    _write_products,
    product_headers,
)
from catalog_importer.importers.xlsx.v1.common import (
    PHOTO_HEADER_RE,
    PHOTO_HEADERS,
    SYSTEM_HEADERS,
    format_category_id,
)


def folder_cell(norm: str, raw: str | None) -> str:
    """Папка поставщика в виде, который шаблон читает обратно: сегменты через «/».

    Написание берётся из сопоставлений (`source_path_raw`); если его там нет,
    годится и сам ключ — он нормализуется в себя же.
    """
    return "/".join((raw or norm).split(PATH_SEP))


def folder_roundtrips(cell: str, norm: str) -> bool:
    """Вернётся ли товар в ту же папку, если загрузить эту ячейку обратно.

    Не вернётся, когда в названии сегмента есть «/»: фид так назвать папку мог
    («Краски/Лаки»), а шаблон режет путь по «/» и получит другую папку.
    """
    raw = slash_path_to_raw(cell)
    return raw is not None and normalize_path(raw) == norm


def category_cell(
    product: Mapping[str, Any],
    folders: Mapping[str, str],
    paths: Mapping[int, str],
) -> str | None:
    category_id = product.get("category_id")
    norm = product.get("source_category_norm")
    folder = folder_cell(norm, folders.get(norm)) if norm else None
    if category_id is None:
        # Ждёт категории: кроме папки, писать нечего.
        return folder
    if (
        product.get("category_source") == "import"
        and folder is not None
        and folder_roundtrips(folder, norm)
    ):
        return folder
    return format_category_id(category_id, paths.get(category_id))


def group_cell(product: Mapping[str, Any]) -> str | None:
    """«Артикул модели»: что связывает варианты одной группы при загрузке.

    Пусто, когда товар в группе один и ключ совпадает с артикулом — импорт
    возьмёт артикул сам. Группе, заведённой руками, ключа импорта не досталось;
    у неё он выдумывается из номера, иначе её варианты разъехались бы по
    отдельным группам.
    """
    key = product.get("import_group_key")
    single = int(product.get("group_size") or 1) <= 1
    if key:
        return None if single and key == product.get("sku") else key
    return None if single else f"группа-{product['group_id']}"


def _clean(value: Any) -> Any:
    """Текст без символов, которых не бывает в xlsx.

    Один управляющий символ в описании (они приезжают из фидов и из вставки в
    кабинете) ронял `IllegalCharacterError` — и с ним выгрузку всего каталога.
    """
    if isinstance(value, str):
        return ILLEGAL_CHARACTERS_RE.sub("", value)
    return value


def _yes_no(value: bool | None) -> str | None:
    if value is None:
        return None
    return "да" if value else "нет"


def _publish_cell(product: Mapping[str, Any]) -> str | None:
    """«Опубликовать»: «нет» — только когда черновиком товар сделал человек.

    Товар без фото — черновик поневоле: импорт публикует после первого фото.
    С «нет» в файле он остался бы черновиком и после того, как в файл впишут
    ссылки на фото, — а вписывают их ровно затем, чтобы товар вышел. Пустая
    ячейка читается как «да».
    """
    if not product.get("is_published") and not product.get("images"):
        return None
    return _yes_no(product.get("is_published"))


def _number(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


def characteristic_header(name: str) -> str:
    """Заголовок колонки характеристики.

    Характеристика с именем системной колонки («Бренд», «Фото 9») при загрузке
    стала бы системной. Суффикс «!» разбор отрезает и читает колонку как
    характеристику (без принудительной оси) — тем же способом, каким это
    делает человек в шаблоне.
    """
    if name in SYSTEM_HEADERS or PHOTO_HEADER_RE.match(name):
        return f"{name}!"
    return name


def characteristic_names(products: list[Mapping[str, Any]]) -> list[str]:
    """Колонки характеристик: сначала частые, при равенстве — по алфавиту."""
    counts: Counter[str] = Counter()
    for product in products:
        for attribute in product.get("attributes") or ():
            counts[attribute["name"]] += 1
    return sorted(counts, key=lambda name: (-counts[name], name))


def build_export(
    products: list[Mapping[str, Any]],
    *,
    folders: Mapping[str, str],
    paths: Mapping[int, str],
) -> bytes:
    """Собрать .xlsx из товаров страниц `/internal/import/products/export`.

    `folders` — `{ключ папки: написание поставщика}`, `paths` — `{id категории:
    «Корень / … / Лист»}`. Товары без артикула в файл не попадают — загрузить их
    обратно нечем; сколько таких, вызывающий считает сам.
    """
    rows = [product for product in products if product.get("sku")]
    max_photos = max((len(product.get("images") or ()) for product in rows), default=0)
    headers = product_headers(extra_photos=max(0, max_photos - len(PHOTO_HEADERS)))
    characteristics = characteristic_names(rows)

    cells = [(category_cell(product, folders, paths), product) for product in rows]
    # Рядом то, что лежит в одной категории, варианты группы — подряд.
    # Без категории — в конце.
    cells.sort(key=lambda item: (
        item[0] is None, item[0] or "", item[1]["group_id"], item[1]["id"],
    ))

    wb = Workbook()
    wb.remove(wb.active)
    _write_instruction(wb)
    ws = _write_products(
        wb,
        headers=headers,
        characteristics=[characteristic_header(name) for name in characteristics],
        rows_count=len(cells),
    )
    column = {name: idx for idx, name in enumerate(headers)}
    char_start = len(headers)
    char_column = {name: char_start + idx for idx, name in enumerate(characteristics)}
    photo_columns = [idx for name, idx in column.items() if name.startswith("Фото ")]
    width = len(headers) + len(characteristics)

    # Номер строки считаем сами: `ws.max_row` перебирает лист, и на каждой
    # строке это квадрат — 3900 товаров собирались три минуты вместо пяти секунд.
    for row_number, (category, product) in enumerate(cells, start=2):
        values: list[Any] = [None] * width
        values[column["Артикул"]] = product["sku"]
        values[column["Артикул модели"]] = group_cell(product)
        values[column["Название"]] = product.get("name")
        values[column["Категория"]] = category
        values[column["Бренд"]] = product.get("brand")
        values[column["Цена"]] = _number(product.get("price"))
        values[column["Старая цена"]] = _number(product.get("old_price"))
        values[column["Остаток"]] = _number(product.get("quantity"))
        values[column["Ед. измерения"]] = product.get("unit")
        for idx, url in zip(photo_columns, product.get("images") or ()):
            values[idx] = url
        values[column["Товар на заказ"]] = _yes_no(product.get("is_custom"))
        values[column["Опубликовать"]] = _publish_cell(product)
        values[column["О товаре"]] = product.get("about_product")
        values[column["Комплектация"]] = product.get("equipment")
        values[column["Гарантия"]] = product.get("warranty")
        values[column["Дополнительная информация"]] = product.get("extra_info")
        values[column["Описание"]] = product.get("description")
        for attribute in product.get("attributes") or ():
            values[char_column[attribute["name"]]] = attribute["value"]
        values = [_clean(value) for value in values]
        ws.append(values)
        # Текст, начатый с «=», openpyxl записал бы формулой: при чтении на её
        # месте пусто (название пропало бы), а в Excel она исполнилась бы —
        # название товара пишет поставщик, открывает файл наш сотрудник.
        for index, value in enumerate(values, start=1):
            if isinstance(value, str) and value.startswith("="):
                ws.cell(row=row_number, column=index).data_type = "s"

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
