"""Разбор пар поставщика в значения фильтров — чистые функции, без базы.

Вход: пары товара (имя и значение, как прислал поставщик), набор наших
характеристик раздела, компания и словари. Выход: строки слоя и неразобранное
с причиной.

Единицу длины не угадываем. Она берётся из текста значения («45 см»), из
соответствия имени (`source_unit`/`factor`), из текста имени поставщика
(«Ширина, мм») или из ответа компании. Единица НАШЕЙ характеристики
(`attributes.unit`) — это единица фильтра, а не данных: «Ширина» поставщика без
единицы лежит в нашей «Ширине» с «мм», и считать её миллиметрами — догадка.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

LENGTH_UNITS: dict[str, Decimal] = {"мм": Decimal(1), "см": Decimal(10), "м": Decimal(1000)}
_UNIT_ALIASES = {"мм": "мм", "mm": "мм", "см": "см", "cm": "см", "м": "м", "m": "м"}

# Доля товаров раздела с этим именем, начиная с которой неизвестное имя идёт в
# очередь: реже — шум («Страна изготовителя» у трёх товаров).
NAME_SHARE_FOR_QUEUE = 0.3


@dataclass(frozen=True)
class Target:
    """Наша характеристика фильтра. canon: ключ значения → каноническое написание."""

    id: int
    name: str
    value_type: str
    unit: str | None
    canon: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class NameRule:
    target_id: int
    factor: Decimal
    source_unit: str | None


@dataclass(frozen=True)
class CompoundRule:
    axes: list[int]
    unit: str | None = None
    # Первые две оси по убыванию («127х600» и «600х127» — одна плитка).
    largest_first: bool = False
    expected_parts: int | None = None


@dataclass(frozen=True)
class Dictionaries:
    targets: dict[int, Target]
    # Ключ имени поставщика → соответствие.
    name_rules: dict[str, NameRule]
    # Ключи имён с решением «не наше» (keep).
    name_keep: frozenset[str]
    # (наша характеристика, ключ значения) → ([(характеристика, написание)…], skip).
    value_rules: dict[tuple[int, str], tuple[list[tuple[int, str]], bool]]
    # (компания, характеристика поставщика) → единица.
    company_units: dict[tuple[int, int], str]
    # (характеристика поставщика, компания | None) → правило составной строки.
    compound: dict[tuple[int, int | None], CompoundRule]
    # Ключ имени нашей характеристики → её id.
    target_by_key: dict[str, int]


@dataclass(frozen=True)
class Pair:
    source_attribute_id: int
    name: str
    value: str


@dataclass(frozen=True)
class Row:
    attribute_id: int
    value_text: str
    value_num: Decimal | None
    source_attribute_id: int | None
    rule: str


@dataclass(frozen=True)
class Unparsed:
    source_attribute_id: int
    target_attribute_id: int | None
    raw_value: str
    reason: str
    deferred: bool = False


def key(s: str) -> str:
    """Тот же ключ, что `mydb.attr_value_key`: пробелы, регистр, ё → е."""
    return re.sub(r"\s+", " ", s).strip().lower().replace("ё", "е")


def clean(s: str) -> str:
    """Тот же вид, что `mydb.attr_value_clean`."""
    return re.sub(r"\s+", " ", s).strip()


_UNIT_TAIL = re.compile(r"(?:^|[\s,(\d])(мм|см|м|mm|cm)\)?\.?:?\s*$")


def unit_from_text(text: str) -> str | None:
    """Единица длины хвостом имени или значения: «, мм», «(см)», «в мм», «45см»."""
    m = _UNIT_TAIL.search(key(text))
    return _UNIT_ALIASES[m.group(1)] if m else None


def _strip_unit(name: str) -> str:
    return re.sub(r"[\s,(]*(?:в\s+)?(?:мм|см|м|mm|cm)\)?\.?:?\s*$", "", key(name)).strip()


_SPACES = re.compile(r"[   ]")
_THOUSANDS = re.compile(r"(?<=\d) (?=\d{3}(?!\d))")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
# Единица сразу после числа («230 в», «10 вт/м», «120°», «45см») — не делает
# значение текстом; буквы перед числом («Ip20», «Ac5») — делают: это код.
_UNIT_AFTER_NUMBER = re.compile(r"(?<=\d)\s*[a-zа-яё°%²³][a-zа-яё°%²³/.]*", re.I)
_RANGE_WORDS = re.compile(r"\b(?:от|до|или)\b", re.I)
_COMPOUND = re.compile(r"\d\s*[xх×*]\s*\d", re.I)
# «64/32» — раппорт и смещение, «1/2» — дюймы: у дроби число одно, первое.
_SLASH_PAIR = re.compile(r"(\d+(?:[.,]\d+)?)\s*/\s*\d+(?:[.,]\d+)?")


def parse_numbers(raw: str) -> list[Decimal] | None:
    """«66,5», «1 000», «400, 600», «220-240», «От 400 до 1100», «>90», «230 в» → числа.

    Ноль, пусто и текст без чисел — None: это не значение, а пропуск.
    """
    s = _THOUSANDS.sub("", _SPACES.sub(" ", raw or ""))
    if not s.strip() or _COMPOUND.search(s):
        return None
    if re.search(r"[a-zа-яё]", _RANGE_WORDS.sub(" ", _UNIT_AFTER_NUMBER.sub(" ", s)), re.I):
        return None
    s = _SLASH_PAIR.sub(r"\1", s)
    out: list[Decimal] = []
    for m in _NUMBER.findall(s):
        try:
            n = Decimal(m.replace(",", "."))
        except InvalidOperation:
            continue
        if n > 0 and n not in out:
            out.append(n)
    return out or None


def fmt(n: Decimal) -> str:
    """Число без хвостовых нулей и без экспоненты: 450.0 → «450», 2.50 → «2.5»."""
    n = n.normalize()
    if n == n.to_integral_value():
        n = n.quantize(Decimal(1))
    return format(n, "f")


def _to_target(n: Decimal, unit: str, target: Target) -> Decimal:
    return n * LENGTH_UNITS[unit] / LENGTH_UNITS[target.unit]


def _is_length(t: Target) -> bool:
    return t.value_type == "number" and t.unit in LENGTH_UNITS


def parse_product(
    pairs: list[Pair],
    section_targets: set[int],
    company_id: int,
    name_share: dict[str, float],
    d: Dictionaries,
) -> tuple[list[Row], list[Unparsed]]:
    rows: dict[tuple[int, str], Row] = {}
    bad: dict[tuple[int, str, str], Unparsed] = {}

    def add(row: Row) -> None:
        rows.setdefault((row.attribute_id, row.value_text), row)

    def miss(u: Unparsed) -> None:
        bad.setdefault((u.source_attribute_id, u.raw_value, u.reason), u)

    for p in pairs:
        value = clean(p.value)
        if not value:
            continue
        nk = key(p.name)
        sid = p.source_attribute_id

        compound = d.compound.get((sid, company_id)) or d.compound.get((sid, None))
        if compound is not None:
            _compound(p, value, compound, company_id, d, add, miss)
            continue
        if nk in d.name_keep:
            continue

        rule = d.name_rules.get(nk)
        if rule is not None and rule.target_id in d.targets:
            target = d.targets[rule.target_id]
        elif d.target_by_key.get(nk) in section_targets:
            target = d.targets[d.target_by_key[nk]]
        else:
            stripped = d.target_by_key.get(_strip_unit(p.name))
            if stripped in section_targets:
                miss(Unparsed(sid, stripped, value, "name_unknown"))
            elif name_share.get(nk, 0) >= NAME_SHARE_FOR_QUEUE:
                reason = "compound_no_rule" if _COMPOUND.search(value) else "name_unknown"
                miss(Unparsed(sid, None, value, reason))
            continue

        if target.value_type == "number":
            _number(p, value, target, rule, company_id, d, add, miss)
        else:
            _text(p, value, target, d, add, miss)

    return list(rows.values()), list(bad.values())


def _length_unit(value: str, name: str, rule: NameRule | None, sid: int, company_id: int,
                 d: Dictionaries) -> str | None:
    return (unit_from_text(value)
            or (rule.source_unit if rule and rule.source_unit in LENGTH_UNITS else None)
            or unit_from_text(name)
            or d.company_units.get((company_id, sid)))


def _number(p, value, target, rule, company_id, d, add, miss) -> None:
    sid = p.source_attribute_id
    nums = parse_numbers(value)
    if nums is None:
        miss(Unparsed(sid, target.id, value, "not_number"))
        return
    if _is_length(target):
        unit = _length_unit(value, p.name, rule, sid, company_id, d)
        if unit is not None:
            nums = [_to_target(n, unit, target) for n in nums]
        elif rule is not None and rule.factor != 1:
            nums = [n * rule.factor for n in nums]
        else:
            miss(Unparsed(sid, target.id, value, "unit_unknown"))
            return
    elif rule is not None and rule.factor != 1:
        nums = [n * rule.factor for n in nums]
    for n in nums:
        text = fmt(n)
        add(Row(target.id, text, Decimal(text), sid, "pair"))


def _text(p, value, target, d, add, miss) -> None:
    sid = p.source_attribute_id
    whole = d.value_rules.get((target.id, key(value)))
    if whole is not None:
        mapped, skip = whole
        if skip:
            miss(Unparsed(sid, target.id, value, "value_unknown", deferred=True))
        for aid, text in mapped:
            add(Row(aid, text, None, sid, "pair"))
        return
    if not target.canon:
        add(Row(target.id, value, None, sid, "pair"))
        return
    seps = r"[;/]" if target.value_type == "color" else r";"
    parts = [clean(x) for x in re.split(seps, value) if clean(x)]
    found: list[tuple[int, str]] = []
    for part in parts:
        canon = target.canon.get(key(part))
        if canon is not None:
            found.append((target.id, canon))
            continue
        rule = d.value_rules.get((target.id, key(part)))
        if rule is None or rule[1] or not rule[0]:
            miss(Unparsed(sid, target.id, value, "value_unknown"))
            return
        found += rule[0]
    for aid, text in found:
        add(Row(aid, text, None, sid, "pair"))


def _compound(p, value, compound, company_id, d, add, miss) -> None:
    sid = p.source_attribute_id
    axes, unit = compound.axes, compound.unit
    parts = re.split(r"\s*[xх×*/]\s*", _SPACES.sub(" ", value), flags=re.I)
    if compound.expected_parts is not None and (
        "/" in value
        or len(parts) != compound.expected_parts
        or any(not re.fullmatch(r"[0-9]+(?:[.,][0-9]+)?", part) or not parse_numbers(part)
               for part in parts)
    ):
        miss(Unparsed(sid, None, value, "not_number"))
        return
    if compound.largest_first and len(parts) >= 2:
        first = [parse_numbers(x) for x in parts[:2]]
        if all(first) and first[0][0] < first[1][0]:
            parts = [parts[1], parts[0], *parts[2:]]
    unit = unit or unit_from_text(value) or unit_from_text(p.name) or d.company_units.get((company_id, sid))
    produced = False
    for aid, part in zip(axes, parts, strict=False):
        target = d.targets.get(aid)
        nums = parse_numbers(part)
        if target is None or not nums:
            continue
        n = nums[0]
        if _is_length(target):
            if unit is None:
                miss(Unparsed(sid, None, value, "unit_unknown"))
                return
            n = _to_target(n, unit, target)
        text = fmt(n)
        add(Row(aid, text, Decimal(text), sid, "compound"))
        produced = True
    if not produced:
        miss(Unparsed(sid, None, value, "not_number"))
