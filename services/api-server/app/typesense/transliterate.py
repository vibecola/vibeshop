"""Транслитерация ключей атрибутов товаров для имён полей Typesense."""

# Словарь известных ключей из БД → имена полей (attr_*)
KNOWN_ATTRS: dict[str, str] = {
    "Цвет":          "attr_tsvet",
    "Стиль":         "attr_stil",
    "Размер":        "attr_razmer",
    "Коллекция":     "attr_kollektsiya",
    "Поверхность":   "attr_poverkhnost",
    "Производитель": "attr_proizvoditel",
    "Страна":        "attr_strana",
    "Материал":      "attr_material",
    "Тип":           "attr_tip",
    "Форма":         "attr_forma",
    "Механизм":      "attr_mekhanizm",
    "Бренд":         "attr_brend",
    "Ширина":        "attr_shirina",
    "Высота":        "attr_vysota",
    "Глубина":       "attr_glubina",
    "Вес":           "attr_ves",
}

# Обратный маппинг: поле → читаемое название (для фронтенда)
FIELD_TO_LABEL: dict[str, str] = {v: k for k, v in KNOWN_ATTRS.items()}

_TRANSLIT: dict[str, str] = {
    'а': 'a',  'б': 'b',  'в': 'v',  'г': 'g',  'д': 'd',
    'е': 'e',  'ё': 'yo', 'ж': 'zh', 'з': 'z',  'и': 'i',
    'й': 'y',  'к': 'k',  'л': 'l',  'м': 'm',  'н': 'n',
    'о': 'o',  'п': 'p',  'р': 'r',  'с': 's',  'т': 't',
    'у': 'u',  'ф': 'f',  'х': 'kh', 'ц': 'ts', 'ч': 'ch',
    'ш': 'sh', 'щ': 'shch','ъ': '',  'ы': 'y',  'ь': '',
    'э': 'e',  'ю': 'yu', 'я': 'ya',
    'А': 'a',  'Б': 'b',  'В': 'v',  'Г': 'g',  'Д': 'd',
    'Е': 'e',  'Ё': 'yo', 'Ж': 'zh', 'З': 'z',  'И': 'i',
    'Й': 'y',  'К': 'k',  'Л': 'l',  'М': 'm',  'Н': 'n',
    'О': 'o',  'П': 'p',  'Р': 'r',  'С': 's',  'Т': 't',
    'У': 'u',  'Ф': 'f',  'Х': 'kh', 'Ц': 'ts', 'Ч': 'ch',
    'Ш': 'sh', 'Щ': 'shch','Ъ': '',  'Ы': 'y',  'Ь': '',
    'Э': 'e',  'Ю': 'yu', 'Я': 'ya',
    ' ': '_',  '-': '_',
}


def attr_key_to_field(name: str) -> str:
    """
    Название атрибута → имя поля Typesense с префиксом attr_.
    Сначала проверяет словарь известных ключей, затем транслитерирует.
    """
    if name in KNOWN_ATTRS:
        return KNOWN_ATTRS[name]
    translit = ''.join(_TRANSLIT.get(c, c) for c in name)
    clean = ''.join(c for c in translit if c.isalnum() or c == '_').lower()
    return f"attr_{clean}" if clean else "attr_unknown"


def _values(value) -> list:
    """Значения одной характеристики из search_attributes.

    Индексатор товаров присылает {"v": [...], "n": [...]} (sync._SEARCH_ATTRIBUTES_SQL),
    проекты и старые строки — строку или список.
    """
    if isinstance(value, dict):
        return list(value.get("v") or [])
    if isinstance(value, list):
        return value
    return [] if value is None else [value]


def build_attr_fields(search_attributes: dict | None) -> dict[str, str]:
    """
    Разворачивает атрибуты в flat-поля для Typesense.

    Вход:  {"Цвет": "Серый"}, {"Цвет": ["Серый", "Белый"]} или {"Цвет": {"v": [...], "n": [...]}}
    Выход: {"attr_tsvet": "Серый"}

    Первое значение строкой — так attr_* читают выпущенные сборки приложения
    (`this['attr_brend']?.toString()`), массив показал бы им «[Серый]».
    Все значения и числа — в build_filter_fields.
    """
    if not search_attributes:
        return {}
    result = {}
    for key, value in search_attributes.items():
        field_name = attr_key_to_field(key)
        values = _values(value)
        str_value = str(values[0]) if values and values[0] is not None else None
        if str_value:
            result[field_name] = str_value
    return result


FILTER_PREFIX = "f_"
NUMERIC_FILTER_PREFIX = "fn_"


def filter_field(name: str, numeric: bool = False) -> str:
    """Поле фильтра в Typesense: f_* — все значения строками, fn_* — числа."""
    base = attr_key_to_field(name).removeprefix("attr_")
    return (NUMERIC_FILTER_PREFIX if numeric else FILTER_PREFIX) + base


def build_filter_fields(search_attributes: dict | None) -> dict[str, list]:
    """Поля фильтров (NEC-452): все значения характеристики, а не первое.

    f_<имя> — string[] для галочек и фасетов; fn_<имя> — float[] из numeric_value
    для фильтра «от–до», только у числовых характеристик. Другой префикс, а не
    attr_*: выпущенные сборки перебирают все attr_* ключи и показывают их на
    карточке строкой.
    """
    if not search_attributes:
        return {}
    result: dict[str, list] = {}
    for key, value in search_attributes.items():
        strings = [str(v) for v in _values(value) if v is not None and str(v).strip()]
        if strings:
            field = result.setdefault(filter_field(key), [])
            field.extend(v for v in strings if v not in field)
        numbers = value.get("n") if isinstance(value, dict) else None
        if numbers:
            field = result.setdefault(filter_field(key, numeric=True), [])
            field.extend(n for n in (float(x) for x in numbers if x is not None) if n not in field)
    return result
