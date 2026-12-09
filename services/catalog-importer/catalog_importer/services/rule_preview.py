"""Правило источника в числах: что будет, если его включить (NEC-547).

Система не понимает, где у магазина лежит цена, и делать вид, что понимает, —
худшее из возможного: молча взять не то число хуже, чем не взять никакого.
Поэтому здесь три честных шага, и последний всегда за человеком:

1. **Знаем, что цены нет.** Это факт, он уже считается (`price_missing`).
2. **Можем заметить, где она.** Фид у нас на руках: примеряем известные
   шаблоны и считаем, сколько товаров каждый добавит.
3. **Показываем число и просим подтвердить.** «Сейчас цена у 79, с правилом
   будет у 202, без цены останется 21» — и примеры, которые человек сверит с
   витриной магазина.

Ничего не записывается ни на одном шаге. Предпросмотр, у которого есть
последствия, не нажимают, а угаданное правило, применённое само, — это тихо
испорченный каталог.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from catalog_importer.importers.apphome_commerceml import APPHOME_COMMERCE_ML_SLUG
from catalog_importer.importers.registry import get_import_parser
from catalog_importer.importers.source_rules import SKU_SOURCES
from catalog_importer.importers.xlsx.product_row import (
    ImportValidationError,
    IssueCode,
    ProductRow,
)

# Сколько примеров показываем. Их роль — дать человеку сверить найденное с
# витриной магазина, а не перечислить всё: три строки проверяются глазами,
# триста пролистываются.
_SAMPLES = 3

# Что примеряем при подсказке. Список короткий и осознанно неполный: шаблон
# попадает сюда, когда есть живой магазин, на котором его проверили. Подсказка,
# выданная наугад, стоит дороже отсутствующей — по ней человек нажмёт «да».
_PRICE_CANDIDATES: tuple[dict, ...] = (
    {"price_from_descr": {"pattern": "from_amount"}},
)


def preview_rules(
    path: str | Path,
    slug: str,
    *,
    current: Mapping | None,
    candidate: Mapping | None,
) -> dict:
    """Сравнивает разбор фида с текущими правилами и с предлагаемыми.

    Считаем товары **с ценой**, а не разобранные строки: строка без цены
    сегодня отбрасывается целиком, и завтра это может измениться, а вопрос
    «у скольких есть цена» останется тем же самым.
    """
    parser = get_import_parser(slug)
    now, now_issues = parser.parse_file(path, rules=current or None)
    # Кандидат ПОВЕРХ текущего набора, а не вместо него. Правила накапливаются:
    # у выгрузки 1С их до трёх сразу, и админка сливает их ровно так же. Считая
    # кандидата в одиночку, предпросмотр показывал бы числа другого источника —
    # с уже включённым `sku_field` наборы артикулов до и после расходятся, и
    # «изменится у N» посчитано не на тех ключах.
    after_rules = {**(current or {}), **(candidate or {})}
    after, after_issues = parser.parse_file(path, rules=after_rules or None)

    return _numbers(now, now_issues, after, after_issues)


def _numbers(now, now_issues, after, after_issues) -> dict:
    with_price_now = _with_price(now)
    with_price_after = _with_price(after)
    # Считаем по ОТБРОШЕННЫМ строкам, а не вычитанием из числа разобранных.
    # Строку без цены парсер выбрасывает целиком, то есть в `after` её нет, и
    # разность `total - with_price_after` всегда давала ноль: экран обещал, что
    # правило чинит всё, а 21 товар компании оставался без цены молча.
    still_without_price = _without_price(after_issues)
    total = max(
        len(now) + _without_price(now_issues),
        len(after) + still_without_price,
        with_price_after,
    )

    return {
        "total": total,
        "with_price_now": with_price_now,
        "with_price_after": with_price_after,
        "adds": with_price_after - with_price_now,
        # Сколько товаров получат ДРУГУЮ цену. У Tilda это обычно ноль (правило
        # цену добавляет), у 1С — наоборот главное число: цена есть у всех,
        # вопрос лишь в том, чья она. Считать только «появившиеся» там значило
        # бы показать ноль и убедить админа, что правило ничего не делает.
        "changes": _changed(now, after),
        # Не «правило всё чинит», а «после него останется столько-то». Обещать
        # полное решение там, где часть товаров всё равно без цены, значит
        # отправить компанию искать несуществующую ошибку у себя.
        "still_without_price": still_without_price,
        "samples": _samples(now, after),
    }


def preview_many(
    path: str | Path,
    slug: str,
    *,
    current: Mapping | None,
    candidates: list[Mapping],
) -> list[dict | None]:
    """`preview_rules` для списка кандидатов, но с одним разбором базовой линии.

    Каждый вызов `preview_rules` разбирал файл ДВАЖДЫ — «сейчас» и «с
    правилом», — и «сейчас» у всех кандидатов одно и то же. Для выгрузки 1С с
    восемью типами цен это шестнадцать полных разборов многомегабайтного XML
    вместо девяти, и всё это в одном HTTP-запросе.

    `None` на месте кандидата означает «этим правилом файл не разбирается»:
    вызывающий такой вариант просто не показывает.
    """
    parser = get_import_parser(slug)
    now, now_issues = parser.parse_file(path, rules=current or None)

    results: list[dict | None] = []
    for candidate in candidates:
        after_rules = {**(current or {}), **(candidate or {})}
        try:
            after, after_issues = parser.parse_file(path, rules=after_rules or None)
        except ImportValidationError:
            results.append(None)
            continue
        results.append(_numbers(now, now_issues, after, after_issues))
    return results


def suggest_price_types(path: str | Path, slug: str) -> list[dict]:
    """Типы цен, объявленные самим магазином, — из его же выгрузки.

    Ид типа цены в 1С это GUID: ни админ, ни компания его не знают и знать не
    могут. Список лежит в `ТипыЦен`, и парсер его и так читает — показать
    список и есть весь «подбор правила» для 1С.

    Рядом с каждым типом стоит `covers` — у скольких товаров цена по нему
    вообще есть. Тип, объявленный в справочнике и пустой у товаров, встречается
    постоянно («Закупочная»), и выбрав его вслепую, админ обнулил бы каталог.
    """
    parser = get_import_parser(slug)
    if parser.rule_adapter is None:
        return []

    declared = _declared_price_types(path, slug)
    if not declared:
        return []

    found: list[dict] = []
    for type_id, name in declared.items():
        candidate = {"price_type": {"id": type_id}}
        try:
            rows, _ = parser.parse_file(path, rules=candidate)
        except ImportValidationError:
            continue
        priced = [row for row in rows if row.price is not None]
        found.append(
            {
                "rules": candidate,
                "name": name,
                "covers": len(priced),
                "samples": [
                    {"sku": row.sku, "name": row.name, "price": str(row.price)}
                    for row in priced[:_SAMPLES]
                ],
            }
        )
    return found


def suggest_warehouses(path: str | Path, slug: str) -> list[dict]:
    """Склады выгрузки с их числами — варианты для `stock.warehouses`.

    Здесь возвращаются именно ВАРИАНТЫ, а не готовые правила, как у типов цен.
    Тип цены магазин выбирает один, а складов держит сколько угодно, и
    «Витрина + Магазин на Ленина» — обычный ответ. Собрать из галочек список
    может только экран, и подсказка не притворяется, что решила за него.

    Мера тут не про цену: у скольких товаров на складе есть остаток и сколько
    его там. У «Витрины» 7 против «Резерва» 40 выбор виден числом.
    """
    if not _takes_rules(slug):
        return []
    return [
        {
            "id": item["id"],
            "name": item["name"],
            "products": item["products"],
            # Строкой, а не числом: 0.001 кг сахара не должен доехать до экрана
            # как 0.0009999999.
            "quantity": str(item["quantity"]),
        }
        for item in _declared_warehouses(path, slug)
    ]


def suggest_sku_fields(path: str | Path, slug: str) -> list[dict]:
    """Поля артикула с числом заполненных — варианты для `sku_field`.

    Единственное из четырёх правил 1С, где выбор не молчаливый: товар без
    `Артикула`, `Кода` и `Ид` даёт видимый `sku_missing`. Но поле, заполненное
    у трети каталога, беды не даст ни одной — просто две трети товаров уедут
    без артикула, и понять это по экрану будет нечем. Поэтому число рядом.

    Порядок повторяет умолчание парсера (`Артикул` → `Код` → `Ид`): подсказка
    не спорит с тем, что произойдёт без правила.
    """
    if not _takes_rules(slug):
        return []
    total, covers = _sku_coverage(path, slug)
    if not covers:
        return []
    return [
        {"source": source, "covers": covers.get(source, 0), "total": total}
        for source in SKU_SOURCES
    ]


def _takes_rules(slug: str) -> bool:
    """Парсер вообще принимает правила. Пустой ответ — штатный, не ошибка."""
    return get_import_parser(slug).rule_adapter is not None


def _declared_warehouses(path: str | Path, slug: str) -> list[dict]:
    """Склады выгрузки. Пусто у всех форматов, кроме CommerceML.

    Импорт локальный по той же причине, что и у типов цен: `rule_preview` не
    должен тянуть парсер 1С в модуль, когда речь про Tilda.
    """
    if slug != APPHOME_COMMERCE_ML_SLUG:
        return []
    from catalog_importer.importers.apphome_commerceml.parser import (
        collect_warehouses,
    )

    return collect_warehouses(path)


def _sku_coverage(path: str | Path, slug: str) -> tuple[int, dict[str, int]]:
    if slug != APPHOME_COMMERCE_ML_SLUG:
        return 0, {}
    from catalog_importer.importers.apphome_commerceml.parser import (
        collect_sku_coverage,
    )

    return collect_sku_coverage(path)


def _declared_price_types(path: str | Path, slug: str) -> dict[str, str]:
    """Справочник `ТипыЦен` выгрузки. Пусто у всех форматов, кроме CommerceML.

    Импорт локальный: `rule_preview` не должен тянуть парсер 1С в модуль, когда
    речь про Tilda, а список типов цен — понятие ровно одного формата.
    """
    if slug != APPHOME_COMMERCE_ML_SLUG:
        return {}
    from catalog_importer.importers.apphome_commerceml.parser import (
        collect_price_types,
    )

    return collect_price_types(path)


def suggest_price_rules(path: str | Path, slug: str) -> list[dict]:
    """Правила, которые на этом фиде реально что-то добавляют.

    Пустой список — штатный ответ и самый частый: у магазина с обычными ценами
    предлагать нечего, и предлагать там правило значило бы звать чинить рабочее.
    """
    parser = get_import_parser(slug)
    if parser.rule_adapter is None:
        return []

    baseline, _ = parser.parse_file(path)
    with_price_now = _with_price(baseline)

    found: list[dict] = []
    for candidate in _PRICE_CANDIDATES:
        rows, _ = parser.parse_file(path, rules=candidate)
        adds = _with_price(rows) - with_price_now
        if adds > 0:
            found.append(
                {
                    "rules": candidate,
                    "adds": adds,
                    "samples": _samples(baseline, rows),
                }
            )
    found.sort(key=lambda item: item["adds"], reverse=True)
    return found


def _with_price(rows: list[ProductRow]) -> int:
    return sum(1 for row in rows if row.price is not None)


def _without_price(issues) -> int:
    """Строки, выброшенные ИМЕННО из-за отсутствия цены.

    Не любые отказы: товар без артикула правило о цене не чинит, и считать его
    здесь значило бы обещать, что после правила он останется «без цены».
    """
    return sum(1 for issue in issues if str(issue.code) == IssueCode.PRICE_MISSING)


def _by_sku(rows: list[ProductRow]) -> dict[str, ProductRow]:
    """Строки по артикулу. Сравнение по позиции не годится: строки без цены
    сегодня отбрасываются, и списки разной длины совпадают по индексам только
    случайно."""
    return {row.sku: row for row in rows if row.sku}


def _changed(before: list[ProductRow], after: list[ProductRow]) -> int:
    was = _by_sku(before)
    return sum(
        1
        for row in after
        if row.price is not None
        and row.sku in was
        and was[row.sku].price is not None
        and was[row.sku].price != row.price
    )


def _samples(before: list[ProductRow], after: list[ProductRow]) -> list[dict]:
    """Товары, у которых правило поменяло цену: появилась или стала другой.

    Появившиеся идут первыми — они убедительнее. Для изменившихся показываем и
    прежнее число: «было 500, стало 900» проверяется по витрине, а просто «900»
    ни о чём не говорит.
    """
    was = _by_sku(before)
    appeared: list[dict] = []
    changed: list[dict] = []
    for row in after:
        if row.price is None:
            continue
        previous = was.get(row.sku)
        sample = {
            "sku": row.sku,
            "name": row.name,
            "price": str(row.price),
            # Цена «от» — товар под заказ, и на витрине она покажется с этим
            # префиксом. Человек, сверяющий пример с магазином, должен видеть
            # то же, что увидит покупатель.
            "is_custom": row.is_custom,
            "price_before": None,
        }
        if previous is None or previous.price is None:
            appeared.append(sample)
        elif previous.price != row.price:
            sample["price_before"] = str(previous.price)
            changed.append(sample)
        if len(appeared) >= _SAMPLES:
            break
    return (appeared + changed)[:_SAMPLES]
