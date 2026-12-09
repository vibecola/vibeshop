import re
from decimal import Decimal, InvalidOperation
from typing import Any

# Канонические системные заголовки (порядок важен для шаблона).
PHOTO_HEADERS: tuple[str, ...] = tuple(f"Фото {i}" for i in range(1, 9))

SYSTEM_HEADERS: tuple[str, ...] = (
    "Артикул",
    "Артикул модели",
    "Название",
    "Категория",
    "Бренд",
    "Цена",
    "Старая цена",
    "Остаток",
    "Ед. измерения",
    *PHOTO_HEADERS,
    "Товар на заказ",
    "Опубликовать",
    "О товаре",
    "Комплектация",
    "Гарантия",
    "Дополнительная информация",
    "Описание",
)

# Колонки фото сверх восьми шаблонных. Выгрузка каталога пишет столько, сколько
# фото у товара: иначе после загрузки файла обратно у товара осталось бы восемь
# и девятое исчезло бы молча. Без этого правила «Фото 9» стало бы
# характеристикой.
PHOTO_HEADER_RE = re.compile(r"^Фото (\d+)$")

# Пометка категории по номеру: `[#42] Мебель / Диваны`. Текст после скобки —
# только для человека, импорт берёт номер. Голое число пометкой не считается:
# «2024» бывает и настоящим названием папки поставщика.
CATEGORY_ID_PREFIX = "[#"
_CATEGORY_ID_RE = re.compile(r"^\[#\s*(\d{1,9})\s*\]")


def format_category_id(category_id: int, path: str | None = None) -> str:
    """Ячейка «Категория» с пометкой номера — обратная к `parse_category_id`."""
    marker = f"{CATEGORY_ID_PREFIX}{category_id}]"
    return f"{marker} {path}" if path else marker


def parse_category_id(value: Any) -> int | None:
    """Номер категории из пометки `[#id]`; None — пометки нет, это папка.

    Ячейка, начатая с `[#`, но без номера, — ошибка, а не папка: человек явно
    хотел указать категорию, и папка «[#диваны]» его бы только запутала.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text.startswith(CATEGORY_ID_PREFIX):
        return None
    match = _CATEGORY_ID_RE.match(text)
    if match is None or int(match.group(1)) < 1:
        raise ValueError(
            f"пометка категории должна быть вида [#123], получено: {text[:40]!r}"
        )
    return int(match.group(1))


class MissingValueError(ValueError):
    """Значение не заполнено — в отличие от заполненного неправильно.

    Кодам причин (`ParseIssue.code`) надо отличать «цену не проставили» от
    «в цене написано не число»: у первого есть выход через правило источника
    («цена лежит в другом поле»), у второго его нет, там всегда правка в
    выгрузке. Различие живёт в типе, а не в тексте сообщения: по тексту его
    уже ловили, и правка формулировки ломала разбор задним числом.

    Наследуется от ValueError, поэтому все существующие `except ValueError`
    продолжают работать и знать о новом типе не обязаны.
    """


_YES = {"да", "yes", "true", "1", "+"}
_NO = {"нет", "no", "false", "0", "-"}


def normalize_header(value: Any) -> str:
    """Нормализует значение заголовка: None → "", иначе str().strip()."""
    if value is None:
        return ""
    return str(value).strip()


def parse_required_str(value: Any) -> str:
    """Возвращает stripped строку; поднимает ValueError если пусто или None."""
    if value is None:
        raise MissingValueError("значение пусто")
    s = str(value).strip()
    if not s:
        raise MissingValueError("значение пусто")
    return s


def parse_optional_str(value: Any) -> str | None:
    """Возвращает stripped строку или None если пусто/None."""
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def parse_yesno(value: Any) -> bool | None:
    """Парсит булево значение ячейки.

    Возвращает True, False или None (пустая ячейка).
    Поднимает ValueError для нераспознанных значений.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        s = str(int(value)) if value == int(value) else str(value)
    else:
        s = str(value).strip().lower()
    if not s:
        return None
    if s in _YES:
        return True
    if s in _NO:
        return False
    raise ValueError(f"ожидалось да/нет, получено: {value!r}")


def parse_decimal(value: Any) -> Decimal:
    """Парсит числовое значение цены в Decimal.

    Принимает int, float, str (с запятой или точкой как разделителем,
    с обычными и неразрывными пробелами как разделителями тысяч).
    Поднимает ValueError для пустых, отрицательных или нечисловых значений.
    Bool намеренно отклоняется.
    """
    if value is None:
        raise MissingValueError("цена пуста")
    if isinstance(value, bool):
        raise ValueError("цена не число")
    if isinstance(value, (int, float)):
        d = Decimal(str(value))
    else:
        s = str(value).strip()
        if not s:
            raise MissingValueError("цена пуста")
        # Убираем обычные пробелы, неразрывные пробелы (\xa0), заменяем запятую на точку
        s = s.replace("\xa0", "").replace(" ", "").replace(",", ".")
        try:
            d = Decimal(s)
        except InvalidOperation as exc:
            raise ValueError(f"цена не число: {value!r}") from exc
    if d < 0:
        raise ValueError(f"цена отрицательная: {value!r}")
    return d


def parse_optional_decimal(value: Any, *, field_name: str) -> Decimal | None:
    """Парсит необязательное неотрицательное Decimal-значение."""
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        return parse_decimal(value)
    except ValueError as exc:
        raise ValueError(f"{field_name}: {exc}") from exc
