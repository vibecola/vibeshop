"""Единицы измерения в именах характеристик поставщиков (NEC-590).

«Ширина, мм», «Ширина (см)» и «Ширина, см» — одна величина под тремя именами.
Здесь только подсказка для очереди имён и множитель по умолчанию: решение о
том, что имя — наша характеристика, принимает нейронка или человек, а сам
пересчёт значения делает база (`mydb.attr_convert_value`, миграция 198).
"""

import re
from decimal import Decimal

# единица → (величина, сколько в ней базовых единиц)
_UNITS: dict[str, tuple[str, Decimal]] = {
    "мм": ("length", Decimal(1)),
    "mm": ("length", Decimal(1)),
    "см": ("length", Decimal(10)),
    "cm": ("length", Decimal(10)),
    "дм": ("length", Decimal(100)),
    "м": ("length", Decimal(1000)),
    "m": ("length", Decimal(1000)),
    "г": ("mass", Decimal(1)),
    "гр": ("mass", Decimal(1)),
    "кг": ("mass", Decimal(1000)),
    "kg": ("mass", Decimal(1000)),
    "мл": ("volume", Decimal(1)),
    "л": ("volume", Decimal(1000)),
    "вт": ("power", Decimal(1)),
    "w": ("power", Decimal(1)),
    "квт": ("power", Decimal(1000)),
    "kw": ("power", Decimal(1000)),
    "в": ("voltage", Decimal(1)),
    "v": ("voltage", Decimal(1)),
    "к": ("temperature", Decimal(1)),
    "k": ("temperature", Decimal(1)),
    "лм": ("flux", Decimal(1)),
    "lm": ("flux", Decimal(1)),
}

# «Ширина, мм», «Ширина (см)», «Высота max(мм)», «Мощность (w)».
_NAME_WITH_UNIT = re.compile(
    r"^(?P<base>.+?)\s*(?:,\s*(?P<comma>[^\s,()]+)|\(\s*(?P<paren>[^\s()]+)\s*\))\s*$"
)


def _norm(unit: str) -> str:
    return unit.strip().rstrip(".").lower()


def unit_factor(source_unit: str | None, target_unit: str | None) -> Decimal | None:
    """На что умножить число в `source_unit`, чтобы получить его в `target_unit`.

    None — единицы незнакомы или это разные величины: множитель должен назвать
    тот, кто решает.
    """
    if not source_unit or not target_unit:
        return None
    source = _UNITS.get(_norm(source_unit))
    target = _UNITS.get(_norm(target_unit))
    if source is None or target is None or source[0] != target[0]:
        return None
    return source[1] / target[1]


def split_unit(name: str) -> tuple[str, str] | None:
    """«Ширина (см)» → («Ширина», «см»); None, если знакомой единицы в имени нет."""
    m = _NAME_WITH_UNIT.match(name.strip())
    if m is None:
        return None
    unit = m.group("comma") or m.group("paren")
    if _norm(unit) not in _UNITS:
        return None
    return m.group("base").strip(), unit
