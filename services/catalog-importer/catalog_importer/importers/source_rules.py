"""Соглашения магазина как данные: `feed_sources.rules` → параметры парсера.

NEC-537 развёл «формат» (что внутри файла) и «транспорт» (как файл к нам
попадает). Третьей оси там нет, а случай компании 41 лежит именно на ней:
формат тот же (Tilda), транспорт тот же (ссылка), отличается одно соглашение —
цена написана текстом в `descr`.

Раньше такое лечилось форком парсера: слаг в реестре, выкладка, выдача доступа
админом, и так на каждый следующий магазин с причудой. Но сам форк
(`importers/sonandsova/parser.py`) — это два значения, а `tilda/parser.py` уже
принимает оба параметрами. Здесь эти значения собираются из строки БД.

**Слаг остаётся про формат, правила — про соглашение.** Разница практическая:
формат заводится выкладкой, соглашение — галочкой в админке.

### Почему имена шаблонов, а не регулярка в БД

Соблазн очевидный: положить в правило готовый regex и закрыть любой будущий
магазин без кода. Не делаем по трём причинам, и каждой хватило бы отдельно.

Регулярку не читает тот, кто настраивает правило: человек, только что
говоривший с магазином, знает «цена у них в описании со словом от», а не
`(?:\\d[\\d.,\\s]*?)`. Её не видит ревью — она приезжает из базы. И одной
строкой в базе она вешает воркер: катастрофический бэктрекинг на описании в
пару килобайт останавливает импорт всем.

Поэтому список имён короткий и растёт вместе с кодом, который умеет их
применять. Сегодня в нём один шаблон, и это не бедность, а осторожность: см.
комментарий к `from_amount`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from catalog_importer.importers.xlsx.product_row import (
    Characteristic,
    ImportValidationError,
)


class SourceRuleError(ImportValidationError):
    """Правило источника не применимо: неизвестное имя, шаблон или поле.

    Ошибка наша, а не компании: правила пишет админка, а не поставщик. Поэтому
    она громкая. Молча выброшенное правило означало бы каталог без 123 цен и
    никакого следа — компания увидела бы «нет цены» и пошла чинить то, что у
    неё в порядке.
    """

    code = "rule_invalid"


# ─────────────────────────────────────────────────────────
# Шаблон добычи цены из текста
# ─────────────────────────────────────────────────────────

# Цена «от»: якорь «от», число, валюта — все три обязательны.
#
# Якорь здесь не эвристика, а семантика. Найденную цену мы помечаем
# `is_custom=True`, и клиенты рисуют по ней префикс «от» — значит брать её мы
# вправе ровно там, где магазин это «от» и написал. Проверено на живом
# каталоге: из 123 товаров с ценой в описании «от» есть у всех 123.
#
# Без якоря побеждало первое число с валютой во всём тексте, и «Доставка 500
# руб. Цена от 120.000 ₽» уезжало в каталог ценой 500 ₽ — товар за 120 тысяч
# можно было заказать за пятьсот. Одной валюты для защиты не хватало: она
# есть и у доставки.
#
# «р.» как обозначение рубля не принимаем намеренно: оно совпадает с «14 р.д.»
# (рабочих дней), а срок изготовления в этих описаниях стоит рядом с ценой.
_FROM_AMOUNT_RE = re.compile(
    r"\bот\s+(\d[\d.,\s   ]*?)\s*(?:₽|руб)",
    re.IGNORECASE,
)

# Пробелы-разделители тысяч, которые ставят типографские CMS: обычный,
# неразрывный, узкий неразрывный, тонкий. `\s` в регулярке их пропускает, а
# str.replace — нет, поэтому список нужен явный.
_SPACES = (" ", " ", " ", " ")

# 1.234.567 / 25 000 — разделитель тысяч (группы ровно по три цифры).
_THOUSANDS_RE = re.compile(r"^\d{1,3}(?:\.\d{3})+$")
# 120.50 — копейки (после разделителя одна-две цифры, групп больше нет).
_FRACTION_RE = re.compile(r"^\d+\.\d{1,2}$")
_PLAIN_RE = re.compile(r"^\d+$")


def price_from_descr(text: str) -> Decimal | None:
    """Цена «от N ₽» из текста, или None если её там нет.

    Разбор намеренно свой, а не `parse_decimal`: тот вырезает пробелы и меняет
    запятую на точку, из-за чего «от 120.000 ₽» превратилось бы в **120**
    рублей вместо 120 000. Здесь точка и пробел трактуются по длине группы —
    ровно три цифры после разделителя это тысячи, одна-две это копейки.

    Всё, что не разобралось однозначно, отбрасывается: занизить цену в каталоге
    хуже, чем не загрузить товар и показать это компании.
    """
    match = _FROM_AMOUNT_RE.search(text)
    if not match:
        return None

    raw = match.group(1)
    for space in _SPACES:
        raw = raw.replace(space, "")
    raw = raw.replace(",", ".").rstrip(".")
    if not raw:
        return None

    if _THOUSANDS_RE.match(raw):
        raw = raw.replace(".", "")
    elif not (_FRACTION_RE.match(raw) or _PLAIN_RE.match(raw)):
        return None

    try:
        price = Decimal(raw)
    except InvalidOperation:
        return None
    return price if price > 0 else None


# Шаблоны добычи цены по именам. Один — и это осознанно: безъякорный шаблон
# («первое число с валютой») повторил бы ровно ту ошибку, из-за которой у
# `from_amount` есть якорь. Второй появится вместе с магазином, на котором его
# можно проверить.
_PRICE_PATTERNS: dict[str, Callable[[str], Decimal | None]] = {
    "from_amount": price_from_descr,
}

# Служебные поля варианта — заголовком оси быть не могут.
_EDITION_RESERVED = frozenset(
    {"uid", "externalid", "sku", "price", "priceold", "quantity", "img", "options"}
)


def axes_from_json_options(
    product: dict, edition: dict
) -> tuple[Characteristic, ...]:
    """Оси варианта, когда магазин пишет опцию прямым ключом варианта.

    В таком каталоге `edition.options` пуст, а вариант выглядит так::

        {"uid": ..., "img": ..., "Цвета": "Белый"}

    а заголовки осей объявлены у товара в `json_options`
    (``[{"title": "Цвета", "values": [...]}]``). Берём заголовки оттуда, а не
    все лишние ключи варианта подряд: `json_options` — объявление магазина о
    том, что именно РАЗЛИЧАЕТ варианты, а незнакомый ключ мог бы оказаться
    служебным полем Tilda и уехать в каталог характеристикой.

    Без этого 100 групп приезжают как 523 неразличимые карточки: одно имя, одна
    цена, ни одной характеристики — только разные картинки.
    """
    raw = product.get("json_options")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return ()
    if not isinstance(raw, list):
        return ()

    axes: list[Characteristic] = []
    for option in raw:
        if not isinstance(option, dict):
            continue
        title = str(option.get("title") or "").strip()
        if not title or title.lower() in _EDITION_RESERVED:
            continue
        value = str(edition.get(title) or "").strip()
        if value:
            axes.append(Characteristic(name=title, value=value, is_axis=True))
    return tuple(axes)


# Откуда брать оси варианта, по именам источников.
_AXES_SOURCES: dict[str, Callable[[dict, dict], tuple[Characteristic, ...]]] = {
    "json_options": axes_from_json_options,
}


def tilda_rule_kwargs(rules: Mapping | None) -> dict:
    """Правила источника → именованные аргументы `parse_tilda`.

    Пустые правила дают пустой набор: обычный магазин на Tilda разбирается
    ровно как раньше, и появление колонки его не касается.
    """
    if not rules:
        return {}
    if not isinstance(rules, Mapping):
        raise SourceRuleError("правила источника должны быть объектом")

    kwargs: dict = {}
    for name, options in rules.items():
        if not isinstance(options, Mapping):
            raise SourceRuleError(f"правило «{name}»: ожидался объект настроек")
        if name == "price_from_descr":
            kwargs["descr_price"] = _price_rule(options)
        elif name == "edition_axes":
            kwargs["edition_axes"] = _axes_rule(options)
        else:
            raise SourceRuleError(f"неизвестное правило источника: «{name}»")
    return kwargs


def _price_rule(options: Mapping) -> Callable[[str], Decimal | None]:
    pattern = str(options.get("pattern") or "").strip()
    rule = _PRICE_PATTERNS.get(pattern)
    if rule is None:
        known = ", ".join(sorted(_PRICE_PATTERNS))
        raise SourceRuleError(
            f"неизвестный шаблон цены «{pattern}»; известные: {known}"
        )
    return rule


def _axes_rule(options: Mapping) -> Callable[[dict, dict], tuple[Characteristic, ...]]:
    source = str(options.get("source") or "").strip()
    rule = _AXES_SOURCES.get(source)
    if rule is None:
        known = ", ".join(sorted(_AXES_SOURCES))
        raise SourceRuleError(
            f"неизвестный источник осей «{source}»; известные: {known}"
        )
    return rule


# ─────────────────────────────────────────────────────────
# Соглашения выгрузки 1С (CommerceML)
# ─────────────────────────────────────────────────────────

# Откуда брать артикул. Порядок по умолчанию (`Артикул` → реквизит `Код` →
# `Ид`) остаётся, пока правила нет: он верен для большинства и ошибается
# заметно — товар без артикула даёт `sku_missing`, а не чужое число.
SKU_SOURCES = ("Артикул", "Код", "Ид")


@dataclass(frozen=True, slots=True)
class CommerceMlRules:
    """Что у этого магазина названо не так, как парсер угадывает по умолчанию.

    Три поля из четырёх чинят **молчаливые** ошибки — те, что дают не отказ, а
    неверные данные:

    * `price_type` — иначе `_select_prices`, не найдя «для сайта» и «рознич»,
      берёт первую попавшуюся цену. У магазина с типами «Опт 1» и
      «Интернет-магазин» это оптовая цена в розничном каталоге;
    * `old_price_type` — иначе зачёркнутой назначается розница, хотя у кого-то
      это не так;
    * `warehouses` — иначе складываются все склады, и «Резерв» уезжает на
      витрину количеством, которого там нет.

    Пустое значение любого поля означает «как раньше»: правило добавляет выбор,
    а не меняет умолчание.
    """

    price_type: str | None = None
    old_price_type: str | None = None
    sku_field: str | None = None
    warehouses: tuple[str, ...] = ()


def commerceml_rule_kwargs(rules: Mapping | None) -> dict:
    """Правила источника → именованные аргументы парсера CommerceML."""
    if not rules:
        return {}
    if not isinstance(rules, Mapping):
        raise SourceRuleError("правила источника должны быть объектом")

    price_type = None
    old_price_type = None
    sku_field = None
    warehouses: tuple[str, ...] = ()

    for name, options in rules.items():
        if not isinstance(options, Mapping):
            raise SourceRuleError(f"правило «{name}»: ожидался объект настроек")
        if name == "price_type":
            price_type = _required_id(options, name)
        elif name == "old_price_type":
            old_price_type = _required_id(options, name)
        elif name == "sku_field":
            sku_field = _sku_source(options)
        elif name == "stock":
            warehouses = _warehouses(options)
        else:
            raise SourceRuleError(f"неизвестное правило источника: «{name}»")

    return {
        "rules": CommerceMlRules(
            price_type=price_type,
            old_price_type=old_price_type,
            sku_field=sku_field,
            warehouses=warehouses,
        )
    }


def _required_id(options: Mapping, name: str) -> str:
    value = str(options.get("id") or "").strip()
    if not value:
        raise SourceRuleError(f"правило «{name}»: не указан идентификатор типа цены")
    return value


def _sku_source(options: Mapping) -> str:
    source = str(options.get("source") or "").strip()
    if source not in SKU_SOURCES:
        known = ", ".join(SKU_SOURCES)
        raise SourceRuleError(
            f"неизвестное поле артикула «{source}»; известные: {known}"
        )
    return source


def _warehouses(options: Mapping) -> tuple[str, ...]:
    raw = options.get("warehouses")
    if raw is None:
        return ()
    if isinstance(raw, str) or not isinstance(raw, (list, tuple)):
        raise SourceRuleError("правило «stock»: warehouses должен быть списком")
    found = tuple(str(item).strip() for item in raw if str(item).strip())
    if not found:
        # Пустой список читался бы как «ни одного склада», то есть остаток ноль
        # у всего каталога. Это почти наверняка не то, чего хотели.
        raise SourceRuleError("правило «stock»: список складов пуст")
    return found
