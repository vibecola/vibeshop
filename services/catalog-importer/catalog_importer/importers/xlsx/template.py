from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.protection import SheetProtection

from catalog_importer.importers.xlsx.meta import INSTRUCTION_SHEET, VERSION_ANCHOR
from catalog_importer.importers.xlsx.v1.common import (
    PHOTO_HEADER_RE,
    PHOTO_HEADERS,
    SYSTEM_HEADERS,
)
from catalog_importer.importers.xlsx.v1.products_sheet import PRODUCTS_SHEET

CURRENT_VERSION = 1
CHAR_PLACEHOLDER_COUNT = 5
MAX_PRODUCT_ROWS = 10000
COMMENT_WIDTH = 430
# Пределы api-server (`ProductBase` / `ImportProductItem`). Шаблон разрешал в
# «О товаре» 500 знаков при пределе 400: Excel такую строку пропускал, а импорт
# ронял её ошибкой. Расхождение стережёт тест `test_template_limits_match_api`.
ABOUT_MAX = 400
_TEXT_LIMITS: dict[str, int] = {
    "Название": 255,
    "Артикул": 100,
    "Артикул модели": 255,
    "Бренд": 255,
}
COMMENT_HEIGHT = 150

_HEADER_HELP: dict[str, str] = {
    "Артикул": (
        "Обязательное поле. Укажите код товара из вашей учетной системы, "
        "ценника или склада. Один и тот же код нельзя использовать дважды."
    ),
    "Артикул модели": (
        "Заполняйте, если несколько строк относятся к одной модели. Например, "
        "один диван в разных цветах или один товар в разных размерах."
    ),
    "Название": "Обязательное поле. Напишите понятное название товара.",
    "Категория": (
        "Укажите категорию товара: названием своей папки («Мебель/Диваны») или "
        "номером нашей категории в виде [#123]. Номер пишет выгрузка каталога — "
        "товар с ним ляжет прямо в эту категорию."
    ),
    "Бренд": "Укажите бренд или производителя. Если бренда нет, оставьте пустым.",
    "Цена": "Обязательное поле. Укажите текущую цену. Число не может быть меньше 0.",
    "Старая цена": (
        "Укажите цену до скидки, если хотите показать скидку. Если скидки нет, "
        "оставьте поле пустым."
    ),
    "Остаток": (
        "Сколько товара осталось. Пусто = вы не ведете учет остатков. "
        "0 = товара сейчас нет. Значение не может быть меньше 0."
    ),
    "Ед. измерения": "Выберите, как продается товар: штуки, метры, комплект и т.д.",
    **{
        f"Фото {i}": (
            "Вставьте ссылку на фото товара. Можно оставить пустым. "
            "Фото 1 лучше использовать для главного изображения."
        )
        for i in range(1, 9)
    },
    "Товар на заказ": "Выберите «да», если товар делают или привозят под заказ. Пусто = нет.",
    "Опубликовать": "Выберите «да», если товар должен быть виден покупателям. Пусто = да.",
    "О товаре": "Коротко объясните, что это за товар и для чего он нужен. До 400 символов.",
    "Комплектация": "Напишите, что входит в комплект. До 300 символов.",
    "Гарантия": "Напишите срок или условия гарантии. До 300 символов.",
    "Дополнительная информация": (
        "Добавьте важные детали, которые не вошли в другие поля. До 300 символов."
    ),
    "Описание": "Подробное описание товара. Можно оставить пустым.",
}

_COLUMN_WIDTHS: dict[str, float] = {
    "Артикул": 22,
    "Артикул модели": 22,
    "Название": 38,
    "Категория": 30,
    "Бренд": 22,
    "Цена": 16,
    "Старая цена": 16,
    "Остаток": 14,
    "Ед. измерения": 16,
    **{f"Фото {i}": 30 for i in range(1, 9)},
    "Товар на заказ": 18,
    "Опубликовать": 18,
    "О товаре": 34,
    "Комплектация": 34,
    "Гарантия": 34,
    "Дополнительная информация": 34,
    "Описание": 42,
}

_INSTRUCTION_BLOCKS: tuple[str, ...] = (
    "Как подготовить товары для загрузки в Благоустрой",
    "",
    "Заполните лист «Товары»: одна строка — один товар.",
    "",
    "Что нужно заполнить обязательно:",
    "  • «Артикул» — ваш код товара. Например: ART-001 или STUL-BLACK.",
    "  • «Название» — понятное название товара.",
    "  • «Цена» — текущая цена. Значение не может быть меньше 0.",
    "",
    "Что можно оставить пустым:",
    "  • «Старая цена» — нужна только для скидки.",
    "  • «Остаток» — оставьте пустым, если не ведете учет остатков.",
    "    Если товара нет, поставьте 0. Значение меньше 0 нельзя.",
    "  • «Ед. измерения» — выберите из списка, если товар продается не поштучно.",
    "  • «Фото 1» ... «Фото 8» — вставьте ссылки на фотографии товара.",
    "    «Фото 1» лучше использовать для главного изображения.",
    "    Нужно больше фото — добавьте колонки «Фото 9», «Фото 10» и так далее.",
    "  • «Товар на заказ» — выберите «да», если товар делают или привозят под заказ.",
    "    Если оставить пустым, считаем что товар не на заказ.",
    "  • «Опубликовать» — выберите «нет», если товар пока не должен быть виден.",
    "    Если оставить пустым, товар можно показывать покупателям.",
    "",
    "Категория:",
    "  • Напишите название своей папки, например «Мебель/Диваны». Один раз",
    "    выберите для неё нашу категорию — и все её товары попадут туда.",
    "  • Или укажите номер нашей категории: [#123]. Так пишет выгрузка каталога",
    "    для товаров, которым категорию выбрали вручную. Текст после скобки —",
    "    подсказка для вас, импорт берёт только номер.",
    "",
    "Как описать товар:",
    "  • «О товаре» — коротко объясните, что это за товар и зачем он нужен.",
    "  • «Комплектация» — что входит в коробку или поставку.",
    "  • «Гарантия» — срок и условия гарантии.",
    "  • «Дополнительная информация» — важные детали, которые не вошли выше.",
    "  • «О товаре» — до 400 символов; остальные блоки — до 300 символов.",
    "  • «Название», «Бренд», «Артикул модели» — до 255 символов, «Артикул» — до 100.",
    "",
    "Характеристики:",
    "  • Справа от «Описание» можно добавлять свои колонки.",
    "  • Название колонки — это название характеристики: «Цвет», «Размер»,",
    "    «Материал», «Мощность» и т.д.",
    "  • Благоустрой сам попробует определить ось вариации по товарам",
    "    с одинаковым «Артикул модели».",
    "  • В строке товара укажите значение. Если характеристики нет, оставьте ячейку пустой.",
)


def _comment(text: str, *, height: int = COMMENT_HEIGHT) -> Comment:
    comment = Comment(text, "Благоустрой")
    comment.width = COMMENT_WIDTH
    comment.height = height
    return comment


def _write_instruction(wb: Workbook) -> None:
    ws = wb.create_sheet(INSTRUCTION_SHEET)
    ws.column_dimensions["A"].width = 70
    ws.column_dimensions["B"].width = 12
    bold = Font(bold=True)
    for idx, text in enumerate(_INSTRUCTION_BLOCKS, start=1):
        cell = ws.cell(row=idx, column=1, value=text)
        if idx == 1:
            cell.font = Font(bold=True, size=14)
        elif text and not text.startswith(" "):
            cell.font = bold
        cell.alignment = Alignment(wrap_text=True)

    anchor_row = len(_INSTRUCTION_BLOCKS) + 2
    ws.cell(row=anchor_row, column=1, value=VERSION_ANCHOR).font = bold
    ws.cell(row=anchor_row, column=2, value=CURRENT_VERSION)

    ws.protection = SheetProtection(sheet=True)


def _header_help(name: str) -> str:
    if PHOTO_HEADER_RE.match(name):
        return _HEADER_HELP[PHOTO_HEADERS[0]]
    return _HEADER_HELP[name]


def _column_width(name: str) -> float:
    if PHOTO_HEADER_RE.match(name):
        return _COLUMN_WIDTHS[PHOTO_HEADERS[0]]
    return _COLUMN_WIDTHS[name]


def product_headers(*, extra_photos: int = 0) -> tuple[str, ...]:
    """Системные колонки листа «Товары».

    `extra_photos` — колонки «Фото 9» и дальше, сразу за «Фото 8».
    """
    headers: list[str] = []
    for name in SYSTEM_HEADERS:
        headers.append(name)
        if name == PHOTO_HEADERS[-1]:
            first = len(PHOTO_HEADERS) + 1
            headers.extend(f"Фото {n}" for n in range(first, first + extra_photos))
    return tuple(headers)


def _write_products(
    wb: Workbook,
    *,
    headers: tuple[str, ...] = SYSTEM_HEADERS,
    characteristics: list[str] | None = None,
    rows_count: int = 0,
):
    """Лист «Товары»: шапка, подсказки и проверки ввода.

    Без `characteristics` — пустой шаблон с колонками-заготовками. С ними —
    выгрузка: колонки называются по характеристикам товаров. Проверки ввода
    тянутся до `MAX_PRODUCT_ROWS` строк или дальше, если строк больше.
    """
    ws = wb.create_sheet(PRODUCTS_SHEET)
    header_font = Font(bold=True)
    header_fill = PatternFill("solid", fgColor="DDDDDD")
    char_fill = PatternFill("solid", fgColor="FFF2CC")
    error_fill = PatternFill("solid", fgColor="FCE4EC")
    last_row = max(MAX_PRODUCT_ROWS, rows_count + 1)

    for col, name in enumerate(headers, start=1):
        c = ws.cell(row=1, column=col, value=name)
        c.font = header_font
        c.fill = header_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.comment = _comment(_header_help(name))
        ws.column_dimensions[c.column_letter].width = _column_width(name)

    start = len(headers) + 1
    if characteristics is None:
        char_headers = [f"Характеристика {i + 1}" for i in range(CHAR_PLACEHOLDER_COUNT)]
        char_help = (
            "Переименуйте эту колонку, например в «Цвет», «Размер» или «Материал». "
            "В строке товара укажите значение характеристики. "
            "Если характеристики нет, оставьте ячейку пустой."
        )
    else:
        char_headers = characteristics
        char_help = (
            "Характеристика товара. Значение можно изменить, пустая ячейка — "
            "характеристики у товара нет. Новую характеристику добавьте колонкой справа."
        )
    for i, name in enumerate(char_headers):
        c = ws.cell(row=1, column=start + i, value=name)
        c.font = header_font
        c.fill = char_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.comment = _comment(char_help)
        ws.column_dimensions[c.column_letter].width = 24

    ws.row_dimensions[1].height = 42
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    def _col_letter(header: str) -> str:
        return ws.cell(row=1, column=headers.index(header) + 1).column_letter

    yes_no = DataValidation(type="list", formula1='"да,нет"', allow_blank=True)
    yes_no.error = "Выберите «да» или «нет» из списка."
    yes_no.errorTitle = "Неверное значение"
    yes_no.prompt = "Выберите «да» или «нет». Можно оставить пустым."
    yes_no.promptTitle = "Да/нет"
    yes_no.showErrorMessage = True
    yes_no.showInputMessage = True
    for header in ("Товар на заказ", "Опубликовать"):
        yes_no.add(f"{_col_letter(header)}2:{_col_letter(header)}{last_row}")
    ws.add_data_validation(yes_no)

    units = DataValidation(
        type="list",
        formula1='"шт,м2,п.м.,компл,упак,кг,л"',
        allow_blank=True,
    )
    units.error = "Выберите значение из списка или оставьте поле пустым."
    units.errorTitle = "Проверьте единицу измерения"
    units.showErrorMessage = True
    units.add(f"{_col_letter('Ед. измерения')}2:{_col_letter('Ед. измерения')}{last_row}")
    ws.add_data_validation(units)

    for header in ("Цена", "Старая цена", "Остаток"):
        dv = DataValidation(
            type="decimal",
            operator="greaterThanOrEqual",
            formula1="0",
            allow_blank=header != "Цена",
        )
        dv.error = f"В поле «{header}» можно указать только число от 0 и выше."
        dv.errorTitle = "Проверьте число"
        dv.showErrorMessage = True
        dv.add(f"{_col_letter(header)}2:{_col_letter(header)}{last_row}")
        ws.add_data_validation(dv)

    dv_about = DataValidation(
        type="textLength",
        operator="lessThanOrEqual",
        formula1=str(ABOUT_MAX),
        allow_blank=True,
    )
    dv_about.error = f"Сократите поле «О товаре» до {ABOUT_MAX} символов."
    dv_about.errorTitle = "Текст слишком длинный"
    dv_about.showErrorMessage = True
    dv_about.add(f"{_col_letter('О товаре')}2:{_col_letter('О товаре')}{last_row}")
    ws.add_data_validation(dv_about)

    for header in ("Комплектация", "Гарантия", "Дополнительная информация"):
        dv = DataValidation(
            type="textLength",
            operator="lessThanOrEqual",
            formula1="300",
            allow_blank=True,
        )
        dv.error = f"Сократите поле «{header}» до 300 символов."
        dv.errorTitle = "Текст слишком длинный"
        dv.showErrorMessage = True
        dv.add(f"{_col_letter(header)}2:{_col_letter(header)}{last_row}")
        ws.add_data_validation(dv)

    for header, limit in _TEXT_LIMITS.items():
        dv = DataValidation(
            type="textLength",
            operator="lessThanOrEqual",
            formula1=str(limit),
            allow_blank=header != "Название",
        )
        dv.error = f"Сократите поле «{header}» до {limit} символов."
        dv.errorTitle = "Текст слишком длинный"
        dv.showErrorMessage = True
        dv.add(f"{_col_letter(header)}2:{_col_letter(header)}{last_row}")
        ws.add_data_validation(dv)

    sku_col = _col_letter("Артикул")
    ws.conditional_formatting.add(
        f"{sku_col}2:{sku_col}{last_row}",
        FormulaRule(
            formula=[f'AND({sku_col}2<>"",COUNTIF(${sku_col}:${sku_col},{sku_col}2)>1)'],
            fill=error_fill,
        ),
    )
    return ws


def build_template(path: str | Path) -> None:
    wb = Workbook()
    wb.remove(wb.active)
    _write_instruction(wb)
    _write_products(wb)
    wb.save(str(path))
