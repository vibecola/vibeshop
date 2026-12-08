"""Уточнения в запросе: «зелёный диван», «диван 220x100», «кровать шириной 160».

Typesense ищет по названию, категории и бренду, а цвет, материал и размеры
лежат в характеристиках (`f_*` — значения строками, `fn_*` — числа). Слово,
которого нет в названии, он молча отбрасывает (`drop_tokens_threshold`), и
«диван зелёный» находил все диваны подряд, а «диван 220x100» — тоже
(прод, 2026-11-23). Поле `f_*` в `query_by` не помогает: запрос токенизируется
по локали первого поля, а у `f_*` её нет (серый: 1 диван вместо 36).

Поэтому уточнение разбирает сервер, и универсально — без словаря под каждую
категорию:

- **Слова.** Словарь — значения самих характеристик в индексе (`Vocabulary`,
  собирается фоном раз в час), слово сравнивается по основе
  («зелёного» = «Зеленый»). Слово, которое называет категорию («диван»),
  уточнением не бывает — это сам товар.
- **Размеры.** «220x100», «160×200 см», «2 м», «шириной 160» — числа
  сравниваются с размерными `fn_*` (длина, ширина, высота, глубина, диаметр,
  толщина, спальное место) с допуском. Единицы в каталоге разные (диваны в мм,
  плитка местами в см), поэтому число без единицы пробуется в нескольких
  масштабах, а порядок осей не важен: Ш×Г×В и Д×Ш×В встречаются оба.

Уточнение **поднимает, а не фильтрует**: слова уходят из текста запроса,
Typesense находит всё по оставшемуся («диван»), а `_eval` ставит выше товары,
подходящие под все уточнения, затем под часть. Фильтр скрыл бы половину
диванов — цвет заполнен не у всех; товар без цвета в характеристиках, но с
«серый» в названии, подходит через `name:` (Typesense сравнивает по основе).

Уточнения разбираются только когда запрос называет категорию: «220x100» или
«серый» без товара — это не уточнение, а весь запрос, и он ищется как раньше.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

# Окончания прилагательных и существительных — длинные первыми. Достаточно,
# чтобы «зелёный/зелёные/зелёного/Зеленый» и «серый/серая/серого» сошлись.
_ENDINGS = sorted(
    (
        "ыми", "ими", "ого", "его", "ому", "ему", "ая", "яя", "ое", "ее", "ые", "ие",
        "ый", "ий", "ой", "ую", "юю", "ым", "им", "ых", "их", "ей", "ом", "ем", "ам",
        "ям", "ах", "ях", "ов", "ев", "а", "я", "о", "е", "ы", "и", "у", "ю", "ь", "й",
    ),
    key=len,
    reverse=True,
)
_MIN_STEM = 3
# Слово короче — предлог или обрывок, а не характеристика. Три буквы — ради
# «дуб» и «бук»; трёхбуквенные служебные слова — в _STOP.
_MIN_WORD = 3
# Служебные слова и значения, которые ничего не говорят о товаре.
_STOP = frozenset({
    "для", "под", "над", "при", "или", "без", "все", "как", "где", "его", "еще", "уже", "так",
    "любой", "есть", "один", "нет", "комплекте", "отдельно",
})
_ALPHA_WORD = re.compile(r"[^\W\d_]+")

# Поля, чьи значения не свойство товара, а его имя или паспорт: бренд, модель,
# коллекция, страна, артикул, упаковка, размеры строкой (их числа — в `fn_*`).
# «диван egoist» — бренд, его ищет текст запроса, а не уточнение.
_NOT_PROPERTY = re.compile(
    r"brend|proizvod|model|kollek|seriya|artikul|strana|garantiya|kod|sku|ves|upakov"
    r"|gabarit|razmer|dlina|shirina|vysota|glubina|tolshchina|diametr"
)


def property_fields(known_fields: Iterable[str]) -> list[str]:
    """Поля `f_*`, из значений которых собирается словарь уточнений."""
    # Тип дивана пока используется только как явно выбранный фильтр.
    return sorted(
        f for f in known_fields
        if f.startswith("f_") and ".*" not in f
        and f != "f_tip_divana" and not _NOT_PROPERTY.search(f)
    )


# Размерные числовые поля: имя оси, затем необязательная единица. Монтажные
# отверстия, кабели и упаковка сюда не попадают — это не размер товара.
_SIZE_FIELD = re.compile(
    r"^fn_(dlina|shirina|vysota|glubina|diametr|tolshchina)"
    r"(_spalnogo_mesta)?(_mm|_sm|_m)?$"
)
_AXIS_FIELD = {
    "ширин": "shirina", "длин": "dlina", "высот": "vysota",
    "глубин": "glubina", "диаметр": "diametr", "толщин": "tolshchina",
}
_NUM = r"\d+(?:[.,]\d+)?"
_UNIT = r"(?:мм|см|м)"
_X = r"\s*[xх×*]\s*"
# «220x100», «160 х 200 см», «60*60*8мм»: две-три стороны, единица в конце.
_DIMS = re.compile(
    rf"(?<![\w.,])({_NUM})(?:\s*{_UNIT})?{_X}({_NUM})(?:\s*{_UNIT})?(?:{_X}({_NUM}))?"
    rf"(?:\s*({_UNIT})(?![\w]))?"
)
# «2 м», «220 см», «шириной 160», «ширина 1,6 м».
_AXIS_WORDS = "|".join(_AXIS_FIELD)
_ONE = re.compile(
    rf"(?:\b({_AXIS_WORDS})[^\W\d_]*\s*)?(?<![\w.,])({_NUM})(?:\s*({_UNIT})(?![\w]))?"
)
# ±7 % от искомого: «диван 220» находит и 2 150, и 2 300, но не 2 600.
_TOLERANCE = 0.07
# Больше двух уточнений-размеров в запросе не бывает, а каждое — до трёх чисел.
_MAX_NUMBERS = 3
# Сколько значений характеристик слово может назвать: «матовая» — десятки
# вариантов «Матовая поверхность/…», и все они — одно уточнение.
_MAX_VALUES_PER_WORD = 40


def stem(word: str) -> str:
    word = word.casefold().replace("ё", "е")
    for ending in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= _MIN_STEM:
            return word[: -len(ending)]
    return word


def value_words(value: str) -> list[str]:
    return [w for w in _ALPHA_WORD.findall(value.casefold()) if len(w) >= _MIN_WORD and w not in _STOP]


@dataclass(frozen=True)
class Vocabulary:
    """Основа слова → характеристики, где она встречается: ((поле, значение), …).

    `size_fields` — размерные `fn_*`, которые есть в схеме: фильтр по полю,
    которого нет, валит весь запрос.
    """

    words: Mapping[str, tuple[tuple[str, str], ...]]
    size_fields: tuple[str, ...]


def build_vocabulary(
    facets: Iterable[Mapping[str, Any]], known_fields: Iterable[str], min_count: int = 3
) -> Vocabulary:
    """Словарь из фасетов Typesense по полям `f_*`.

    Значение берётся, если у него хоть одно слово из букв и его носят хотя бы
    `min_count` товаров: значение одного товара — скорее опечатка импорта, чем
    свойство, по которому ищут.
    """
    by_stem: dict[str, dict[tuple[str, str], None]] = {}
    for facet in facets:
        field = facet.get("field_name")
        if not isinstance(field, str) or not field.startswith("f_"):
            continue
        for count in facet.get("counts") or []:
            value, n = count.get("value"), count.get("count", 0)
            if not isinstance(value, str) or "`" in value or not isinstance(n, int) or n < min_count:
                continue
            # Перечисление через запятую — описание («Черный войлок, экошпон,
            # мдф»), а не значение, по которому ищут.
            if "," in value:
                continue
            for word in value_words(value):
                values = by_stem.setdefault(stem(word), {})
                if len(values) < _MAX_VALUES_PER_WORD:
                    values[(field, value)] = None
    size_fields = tuple(sorted(f for f in known_fields if _SIZE_FIELD.match(f)))
    return Vocabulary(
        words={s: tuple(values) for s, values in by_stem.items()},
        size_fields=size_fields,
    )


# ─── Уточнения ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Constraint:
    """Одно уточнение: выражения для `_eval` и та же проверка по документу.

    Проверка по документу нужна мозаике: уровень товара она считает сама, и он
    обязан совпадать с порядком, который даёт `_eval`. `exact` — без оттенков:
    серый диван выше графитового, графитовый — выше бежевого.
    """

    label: str
    expression: str
    exact: str
    # Как уточнение написано в запросе («серый», «220x100», «шириной 220 см»):
    # приложение показывает его чипом и убирает из запроса по «×».
    source: str = ""
    # Слово: (поле, значение) — точные и оттенки, основа слова и, для
    # прилагательного, основа существительного для названия («стекл»).
    values: tuple[tuple[str, str], ...] = ()
    shades: tuple[tuple[str, str], ...] = ()
    name_stem: str | None = None
    name_prefix: str | None = None
    # Размер: (поле, нижняя граница, верхняя граница).
    ranges: tuple[tuple[str, float, float], ...] = ()

    @property
    def fields(self) -> frozenset[str]:
        return frozenset([f for f, _ in (*self.values, *self.shades)] + [f for f, _, _ in self.ranges])

    @property
    def attribute_filter(self) -> dict[str, Any] | None:
        """Тот же смысл обычным фильтром характеристики — если он один.

        Только когда точные значения лежат в одном поле («серый» — `f_tsvet`):
        по чипу приложение переносит слово из запроса в фильтр. Размер и слово
        из нескольких полей фильтром не выражаются — у них только «×».
        """
        fields = {field for field, _ in self.values}
        if len(fields) != 1:
            return None
        (field,) = fields
        return {"field": field, "values": [value for _, value in self.values]}

    def matches(self, document: Mapping[str, Any]) -> bool:
        return self.matches_exactly(document) or _has_value(document, self.shades)

    def matches_exactly(self, document: Mapping[str, Any]) -> bool:
        if _has_value(document, self.values):
            return True
        name = document.get("name")
        if isinstance(name, str) and (self.name_stem or self.name_prefix):
            for word in _ALPHA_WORD.findall(name):
                word_stem = stem(word)
                if word_stem == self.name_stem or (self.name_prefix and word_stem.startswith(self.name_prefix)):
                    return True
        for field, low, high in self.ranges:
            have = document.get(field)
            numbers = have if isinstance(have, list) else [have]
            if any(isinstance(x, (int, float)) and low <= x <= high for x in numbers):
                return True
        return False


def _has_value(document: Mapping[str, Any], values: Iterable[tuple[str, str]]) -> bool:
    for field, value in values:
        have = document.get(field)
        if have == value or (isinstance(have, list) and value in have):
            return True
    return False


@dataclass(frozen=True)
class Refinement:
    """Что осталось искать текстом и чем это уточнено."""

    q: str
    constraints: tuple[Constraint, ...] = ()

    @property
    def signature(self) -> list[str]:
        return [c.expression for c in self.constraints]

    @property
    def fields(self) -> frozenset[str]:
        return frozenset().union(*(c.fields for c in self.constraints))

    def level(self, document: Mapping[str, Any]) -> int:
        """3 — все уточнения точно, 2 — все, но с оттенком, 1 — часть, 0 — ни одно."""
        if not self.constraints:
            return 0
        if all(c.matches_exactly(document) for c in self.constraints):
            return 3
        matched = sum(c.matches(document) for c in self.constraints)
        if matched == len(self.constraints):
            return 2
        return 1 if matched else 0

    def chips(self) -> list[dict[str, Any]]:
        """Распознанные уточнения для приложения — по одному на кусок запроса."""
        chips: dict[str, dict[str, Any]] = {}
        for c in self.constraints:
            if c.source and c.source not in chips:
                chips[c.source] = {
                    "text": c.source,
                    "kind": "size" if c.ranges else "attribute",
                    "filter": c.attribute_filter,
                }
        return list(chips.values())

    def expressions(self) -> list[tuple[str, int]]:
        """(выражение, уровень) от старшего: те же уровни, что у `level`."""
        exact = " && ".join(f"({c.exact})" for c in self.constraints)
        every = " && ".join(f"({c.expression})" for c in self.constraints)
        levels = [(exact, 3)]
        if every != exact:
            levels.append((every, 2))
        if len(self.constraints) > 1:
            levels.append((" || ".join(f"({c.expression})" for c in self.constraints), 1))
        return levels


# Оттенки, которыми каталог записывает цвет из запроса: «зелёный диван» — это
# и «Оливковый». Цвета в индексе нормализованы (26 значений `f_tsvet` с тремя и
# больше товарами, сверено 2026-11-23), поэтому таблица короткая и меняется
# только с новым значением цвета. Ключ и оттенки — основы (`stem`). Только для
# цветовых полей: «золотой» в цвете — это и латунь, но не «Брашированное
# золото» профиля в каталоге смесителей.
_COLOUR_FAMILIES: dict[str, tuple[str, ...]] = {
    "зелен": ("оливков", "мятн", "изумрудн", "салатов", "фисташков", "хак"),
    "син": ("голуб", "бирюзов", "индиг"),
    "голуб": ("бирюзов",),
    "сер": ("графитов", "серебрист", "антрацитов"),
    "бел": ("молочн", "кремов"),
    "бежев": ("кремов", "песочн"),
    "коричнев": ("шоколадн", "венг"),
    "красн": ("бордов", "терракотов"),
    "желт": ("горчичн", "лимонн"),
    "фиолетов": ("сиренев", "лилов"),
    "золот": ("латун", "бронз"),
}
# Суффиксы прилагательных от существительного: «мраморная» → «мрамор»,
# «кожаный» → «кож(а)», «стеклянный» → «стекл(о)», «металлический» → «металл»,
# «алюминиевый» → «алюмини(й)». Длинные первыми.
_ADJECTIVE_SUFFIXES = ("ическ", "янн", "енн", "ан", "ян", "ов", "ев", "н")


@dataclass(frozen=True)
class Found:
    """Что называет слово запроса."""

    values: tuple[tuple[str, str], ...]
    shades: tuple[tuple[str, str], ...] = ()
    # Основа существительного, если слово — прилагательное от него.
    base: str | None = None


def lookup(vocabulary: Vocabulary, word: str) -> Found | None:
    """Характеристики, которые называет слово: точные значения и оттенки.

    Нет значения с той же основой — пробуем существительное, от которого
    прилагательное образовано: в каталоге «Мрамор», а ищут «мраморную».
    """
    word_stem = stem(word)
    values = vocabulary.words.get(word_stem, ())
    base = None
    if not values:
        for suffix in _ADJECTIVE_SUFFIXES:
            if word_stem.endswith(suffix) and len(word_stem) - len(suffix) >= _MIN_STEM:
                candidate = word_stem[: -len(suffix)]
                for key in (candidate, stem(candidate)):
                    if vocabulary.words.get(key):
                        values, base = vocabulary.words[key], key
                        break
                if values:
                    break
    shades = {
        (field, value): None
        for shade in _COLOUR_FAMILIES.get(word_stem, ())
        for field, value in vocabulary.words.get(shade, ())
        if "tsvet" in field and (field, value) not in values
    }
    if not values and not shades:
        return None
    return Found(tuple(values), tuple(shades), base)


def refine(
    q: str,
    vocabulary: Vocabulary | None,
    names_category: Callable[[str], bool],
) -> Refinement:
    """Разобрать запрос на текст и уточнения.

    `names_category(word)` — называет ли слово категорию (intent.py): такое
    слово — сам товар, его не трогаем. Без словаря разбираются только размеры;
    без размерных полей — только слова. Если от запроса не осталось ни одного
    слова-товара, уточнений нет: искать было бы нечего.
    """
    if vocabulary is None:
        return Refinement(q)
    text = q
    constraints: list[Constraint] = []

    numbers: list[tuple[float, str | None, str | None, str]] = []
    if vocabulary.size_fields:
        text, numbers = _take_dimensions(text)

    kept: list[str] = []
    for token in text.split():
        word = token.strip(".,;:!?«»\"'()")
        if (
            len(word) >= _MIN_WORD
            and word.isalpha()
            and word.casefold() not in _STOP
            and not names_category(word)
        ):
            found = lookup(vocabulary, word)
            if found:
                constraints.append(_word_constraint(word, found, source=word))
                continue
        kept.append(token)

    if numbers:
        constraints.extend(_size_constraints(numbers, vocabulary.size_fields))
    # «60x60» — одно уточнение, а не два одинаковых. Порядок — как в запросе:
    # в нём же приложение покажет чипы.
    constraints = sorted({c.expression: c for c in constraints}.values(), key=lambda c: q.find(c.source))

    rest = " ".join(kept)
    if not constraints or not any(names_category(w) for w in rest.split()):
        return Refinement(q)
    return Refinement(rest, tuple(constraints))


def _values_expression(values: Iterable[tuple[str, str]]) -> list[str]:
    by_field: dict[str, list[str]] = {}
    for field, value in values:
        by_field.setdefault(field, []).append(value)
    return [
        f"{field}:=[{','.join(f'`{v}`' for v in field_values)}]"
        for field, field_values in sorted(by_field.items())
    ]


def _word_constraint(word: str, found: Found, source: str = "") -> Constraint:
    # name: — по основе (у name стеммер Typesense): серый диван, у которого
    # цвет только в названии, тоже подходит. Прилагательное — и по
    # существительному: стеклянные столы называются «СТОЛ … СТЕКЛО».
    names = [f"name:{word.casefold()}"]
    if found.base and len(found.base) >= _MIN_STEM + 1:
        names.append(f"name:{found.base}*")
    exact = " || ".join([*_values_expression(found.values), *names])
    expression = " || ".join([*_values_expression(found.values), *_values_expression(found.shades), *names])
    return Constraint(
        label=word.casefold(),
        expression=expression,
        exact=exact,
        source=source,
        values=found.values,
        shades=found.shades,
        name_stem=stem(word),
        name_prefix=found.base if found.base and len(found.base) >= _MIN_STEM + 1 else None,
    )


def _take_dimensions(text: str) -> tuple[str, list[tuple[float, str | None, str | None, str]]]:
    """Вынуть размеры из текста: (текст без них, [(число, единица, ось, как написано)])."""
    numbers: list[tuple[float, str | None, str | None, str]] = []

    def dims(match: re.Match[str]) -> str:
        unit = match.group(4)
        for raw in match.group(1, 2, 3):
            if raw is not None and len(numbers) < _MAX_NUMBERS:
                numbers.append((_number(raw), unit, None, match.group(0).strip()))
        return " "

    text = _DIMS.sub(dims, text)

    def one(match: re.Match[str]) -> str:
        axis_word, raw, unit = match.group(1, 2, 3)
        # Голое число без оси и единицы — модель, артикул, «П5»: не размер.
        if (axis_word is None and unit is None) or len(numbers) >= _MAX_NUMBERS:
            return match.group(0)
        axis = _AXIS_FIELD[axis_word.casefold()] if axis_word else None
        numbers.append((_number(raw), unit, axis, match.group(0).strip()))
        return " "

    text = _ONE.sub(one, text)
    return " ".join(text.split()), numbers


def _number(raw: str) -> float:
    return float(raw.replace(",", "."))


def _scales(value: float, unit: str | None) -> list[float]:
    """Как число могло быть записано в поле: в мм, в см или в м.

    С единицей — переводим в мм и берём его же в см (диваны в мм, часть плитки
    в см). Без единицы — как есть и в 10 раз больше («диван 220x100» — 2 200 мм),
    а маленькое — ещё и как метры («ковёр 2x3»).
    """
    if unit == "мм":
        candidates = [value, value / 10]
    elif unit == "см":
        candidates = [value * 10, value]
    elif unit == "м":
        candidates = [value * 1000, value * 100]
    else:
        candidates = [value, value * 10]
        if value <= 10:
            candidates += [value * 100, value * 1000]
    return list(dict.fromkeys(round(c, 3) for c in candidates if c > 0))


def _size_constraints(
    numbers: list[tuple[float, str | None, str | None, str]], size_fields: tuple[str, ...]
) -> list[Constraint]:
    constraints = []
    for value, unit, axis, source in numbers:
        fields = [f for f in size_fields if axis is None or f.startswith(f"fn_{axis}")]
        if not fields:
            continue
        ranges = []
        for target in _scales(value, unit):
            spread = max(target * _TOLERANCE, 0.5)
            low, high = round(target - spread, 3), round(target + spread, 3)
            ranges += [(field, low, high) for field in fields]
        by_field: dict[str, list[str]] = {}
        for field, low, high in ranges:
            by_field.setdefault(field, []).append(f"{low:g}..{high:g}")
        expression = " || ".join(f"{field}:[{', '.join(spans)}]" for field, spans in by_field.items())
        label = f"{axis or 'размер'} {value:g}{unit or ''}"
        constraints.append(Constraint(
            label=label, expression=expression, exact=expression, source=source, ranges=tuple(ranges)
        ))
    return constraints

