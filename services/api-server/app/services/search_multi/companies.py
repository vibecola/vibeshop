"""Ветка компаний общего поиска: по названию и по тому, что компания продаёт.

Дизайн: docs/plans/2026-09-18-search-endpoint-design.md,
docs/plans/2026-09-19-search-companies-matched-products-design.md.

Сервер не угадывает, ищут компанию или товар, — отвечает на оба вопроса и
склеивает: сначала совпавшие по имени, потом те, у кого нашлись товары.
«Студия тепла» по запросу «стул» не проходит ни там, ни там. У продавца в ответ
едут до трёх найденных товаров — то, почему он в выдаче.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, NamedTuple

from app.config import settings
from app.models.search_multi import MAX_PER_PAGE, CompaniesBranch
from app.services.product_search.filters import city_filter, normalize_query
from app.services.product_search.matching import has_real_word, query_words
from app.utils.logging import get_logger

logger = get_logger("services.search_multi.companies")

MultiSearch = Callable[[list[dict[str, Any]]], Awaitable[list[dict[str, Any]]]]

_PRESET = "mobile_search_companies"
_NAME_SORT = "_text_match:desc,priority_rank(missing_values:last):asc,created_at:desc"
# Без search_text: по простыне атрибутов «стул» находил компании, у которых
# только кресла (прод, 2026-09-17: 8 компаний против 5).
_SELLERS_QUERY_BY = "name,category_name"
_SELLERS_WEIGHTS = "12,9"
# Три картинки заполняют полосу карточки. Поля — те же, что приложение просит
# у Typesense для ассортимента (SearchShowcaseLoader.assortments), чтобы найденные
# товары разбирались тем же кодом; ранг и категория — только для сервера,
# наружу не едут. Категория — чтобы судить, настоящим ли словом нашёлся товар.
_MATCHED_LIMIT = 3
_CARD_FIELDS = ("id", "name", "image_thumbnail", "company_id")
_SELLERS_FIELDS = ",".join((*_CARD_FIELDS, "company_priority_rank", "category_name"))


class _Seller(NamedTuple):
    company_id: str
    products: list[dict[str, Any]]
    count: int


class CompanySearch:
    def __init__(self, multi_search: MultiSearch) -> None:
        self._multi_search = multi_search

    async def search(self, branch: CompaniesBranch) -> dict[str, Any]:
        q = normalize_query(branch.q)
        city = city_filter(branch.city_id) if branch.city_id is not None else None
        if q == "*":
            return await self._listing(branch, city)

        # Префикс не выключаем: приложение ищет по мере ввода, а без префикса на
        # «дива» продавцов диванов нет вовсе (прод: 13 компаний против одной).
        name, sellers = await self._call([
            _with_filter({
                "collection": "companies", "preset": _PRESET, "q": q,
                # Опечатки выключены: с ними «стул» находил «Студия тепла» —
                # одна замена буквы плюс префикс. Название набирают намеренно,
                # а товарный запрос закрывает ветка продавцов.
                "num_typos": 0,
                "sort_by": _NAME_SORT,
                "include_fields": "id", "highlight_fields": "none",
                "page": 1, "per_page": MAX_PER_PAGE,
            }, _companies_filter(city, branch.filter_by)),
            {
                "collection": "products", "preset": settings.PRODUCT_SEARCH_PRESET, "q": q,
                "query_by": _SELLERS_QUERY_BY, "query_by_weights": _SELLERS_WEIGHTS,
                # Публичность (is_public — в ключе) и город. Фильтр клиента сюда
                # не идёт: «кто это продаёт» не зависит от фильтров товарной
                # вкладки. Город — идёт: у товара он тот же, что у компании.
                "filter_by": " && ".join(filter(None, ("is_published:true", city))),
                "group_by": "company_id", "group_limit": _MATCHED_LIMIT,
                "include_fields": _SELLERS_FIELDS,
                # Настоящее ли слово нашло товар, сервер судит по name и
                # category_name документа (matching.py), не по подсветке: та
                # поднимала время Typesense с 27 до 300 мс на запрос.
                "highlight_fields": "none",
                "page": 1, "per_page": MAX_PER_PAGE,
            },
        ])
        ranked = _sellers(sellers, query_words(q))
        by_seller = {seller.company_id: seller for seller in ranked}
        ids = list(dict.fromkeys(_name_ids(name) + [seller.company_id for seller in ranked]))[:MAX_PER_PAGE]
        if not ids:
            return {"found": 0, "page": branch.page, "hits": []}

        # За всеми id сразу, страница режется здесь: фильтр клиента (город)
        # применяется к компаниям в этом запросе, и срез до него дал бы рваные
        # страницы и неверный found.
        client = f"({branch.filter_by})" if branch.filter_by else None
        (docs,) = await self._call([{
            "collection": "companies", "preset": _PRESET, "q": "*",
            "filter_by": " && ".join(filter(None, (f"id:=[{','.join(ids)}]", city, client))),
            "page": 1, "per_page": len(ids),
        }])
        by_id = {str(hit["document"]["id"]): hit["document"] for hit in docs.get("hits") or []}
        ordered = [i for i in ids if i in by_id]
        start = (branch.page - 1) * branch.per_page
        return {
            "found": len(ordered),
            "page": branch.page,
            "hits": [_hit(by_id[i], by_seller.get(i)) for i in ordered[start:start + branch.per_page]],
        }

    async def _listing(self, branch: CompaniesBranch, city: str | None) -> dict[str, Any]:
        (result,) = await self._call([_with_filter({
            "collection": "companies", "preset": _PRESET, "q": "*",
            "page": branch.page, "per_page": branch.per_page,
        }, _companies_filter(city, branch.filter_by))])
        return {
            "found": result.get("found", 0),
            "page": branch.page,
            "hits": [{"document": hit["document"]} for hit in result.get("hits") or []],
        }

    async def _call(self, searches: list[dict[str, Any]]) -> list[dict[str, Any]]:
        results = await self._multi_search(searches)
        for result in results:
            if "error" in result:
                logger.error(f"Поиск компаний: Typesense ответил ошибкой: {result}")
                raise RuntimeError(result["error"])
        return results


def _with_filter(search: dict[str, Any], filter_by: str | None) -> dict[str, Any]:
    return {**search, "filter_by": filter_by} if filter_by else search


def _companies_filter(city: str | None, client: str | None) -> str | None:
    """Город сервера и строка клиента. Строка одна — уходит как есть, как
    уходила до города: у старых сборок запрос не меняется ни на символ."""
    if city and client:
        return f"{city} && ({client})"
    return city or client


def _hit(document: dict[str, Any], seller: _Seller | None) -> dict[str, Any]:
    # Рядом с document, как у Typesense лежат highlights: документ компании
    # остаётся документом коллекции companies.
    return {
        "document": document,
        "matched_products": seller.products if seller else [],
        "matched_count": seller.count if seller else 0,
    }


def _name_ids(result: dict[str, Any]) -> list[str]:
    ids = (str((hit.get("document") or {}).get("id", "")) for hit in result.get("hits") or [])
    return [i for i in ids if i.isdigit()]


def _sellers(result: dict[str, Any], words: list[str]) -> list[_Seller]:
    """Продавцы по порядку: совпадение в категории, score, число товаров, ранг.

    Продавец без единого настоящего совпадения среди своих лучших товаров
    уходит: «ванна» → ламинат «Ван Грей» — это обрубок основы, а не ванна.
    Честных, но слабых не вырезаем, а опускаем — три товара в карточке сами
    показывают, что у компании нашлось.
    """
    ranked = []
    for group in result.get("grouped_hits") or []:
        key = group.get("group_key")
        company_id = str(key[0]) if isinstance(key, list) and key else ""
        # Typesense ставит лучшие совпадения группы первыми: если у первых
        # трёх только обрубки, ниже настоящих нет тем более.
        hits = [hit for hit in group.get("hits") or [] if _real_match(hit, words)]
        # id уходит в фильтр без кавычек — пропускаем только цифры.
        if not company_id.isdigit() or not hits:
            continue
        rank = (hits[0].get("document") or {}).get("company_priority_rank")
        count = int(group.get("found", 0))
        ranked.append((
            # По всем трём: название весит больше категории, и первым в группе
            # может стоять товар, совпавший названием.
            not any(_category_match(hit, words) for hit in hits),
            -_score(hits[0]),
            -count,
            rank if isinstance(rank, int) else float("inf"),
            _Seller(company_id, _cards(hits), count),
        ))
    # sorted устойчив: при полном равенстве остаётся порядок групп Typesense.
    return [seller for *_, seller in sorted(ranked, key=lambda s: s[:4])]


def _cards(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Найденные товары для полосы карточки. Без картинки — не кладём: полоса
    их всё равно выбросит, а matched_count их считает."""
    cards = []
    for hit in hits[:_MATCHED_LIMIT]:
        document = hit.get("document") or {}
        if document.get("image_thumbnail"):
            cards.append({field: document[field] for field in _CARD_FIELDS if field in document})
    return cards


def _real_match(hit: dict[str, Any], words: list[str]) -> bool:
    """Товар нашёлся настоящим словом — в названии или в категории.

    Строже товарной вкладки: там совпадение через синоним остаётся (его завели
    в словаре нарочно), здесь продавец с одними креслами по «стулу» не нужен —
    это решение дизайна от 18.09. Ищем здесь только по name и category_name,
    так что без настоящего слова в них товар нашёлся обрубком основы,
    префиксом, двойником или синонимом.
    """
    document = hit.get("document") or {}
    return has_real_word((document.get("name"), document.get("category_name")), words)


def _category_match(hit: dict[str, Any], words: list[str]) -> bool:
    """Запрос совпал в названии категории настоящим словом — полка так называется."""
    return has_real_word(((hit.get("document") or {}).get("category_name"),), words)


def _score(hit: dict[str, Any]) -> int:
    info = hit.get("text_match_info") or {}
    try:
        return int(info.get("score", hit.get("text_match", 0)))
    except (TypeError, ValueError):
        return 0
