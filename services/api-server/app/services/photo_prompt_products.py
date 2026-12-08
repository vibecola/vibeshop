"""Описание товара для промпта генерации фото.

Название товара из каталога модели почти ничего не говорит: «НМ Д/КУХНИ FACTORY -
013.16 (401647)» не сообщает ни что это, ни какого оно размера. Здесь из
категории и атрибутов собирается строка, по которой товар можно поставить в
сцену в настоящем масштабе.

Чистые функции без БД: строки приносит
PhotoGenerationRepository.get_product_prompt_facts.
"""

import re
from dataclasses import dataclass

# Глобальные id атрибутов каталога (mydb.attributes). Берём только те, у которых
# единица измерения видна в названии: «Габариты» и «Длина» без единицы хранят у
# разных поставщиков то упаковку, то метры рулона.
ATTR_LENGTH_MM = 88
ATTR_WIDTH_MM = 89
ATTR_HEIGHT_MM = 780
ATTR_WIDTH_CM = 1256
ATTR_DEPTH_CM = 1253
ATTR_HEIGHT_CM = 1252
ATTR_ROLL_SIZE = 1105
ATTR_PIECE_SIZE_MM = 1086
ATTR_COLOR = 53
ATTR_MATERIAL = 967

PROMPT_ATTRIBUTE_IDS = (
    ATTR_LENGTH_MM,
    ATTR_WIDTH_MM,
    ATTR_HEIGHT_MM,
    ATTR_WIDTH_CM,
    ATTR_DEPTH_CM,
    ATTR_HEIGHT_CM,
    ATTR_ROLL_SIZE,
    ATTR_PIECE_SIZE_MM,
    ATTR_COLOR,
    ATTR_MATERIAL,
)

# Больше шести метров в комнате не бывает ни у мебели, ни у плитки: такое
# значение — ошибка фида, и неверный размер хуже отсутствующего.
_MAX_CM = 600.0
_MIN_CM = 0.5

_ROLL_SIZE_RE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*[xх×*]\s*(\d+(?:[.,]\d+)?)\s*$", re.IGNORECASE)
_FREE_TEXT_LIMIT = 60


@dataclass(frozen=True)
class ProductPromptInfo:
    """Товар в том виде, в каком он попадает в промпт."""

    description: str
    is_surface: bool
    has_size: bool


def parse_number(raw: str | None) -> float | None:
    """Число из значения атрибута: «2 430», «1,06», «670»."""
    if raw is None:
        return None
    # Неразрывный и тонкие пробелы поставщики ставят как разделитель тысяч.
    text = re.sub(r"[\s   ]", "", str(raw)).replace(",", ".")
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value > 0 else None


def _fmt(value: float) -> str:
    return f"{round(value, 1):g}"


def _first(attributes: dict[int, list[str]], attribute_id: int) -> str | None:
    values = attributes.get(attribute_id) or []
    return values[0] if values else None


def _mm_dimensions(attributes: dict[int, list[str]]) -> dict[str, float]:
    """Длина/ширина/высота из миллиметровых колонок, в сантиметрах."""
    result: dict[str, float] = {}
    for label, attribute_id in (
        ("length", ATTR_LENGTH_MM),
        ("width", ATTR_WIDTH_MM),
        ("height", ATTR_HEIGHT_MM),
    ):
        value = parse_number(_first(attributes, attribute_id))
        if value is None:
            continue
        cm = value / 10
        if _MIN_CM <= cm <= _MAX_CM:
            result[label] = cm
    return result


def _cm_dimensions(attributes: dict[int, list[str]]) -> dict[str, float]:
    """Ширина/глубина/высота из сантиметровых колонок, в сантиметрах.

    Часть поставщиков пишет под подписью «см» миллиметры: кухонный гарнитур
    приходит как 4 365 × 600 × 2 430, тумба как 580 × 460 × 580. Отличаем так:
    если самое большое значение больше трёх метров, а самое маленькое не меньше
    метра, то в сантиметрах это предмет, у которого даже глубина больше метра
    при длине за три, — для мебели такого не бывает, значит это миллиметры.
    Честный диван 320 × 100 × 90 см правило не трогает: у него есть сторона
    короче метра.
    """
    raw: dict[str, float] = {}
    for label, attribute_id in (
        ("width", ATTR_WIDTH_CM),
        ("depth", ATTR_DEPTH_CM),
        ("height", ATTR_HEIGHT_CM),
    ):
        value = parse_number(_first(attributes, attribute_id))
        if value is not None:
            raw[label] = value
    if not raw:
        return {}
    if max(raw.values()) > 300 and min(raw.values()) >= 100:
        raw = {label: value / 10 for label, value in raw.items()}
    # Один выпавший за границы размер обесценивает весь набор: непонятно, в
    # каких единицах остальные.
    if any(not (_MIN_CM <= value <= _MAX_CM) for value in raw.values()):
        return {}
    return raw


def _object_size(attributes: dict[int, list[str]]) -> str | None:
    dimensions = _cm_dimensions(attributes) or _mm_dimensions(attributes)
    if not dimensions:
        return None
    return ", ".join(f"{label} {_fmt(value)} cm" for label, value in dimensions.items())


def _surface_size(attributes: dict[int, list[str]]) -> str | None:
    roll = _first(attributes, ATTR_ROLL_SIZE)
    if roll:
        match = _ROLL_SIZE_RE.match(roll)
        if match:
            width, length = (part.replace(",", ".") for part in match.groups())
            return f"roll {width} m wide, {length} m long"

    piece = _mm_dimensions(attributes)
    # «Высота» у плитки и панели — это толщина, масштаб рисунка она не задаёт.
    if "length" in piece and "width" in piece:
        return f"one piece {_fmt(piece['length'])} × {_fmt(piece['width'])} cm"

    free = _first(attributes, ATTR_PIECE_SIZE_MM)
    if free:
        return f"piece size in mm: {free.strip()[:_FREE_TEXT_LIMIT]}"
    return None


def describe_product(facts: dict, surface_category_ids: frozenset[int]) -> ProductPromptInfo:
    """Строка товара для промпта и то, материал это или предмет.

    facts — элемент из get_product_prompt_facts: name, category_id,
    category_name, attributes {attribute_id: [display_value, ...]}.
    """
    attributes: dict[int, list[str]] = facts.get("attributes") or {}
    is_surface = facts.get("category_id") in surface_category_ids

    size = _surface_size(attributes) if is_surface else _object_size(attributes)

    details: list[str] = []
    if size:
        details.append(f"size: {size}")
    color = _first(attributes, ATTR_COLOR)
    if color:
        details.append(f"colour: {color.strip()[:_FREE_TEXT_LIMIT]}")
    material = _first(attributes, ATTR_MATERIAL)
    if material:
        details.append(f"material: {material.strip()[:_FREE_TEXT_LIMIT]}")

    name = str(facts.get("name") or "").strip()
    category = str(facts.get("category_name") or "").strip()
    head = f"{category} «{name}»" if category else f"«{name}»"
    description = f"{head} ({'; '.join(details)})" if details else head
    kind = "[SURFACE MATERIAL]" if is_surface else "[OBJECT]"
    return ProductPromptInfo(
        description=f"{kind} {description}",
        is_surface=is_surface,
        has_size=size is not None,
    )


def format_room_dimensions(
    *,
    length_m: float | None,
    width_m: float | None,
    height_m: float | None,
) -> str | None:
    """«floor 4.2 × 3.1 m, ceiling height 2.7 m» из того, что прислал клиент."""
    parts: list[str] = []
    if length_m and width_m:
        parts.append(f"floor {_fmt(length_m)} × {_fmt(width_m)} m")
    if height_m:
        parts.append(f"ceiling height {_fmt(height_m)} m")
    return ", ".join(parts) or None
