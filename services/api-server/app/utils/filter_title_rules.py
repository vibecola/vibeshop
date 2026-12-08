"""Значения фильтров из названия и описания товара (NEC-634).

Перенос прежних проходов «только для поиска» (scripts/search_hints_pass.py):
цвет корпуса Арлайта из скобки в названии, ширина ленты Арлайта, спальное место
кроватей и диванов из описания. Берётся только то, что написано явно. Значение
производителя той же характеристики всегда главнее — правило не выдаёт строку,
если характеристика у товара уже есть из его пар.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from app.utils.filter_parse import Pair, Row, key

COLOR = 53
WIDTH = 959
SLEEP_WIDTH = 1337   # «Ширина спального места», мм
SLEEP_LENGTH = 1325  # «Длина спального места», мм
ARLIGHT = 78
TAPES = 265
BEDS, SOFAS = 397, 412

# Коды цвета корпуса Арлайта — только однозначные.
_COLOR_CODES = {
    "WH": "Белый",
    "BK": "Черный",
    "GD": "Золотой",
    "SL": "Серебристый",
}
# Русские слова в той же скобке → канон «Цвета».
_COLOR_WORDS = {
    "белый": "Белый",
    "черный": "Черный",
    "чёрный": "Черный",
    "графит": "Графитовый",
    "графитовый": "Графитовый",
    "серый": "Серый",
    "золото": "Золотой",
    "золотой": "Золотой",
    "серебро": "Серебристый",
    "серебристый": "Серебристый",
    "красный": "Красный",
    "синий": "Синий",
    "зеленый": "Зеленый",
    "зелёный": "Зеленый",
    "бронза": "Бронза",
    "латунь": "Латунь",
    "медь": "Медь",
    "хром": "Хром",
}

_FIRST_GROUP = re.compile(r"\(([^()]*)\)")
_TAPE_WIDTH = re.compile(r"-(\d{1,2}(?:\.\d)?)mm\b")
_TAPE_TWO_DIMS = re.compile(r"\d(?:\.\d+)?x\d+(?:\.\d+)?mm\b")
_SLEEP_CONTEXT = re.compile(r"(спальн\w*\s+мест\w*|доступные\s+размеры|размеры?\s+спальн\w*)", re.I)
_SLEEP_PAIR = re.compile(r"(\d{2,4})\s*[xх×*]\s*(\d{2,4})\s*(см|мм)(?![а-яё])", re.I)
def _num(text: str) -> str:
    value = float(text.replace(",", "."))
    return str(int(value)) if value == int(value) else f"{value:g}"


def arlight_colors(name: str) -> list[str]:
    """Цвет корпуса из первой скобки названия Арлайта: «(BK, 36 deg, 230V)»,
    «(WH-BK, …)», «(Белый RAL9003, …)». Неизвестный код — ничего."""
    m = _FIRST_GROUP.search(name)
    if not m:
        return []
    token = m.group(1).split(",")[0].strip()
    colors: list[str] = []
    if re.fullmatch(r"[A-Z]{2}(?:-[A-Z]{2})*", token):
        parts = token.split("-")
        if not all(p in _COLOR_CODES for p in parts):
            return []
        for p in parts:
            if _COLOR_CODES[p] not in colors:
                colors.append(_COLOR_CODES[p])
        return colors
    word = token.split()[0].lower() if token else ""
    color = _COLOR_WORDS.get(word)
    return [color] if color else []


def tape_width_mm(name: str) -> str | None:
    """Ширина ленты Арлайта: «RT-B120-15mm» → «15». Две величины
    («2.5x6mm» — профиль) — не ширина ленты, пропуск."""
    if _TAPE_TWO_DIMS.search(name):
        return None
    found = _TAPE_WIDTH.findall(name)
    if len(found) != 1:
        return None
    return _num(found[0])


def sleeping_sizes(text: str) -> list[tuple[str, str]]:
    """Размеры спального места в мм: «Доступные размеры: 140 × 200 см 160 × 200 см»
    → [("1400", "2000"), ("1600", "2000")]. Только рядом со словами «спальное
    место» / «доступные размеры» (габариты кровати — другая величина) и только с
    написанной единицей. Ширина — меньшее число пары, длина — большее."""
    out: list[tuple[str, str]] = []
    for ctx in _SLEEP_CONTEXT.finditer(text or ""):
        window = text[ctx.end(): ctx.end() + 200]
        for a, b, unit in _SLEEP_PAIR.findall(window):
            k = 10 if unit.lower() == "см" else 1
            x, y = int(a) * k, int(b) * k
            if not (500 <= min(x, y) <= 2500 and 1500 <= max(x, y) <= 2500):
                continue  # не похоже на спальное место
            pair = (str(min(x, y)), str(max(x, y)))
            if pair not in out:
                out.append(pair)
    return out



@dataclass(frozen=True)
class TitleInput:
    name: str
    description: str | None
    company_id: int
    category_id: int
    pairs: list[Pair] = field(default_factory=list)


_SOFA_TYPE_SOURCES = {810, 961}  # Комплектация, Вид
_SOFA_TYPE_TITLE = {
    "Прямой": re.compile(r"\bпрямой\b", re.I),
    "Угловой": re.compile(r"(?<!\bс )\bугловой\b(?!\s+от{1,2}оманкой\b)", re.I),
    "Модульный": re.compile(r"\bмодульный\b", re.I),
    "С оттоманкой": re.compile(r"\bс\s+(?:(?:угловой|левой|правой)\s+){0,2}от{1,2}оманкой\b", re.I),
}
_SOFA_TYPE_VALUES = {key(label): label for label in _SOFA_TYPE_TITLE}


def sofa_type_rows(p: TitleInput, attribute_id: int) -> list[Row]:
    """Доступные комплектации и явно названные типы, без вывода по размерам."""
    found: dict[str, Row] = {}
    for pair in p.pairs:
        if pair.source_attribute_id not in _SOFA_TYPE_SOURCES:
            continue
        for token in re.split(r"[,;]", pair.value):
            if label := _SOFA_TYPE_VALUES.get(key(token)):
                found.setdefault(
                    label, Row(attribute_id, label, None, pair.source_attribute_id, "pair:sofa-type")
                )
    name = " ".join(p.name.split())
    for label, pattern in _SOFA_TYPE_TITLE.items():
        if label not in found and pattern.search(name):
            found[label] = Row(attribute_id, label, None, None, "title:sofa-type")
    return list(found.values())


def _sleeping(p: TitleInput) -> list[tuple[int, str]]:
    sources = [f"спальное место {x.value}" for x in p.pairs if "спальн" in key(x.name)]
    sources.append(p.description or "")
    widths: list[str] = []
    lengths: list[str] = []
    for text in sources:
        for w, ln in sleeping_sizes(text):
            if w not in widths:
                widths.append(w)
            if ln not in lengths:
                lengths.append(ln)
    return [(SLEEP_WIDTH, w) for w in widths] + [(SLEEP_LENGTH, ln) for ln in lengths]


def title_rows(p: TitleInput, has_targets: set[int]) -> list[Row]:
    found: list[tuple[int, str, str]] = []
    if p.company_id == ARLIGHT:
        found += [(COLOR, c, "title:arlight-color") for c in arlight_colors(p.name)]
        if p.category_id == TAPES and (w := tape_width_mm(p.name)):
            found.append((WIDTH, w, "title:tape-width"))
    if p.category_id in (BEDS, SOFAS):
        found += [(aid, v, "title:sleeping-size") for aid, v in _sleeping(p)]
    numeric = {WIDTH, SLEEP_WIDTH, SLEEP_LENGTH}
    return [Row(aid, v, Decimal(v) if aid in numeric else None, None, rule)
            for aid, v, rule in found if aid not in has_targets]
