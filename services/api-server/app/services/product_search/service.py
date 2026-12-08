"""Поиск товаров через api-server: мозаика компаний поверх пресета Typesense.

Дизайн: docs/plans/2026-09-16-products-search-design.md.

При `sort=relevance`:
1. Снимок: сгруппированный по компании запрос (`group_by=company_id`) даёт
   все компании выдачи, число их товаров и первое окно товаров каждой — только
   id и оценку. Там же `found`; фасеты — соседним обычным запросом.
2. `arrange` раскладывает компании по кругу внутри уровней схожести; когда у
   компании кончается окно, дочитываются следующие страницы того же общего
   запроса, и их товары раскладываются по компаниям. Дочитанное дописывается
   в снимок.
3. Страница — срез порядка и один запрос за полными документами.

Снимок — кэш, а не условие: порядок детерминирован, потерянный или битый
снимок просто пересчитывается, курсор приложению не нужен.

При явной сортировке мозаики нет: пользователь сам выбрал порядок, и запрос
уходит в Typesense как есть — минус мусор.

Мусор — товары, найденные обрубком основы, префиксом по нему или латинским
двойником, а не словом запроса (matching.py): «ванна» → ламинат «Ван Грей»,
«Дуб Ваниль», зеркало VANITY — 32 товара из 131 на проде. Снимок судит
кандидатов по их name и category_name и запоминает id мусора. Нашёлся мусор —
выдача (до _READ_ALL_MAX) дочитывается сразу, и счётчик с фильтрами сервер
считает сам по прочитанному, так что «Ламинат» не встаёт и среди категорий;
явная сортировка листает свой порядок без мусора полными страницами
(_sorted_order). Никогда — повторным запросом с `id:!=[…]`: лишний фильтр
меняет само множество (см. _sorted_order).
Два исключения: совпадение через синоним («стул» → «Кресла») мусором не
считается — словарь заводят нарочно; а если настоящего слова нет ни у одного
кандидата, запрос, видимо, с опечаткой («двирь»), и выдача остаётся как есть.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

from app.config import settings
from app.models.product_search import ProductSearchRequest, ProductSearchResponse, ProductSearchSort
from app.redis import SafeRedis
from app.services.product_search.arrange import TIER_SHIFT, Company, Item, arrange
from app.services.product_search.filters import build_filter_by, build_sort_by, normalize_query
from app.services.product_search.intent import head_first, intent_categories, names_category
from app.services.product_search.matching import has_real_word, is_junk, query_words
from app.services.product_search.refine import (
    Refinement,
    Vocabulary,
    build_vocabulary,
    property_fields,
    refine,
)
from app.typesense.client import get_typesense_client
from app.typesense.search_config import SEARCH_PRODUCTS_PRESET
from app.utils.logging import get_logger

logger = get_logger("services.product_search")

MultiSearch = Callable[[list[dict[str, Any]]], Awaitable[list[dict[str, Any]]]]

_COLLECTION = "products"
# Те же фасеты, что запрашивает приложение (ProductTypesenseQueryBuilder).
_FACET_BY = "category_name,has_discount,brand,is_custom"
_FACET_FIELDS = tuple(_FACET_BY.split(","))
_MAX_FACET_VALUES = 100
# name и category_name — чтобы судить, настоящим ли словом нашёлся товар. Не
# подсветкой: подсветка всех полей поиска поднимала время Typesense с 27 до
# 300 мс на запрос, а два коротких поля в ответе почти бесплатны. Поля фасетов —
# чтобы при мусоре посчитать фильтры самим, без мусора.
# category_ids — чтобы отличить товар из категории, которую называет запрос
# (intent.py), от товара, где то же слово лишь упомянуто в названии.
_CANDIDATE_FIELDS = ",".join(
    ("id", "company_id", "company_priority_rank", "name", "category_ids", *_FACET_FIELDS)
)
# До скольких найденных товаров выдача с мусором дочитывается сразу, чтобы
# счётчик и фильтры были точными. Четыре страницы по 250 — один вызов gather.
_READ_ALL_MAX = 1000
# Потолок per_page в Typesense; для групп это число компаний на страницу.
_GROUPS_PER_PAGE = 250
_FLAT_PER_PAGE = 250
# Сколько страниц общего запроса дочитывается за раз. Отдельными вызовами, не
# одним multi_search: его запросы Typesense выполняет по очереди, и 100-я
# страница `*` (67 страниц выдачи по 50–100 мс) шла 10 секунд.
_FLAT_PAGES_PER_FETCH = 6
# Версия формата снимка: сменили формат или алгоритм — старые ключи не читаются.
_SNAPSHOT_VERSION = 8


# Версия кэша фасетов по характеристикам.
_ATTR_FACETS_VERSION = 1
# Сколько живёт список полей f_*/fn_* из схемы. Поле новой характеристики
# появляется в схеме с первым проиндексированным товаром; до обновления списка
# фильтр по нему просто пуст, а не ошибка.
_KNOWN_FIELDS_TTL_SECONDS = 300

KnownFields = Callable[[], Awaitable[frozenset[str]]]
Categories = Callable[[], Awaitable[dict[int, str]]]
# Сколько живёт список категорий каталога в процессе.
_CATEGORIES_TTL_SECONDS = 600


_categories_cache: tuple[float, dict[int, str]] | None = None

Vocabularies = Callable[[], Awaitable[Vocabulary | None]]
# Словарь уточнений живёт час: новые значения характеристик появляются с
# импортом, а не каждую минуту.
_VOCABULARY_TTL_SECONDS = 3600
# Полей в одном запросе фасетов: все ~400 разом Typesense считает секундами,
# пачками параллельно — меньше секунды на весь индекс.
_VOCABULARY_FIELDS_PER_SEARCH = 60
_vocabulary_cache: tuple[float, Vocabulary] | None = None
_vocabulary_task: asyncio.Task | None = None


async def typesense_vocabulary() -> Vocabulary | None:
    """Словарь уточнений (refine.py) — не дожидаясь сборки.

    Сборка — около секунды фасетов по всему индексу, и запрос пользователя её не
    ждёт: нет словаря или он устарел — сборка уходит в фон, а поиск идёт со
    старым словарём или, при первом запуске процесса, без уточнений.
    """
    global _vocabulary_task
    now = time.monotonic()
    cached = _vocabulary_cache
    if (cached is None or cached[0] <= now) and (_vocabulary_task is None or _vocabulary_task.done()):
        _vocabulary_task = asyncio.create_task(_refresh_vocabulary())
    return cached[1] if cached is not None else None


async def _refresh_vocabulary() -> None:
    global _vocabulary_cache
    try:
        vocabulary = await load_vocabulary(typesense_multi_search, await typesense_known_fields())
    except Exception as e:  # noqa: BLE001 — фон: поиск идёт без уточнений, не падает
        logger.warning(f"Поиск товаров: не собрать словарь уточнений: {e}")
        return
    _vocabulary_cache = (time.monotonic() + _VOCABULARY_TTL_SECONDS, vocabulary)


async def load_vocabulary(multi_search: MultiSearch, known_fields: frozenset[str]) -> Vocabulary:
    """Фасеты по всем полям-свойствам опубликованных товаров → словарь."""
    fields = property_fields(known_fields)
    chunks = [
        fields[i:i + _VOCABULARY_FIELDS_PER_SEARCH]
        for i in range(0, len(fields), _VOCABULARY_FIELDS_PER_SEARCH)
    ]
    results = await asyncio.gather(*(
        multi_search([{
            "collection": _COLLECTION,
            "q": "*",
            "query_by": "name",
            "filter_by": "is_public:true && is_published:true",
            "facet_by": ",".join(chunk),
            "max_facet_values": _MAX_FACET_VALUES,
            "per_page": 0,
        }])
        for chunk in chunks
    ))
    facets = []
    for (result,) in results:
        if "error" in result:
            raise ProductSearchUnavailable(result["error"])
        facets += result.get("facet_counts") or []
    return build_vocabulary(facets, known_fields)


async def typesense_categories() -> dict[int, str]:
    """id → название публичных категорий каталога (коллекция catalog, ~190)."""
    global _categories_cache
    now = time.monotonic()
    if _categories_cache is not None and _categories_cache[0] > now:
        return _categories_cache[1]
    client = get_typesense_client()
    response = await asyncio.to_thread(
        client.collections["catalog"].documents.search,
        {
            "q": "*",
            "query_by": "name",
            "filter_by": "type:=category && is_public:true",
            "include_fields": "id,name",
            "per_page": 250,
        },
    )
    categories: dict[int, str] = {}
    for hit in response.get("hits") or []:
        document = hit.get("document") or {}
        raw_id, name = str(document.get("id", "")), document.get("name")
        digits = raw_id.removeprefix("cat_")
        if digits.isdigit() and isinstance(name, str) and name:
            categories[int(digits)] = name
    _categories_cache = (now + _CATEGORIES_TTL_SECONDS, categories)
    return categories


class ProductSearchUnavailable(Exception):
    """Typesense не ответил или ответил ошибкой."""


async def typesense_multi_search(searches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    client = get_typesense_client()
    response = await asyncio.to_thread(client.multi_search.perform, {"searches": searches}, {})
    return response["results"]


_known_fields_cache: tuple[float, frozenset[str]] | None = None


async def typesense_known_fields() -> frozenset[str]:
    """Поля фильтров по характеристикам, которые уже есть в схеме products.

    `f_.*`/`fn_.*` объявлены шаблоном, и конкретное поле Typesense заводит в
    схеме сам, когда видит его в документе. Фильтр или фасет по полю, которого
    там ещё нет, валит весь запрос — поэтому сервер сверяется со схемой.
    """
    global _known_fields_cache
    now = time.monotonic()
    if _known_fields_cache is not None and _known_fields_cache[0] > now:
        return _known_fields_cache[1]
    client = get_typesense_client()
    schema = await asyncio.to_thread(client.collections[_COLLECTION].retrieve)
    fields = frozenset(
        f["name"] for f in schema.get("fields", [])
        if isinstance(f.get("name"), str)
        and f["name"].startswith(("f_", "fn_"))
        and ".*" not in f["name"]
    )
    _known_fields_cache = (now + _KNOWN_FIELDS_TTL_SECONDS, fields)
    return fields


class ProductSearchService:
    def __init__(
        self,
        redis: SafeRedis,
        *,
        multi_search: MultiSearch = typesense_multi_search,
        known_fields: KnownFields = typesense_known_fields,
        categories: Categories = typesense_categories,
        vocabulary: Vocabularies = typesense_vocabulary,
        preset: str | None = None,
        window: int | None = None,
        flat_page_size: int = _FLAT_PER_PAGE,
        block: int | None = None,
        priority_block: int | None = None,
        cache_ttl: int | None = None,
    ) -> None:
        self._redis = redis
        self._multi_search = multi_search
        self._known_fields = known_fields
        self._preset = preset or settings.PRODUCT_SEARCH_PRESET
        self._window = window or settings.PRODUCT_SEARCH_WINDOW
        self._flat_page_size = flat_page_size
        self._block = block or settings.PRODUCT_SEARCH_BLOCK
        self._priority_block = priority_block or settings.PRODUCT_SEARCH_PRIORITY_BLOCK
        self._cache_ttl = cache_ttl or settings.PRODUCT_SEARCH_CACHE_TTL_SECONDS
        self._categories = categories
        self._vocabulary = vocabulary
        # Состояние одного поиска: search() задаёт их первым делом.
        self._intent: frozenset[int] = frozenset()
        self._refinement = Refinement("*")

    async def search(self, req: ProductSearchRequest) -> ProductSearchResponse:
        q = normalize_query(req.q)
        self._intent = frozenset()
        self._refinement = Refinement(q)
        categories: dict[int, str] = {}
        if q != "*":
            categories = await self._categories_or_none()
            q = head_first(q, categories)
            self._intent = intent_categories(query_words(q), categories)
        known = await self._fields_for(req)
        filter_by = build_filter_by(req, known)
        if req.sort is not ProductSearchSort.RELEVANCE:
            # Явная сортировка — порядок выбрал человек; уточнения работают
            # подъёмом, а подъёма тут нет, поэтому запрос ищется целиком.
            return await self._sorted(req, q, filter_by, known)

        if self._intent and settings.PRODUCT_SEARCH_REFINE:
            names = list(categories.values())
            self._refinement = refine(
                q, await self._vocabulary_or_none(), lambda word: names_category(word, names)
            )
            q = self._refinement.q

        key = self._snapshot_key(q, filter_by)
        snapshot = await self._snapshot(key, q, filter_by)
        companies = _companies_from(snapshot)

        pages_before = snapshot["flat_pages"]

        async def fetch(to_extend: list[Company]) -> None:
            await self._read_further(q, filter_by, snapshot, companies, to_extend)

        start = (req.page - 1) * req.per_page
        end = start + req.per_page
        order = await arrange(
            companies, count=end, fetch=fetch, seed=self._shuffle_seed(q, filter_by),
            block=self._block, priority_block=self._priority_block,
        )
        if snapshot["flat_pages"] != pages_before:
            snapshot["companies"] = _companies_to(companies)
            await self._save_snapshot(key, snapshot)

        page_ids = order[start:end]
        hits = await self._documents_by_id(page_ids, filter_by) if page_ids else []
        return ProductSearchResponse(
            found=snapshot["found"],
            page=req.page,
            per_page=req.per_page,
            hits=hits,
            facet_counts=await self._facet_counts(req, q, filter_by, known, snapshot["facet_counts"]),
            refinements=self._refinement.chips() or None,
        )

    # ─── Смысл запроса ───────────────────────────────────────────────────────

    async def _categories_or_none(self) -> dict[int, str]:
        """Категории каталога; не прочитались — поиск идёт без смысла, как раньше."""
        try:
            return await self._categories()
        except Exception as e:
            logger.warning(f"Поиск товаров: не прочитать категории каталога: {e}")
            return {}

    async def _vocabulary_or_none(self) -> Vocabulary | None:
        """Словарь уточнений; нет — поиск идёт текстом целиком, как раньше."""
        try:
            return await self._vocabulary()
        except Exception as e:
            logger.warning(f"Поиск товаров: нет словаря уточнений: {e}")
            return None

    # ─── Характеристики ──────────────────────────────────────────────────────

    async def _fields_for(self, req: ProductSearchRequest) -> frozenset[str] | None:
        """Известные поля f_*/fn_* — только если запрос их касается: обычный
        поиск не платит за чтение схемы."""
        if not req.attributes and not (req.facets and req.facet_attributes):
            return None
        try:
            return await self._known_fields()
        except Exception as e:
            logger.error(f"Поиск товаров: не прочитать схему Typesense: {e}")
            raise ProductSearchUnavailable from e

    async def _facet_counts(
        self,
        req: ProductSearchRequest,
        q: str,
        filter_by: str,
        known: frozenset[str] | None,
        base: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]] | None:
        if not req.facets:
            return None
        return [*(base or []), *await self._attribute_facets(req, q, filter_by, known)]

    async def _attribute_facets(
        self, req: ProductSearchRequest, q: str, filter_by: str, known: frozenset[str] | None
    ) -> list[dict[str, Any]]:
        """Фасеты для шторки по полям facet_attributes, в их порядке.

        По уже выбранной характеристике счётчики считаются без её собственного
        условия: выбрал «серый» — «белый» и «бежевый» остаются в шторке со
        своими числами, а ползунок ширины не сжимается до выбранного. Это
        отдельный запрос на каждую выбранную характеристику, все — одним
        multi_search.

        Считает Typesense, мусор поиска по тексту (см. начало модуля) в эти
        числа входит: в листинге категории (q="*") мусора нет, а в поиске по
        тексту точность шторки не стоит полного чтения выдачи на каждый выбор.

        Поле, которого нет в схеме, приходит пустым фасетом, а не ошибкой.
        """
        fields = list(dict.fromkeys(req.facet_attributes))
        if not fields:
            return []
        key = self._attr_facets_key(q, filter_by, fields)
        cached = await self._redis.get(key)
        if cached:
            try:
                facets = json.loads(cached)
                if isinstance(facets, list) and all(isinstance(f, dict) for f in facets):
                    return facets
            except ValueError:
                pass

        present = [f for f in fields if known is None or f in known]
        selected = {a.field for a in req.attributes}
        plain = [f for f in present if f not in selected]
        searches = []
        if plain:
            searches.append(self._facet_search(q, filter_by, plain))
        for field in present:
            if field in selected:
                searches.append(self._facet_search(q, build_filter_by(req, known, exclude=field), [field]))
        results = await self._call(searches) if searches else []

        by_field: dict[str, dict[str, Any]] = {}
        for result in results:
            for facet in result.get("facet_counts") or []:
                name = facet.get("field_name")
                if isinstance(name, str) and name in fields:
                    by_field.setdefault(name, facet)
        facets = [by_field.get(f) or _empty_facet(f) for f in fields]
        await self._redis.set(key, json.dumps(facets, ensure_ascii=False), ex=self._cache_ttl)
        return facets

    def _facet_search(self, q: str, filter_by: str, fields: list[str]) -> dict[str, Any]:
        return {
            **self._base(q, filter_by),
            "facet_by": ",".join(fields),
            "max_facet_values": _MAX_FACET_VALUES,
            "per_page": 0,
        }

    def _attr_facets_key(self, q: str, filter_by: str, fields: list[str]) -> str:
        raw = json.dumps([_ATTR_FACETS_VERSION, self._preset, q, filter_by, fields], ensure_ascii=False)
        return "psearch:facets:" + hashlib.sha256(raw.encode()).hexdigest()

    # ─── Явная сортировка ────────────────────────────────────────────────────

    async def _sorted(
        self, req: ProductSearchRequest, q: str, filter_by: str, known: frozenset[str] | None = None
    ) -> ProductSearchResponse:
        # Мусор знает снимок: приложение держит сортировку, пока человек вводит
        # новые запросы, так что снимка может ещё не быть — строим.
        snapshot = await self._snapshot(self._snapshot_key(q, filter_by), q, filter_by) if q != "*" else None
        if snapshot and snapshot["junk"] and snapshot["read_whole"]:
            # Мусор есть, выдача целиком известна: порядок без мусора — один
            # раз и в кэш, страница — его срез. Страницы полные, found честный:
            # приложение листает, пока page × per_page < found, и короткие
            # страницы останавливали его раньше конца (прод, «ванна» по цене:
            # 69 товаров из 99).
            order = await self._sorted_order(q, filter_by, req.sort, snapshot)
            start = (req.page - 1) * req.per_page
            page_ids = order[start:start + req.per_page]
            return ProductSearchResponse(
                found=len(order),
                page=req.page,
                per_page=req.per_page,
                hits=await self._documents_by_id(page_ids, filter_by) if page_ids else [],
                facet_counts=await self._facet_counts(req, q, filter_by, known, snapshot["facet_counts"]),
            )
        search = {
            **self._base(q, filter_by),
            "sort_by": build_sort_by(req.sort),
            "page": req.page,
            "per_page": req.per_page,
        }
        if req.facets:
            search |= {"facet_by": _FACET_BY, "max_facet_values": _MAX_FACET_VALUES}
        (result,) = await self._call([search])
        hits = _documents(result)
        if snapshot and snapshot["filters_junk"]:
            # Выдача больше _READ_ALL_MAX или мусор нашёлся только за окном:
            # выбрасываем его со страницы. found — как у Typesense, чтобы
            # приложение долистало до конца; страницы выходят короче.
            words = query_words(q)
            hits = [hit for hit in hits if not _junk(hit, words)]
        return ProductSearchResponse(
            found=result.get("found", 0),
            page=req.page,
            per_page=req.per_page,
            hits=hits,
            facet_counts=await self._facet_counts(req, q, filter_by, known, result.get("facet_counts")),
        )

    async def _sorted_order(
        self, q: str, filter_by: str, sort: ProductSearchSort, snapshot: dict[str, Any]
    ) -> list[str]:
        """id выдачи в выбранном порядке, без мусора; кэш — как у снимка.

        Не фильтром `id:!=[…]` и не `id:=[…]`: лишний фильтр меняет само
        множество — Typesense разворачивает префикс среди уже отфильтрованного,
        и на проде «полы» с `id:!=[мусор]` дали 100 товаров вместо 81, с
        POLTRONA FRAU. Тот же запрос, что у снимка, только с сортировкой, —
        то же множество.
        """
        key = self._sorted_key(q, filter_by, sort)
        cached = await self._redis.get(key)
        if cached:
            try:
                order = json.loads(cached)
                if isinstance(order, list) and all(isinstance(i, str) for i in order):
                    return order
            except ValueError:
                pass
        base = {
            **self._candidates_base(q, filter_by),
            "include_fields": "id,name,category_name",
            "sort_by": build_sort_by(sort),
            "per_page": self._flat_page_size,
        }
        pages = -(-snapshot["found_docs"] // self._flat_page_size)
        results = [
            result
            for (result,) in await asyncio.gather(*(
                self._call([{**base, "page": page}]) for page in range(1, pages + 1)
            ))
        ]
        words = query_words(q)
        junk = set(snapshot["junk"])
        order, seen = [], set()
        for result in results:
            for hit in result.get("hits") or []:
                item = _item(hit)
                if item is None or item.id in seen:
                    continue
                seen.add(item.id)
                if item.id not in junk and not _junk(hit, words):
                    order.append(item.id)
        await self._redis.set(key, json.dumps(order), ex=self._cache_ttl)
        return order

    # ─── Снимок ──────────────────────────────────────────────────────────────

    def _snapshot_key(self, q: str, filter_by: str) -> str:
        raw = json.dumps(
            [_SNAPSHOT_VERSION, self._preset, q, filter_by, self._window, self._refinement.signature],
            ensure_ascii=False,
        )
        return "psearch:" + hashlib.sha256(raw.encode()).hexdigest()

    def _sorted_key(self, q: str, filter_by: str, sort: ProductSearchSort) -> str:
        raw = json.dumps(
            [_SNAPSHOT_VERSION, self._preset, q, filter_by, sort.value], ensure_ascii=False
        )
        return "psearch:sorted:" + hashlib.sha256(raw.encode()).hexdigest()

    def _shuffle_seed(self, q: str, filter_by: str) -> str:
        # Жребий мозаики — от смысла поиска, не от ключа снимка: в ключ входит
        # окно, а порядок от размера окна зависеть не должен.
        return json.dumps([self._preset, q, filter_by, *self._refinement.signature], ensure_ascii=False)

    async def _snapshot(self, key: str, q: str, filter_by: str) -> dict[str, Any]:
        snapshot = await self._load_snapshot(key)
        if snapshot is None:
            snapshot = await self._build_snapshot(q, filter_by)
            await self._save_snapshot(key, snapshot)
        return snapshot

    async def _load_snapshot(self, key: str) -> dict[str, Any] | None:
        cached = await self._redis.get(key)
        if not cached:
            return None
        try:
            snapshot = json.loads(cached)
            _companies_from(snapshot)
            if (
                isinstance(snapshot["found"], int)
                and isinstance(snapshot["found_docs"], int)
                and isinstance(snapshot["flat_pages"], int)
                and isinstance(snapshot["facet_counts"], list)
                and isinstance(snapshot["junk"], list)
                and isinstance(snapshot["filters_junk"], bool)
                and isinstance(snapshot["read_whole"], bool)
            ):
                return snapshot
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
        logger.warning(f"Поиск товаров: битый снимок {key}, пересчитываю")
        return None

    async def _save_snapshot(self, key: str, snapshot: dict[str, Any]) -> None:
        await self._redis.set(key, json.dumps(snapshot, ensure_ascii=False), ex=self._cache_ttl)

    async def _build_snapshot(self, q: str, filter_by: str) -> dict[str, Any]:
        base = {
            **self._candidates_base(q, filter_by),
            "group_by": "company_id",
            "group_limit": self._window,
            "per_page": _GROUPS_PER_PAGE,
        }
        # Фасеты — отдельным обычным запросом: при group_by Typesense считает
        # их по группам («Рулонные обои: 2» вместо 2323 на проде).
        facets_search = {
            **self._base(q, filter_by),
            "facet_by": _FACET_BY,
            "max_facet_values": _MAX_FACET_VALUES,
            "per_page": 0,
        }
        head, facets = await self._call([{**base, "page": 1}, facets_search])
        groups = list(head.get("grouped_hits") or [])
        total_groups = head.get("found", 0)
        page = 1
        # Больше 250 компаний в одной выдаче сегодня не бывает (их всего ~45),
        # но молча терять компании с 251-й нельзя.
        while len(groups) < total_groups:
            page += 1
            (more,) = await self._call([{**base, "page": page}])
            batch = more.get("grouped_hits") or []
            if not batch:
                break
            groups += batch

        words = query_words(q)
        # Фильтр мусора включается, только если настоящее слово есть хоть у
        # кого-то: иначе запрос сам с опечаткой, и Typesense нашёл лучшее, что мог.
        filters_junk = q != "*" and any(
            _real(hit, words) for group in groups for hit in group.get("hits") or []
        )
        junk: list[str] = []
        kept_docs: list[dict[str, Any]] = []
        companies = []
        read_whole = True
        for group in groups:
            hits = group.get("hits") or []
            kept_hits = []
            for hit in hits:
                item = _item(hit)
                if item is None:
                    continue
                if filters_junk and _junk(hit, words):
                    junk.append(item.id)
                else:
                    kept_hits.append((item, hit))
                    kept_docs.append(hit.get("document") or {})
            kept = _settle(kept_hits, self._intent, words, self._refinement)
            found = int(group.get("found", len(hits)))
            read_whole = read_whole and found <= len(hits)
            # Всё окно — мусор, а за окном ещё есть товары: компания ждёт
            # дочитывания, настоящие у неё могут быть ниже (их отбросим, если нет).
            if not kept and found <= len(hits):
                continue
            companies.append(Company(
                id=_company_id(group.get("group_key")),
                # Группа прочитана целиком — её мусор известен весь; иначе
                # вычитаем то, что видели, а остальное выяснит дочитывание.
                total=len(kept) if found <= len(hits) else found - (len(hits) - len(kept)),
                priority_rank=_rank(hits[0]),
                items=kept,
            ))
        found_docs = head.get("found_docs", 0)
        snapshot = {
            "found": found_docs,
            # Всё, что нашёл Typesense, мусор тоже: столько читает дочитывание.
            "found_docs": found_docs,
            # Сколько страниц общего запроса уже разложено по компаниям.
            "flat_pages": 0,
            "facet_counts": facets.get("facet_counts") or [],
            "filters_junk": filters_junk,
            "junk": junk,
        }
        if junk:
            # Счётчик и фильтры — без мусора: иначе по «ванне» среди категорий
            # стоял бы «Ламинат». Считаем сами, по прочитанному, — не повторным
            # запросом с `id:!=[…]`: лишний фильтр меняет само множество (см.
            # _sorted). Для точности выдача нужна целиком — дочитываем сразу.
            if not read_whole and found_docs <= _READ_ALL_MAX:
                await self._read_pages(q, filter_by, snapshot, companies, lambda: True, kept_docs)
                read_whole = True
                for company in companies:
                    company.total = len(company.items)
            if read_whole:
                snapshot["found"] = len(kept_docs)
                snapshot["facet_counts"] = _facets(kept_docs)
            else:
                # Слишком большая выдача: вычитаем известный мусор, фильтры —
                # как их посчитал Typesense.
                snapshot["found"] = found_docs - len(junk)
        # Выдача прочитана целиком — явная сортировка может взять её порядок
        # без мусора и листать полными страницами.
        snapshot["read_whole"] = read_whole
        # Компании без единого настоящего товара — мимо. До дочитывания их
        # держали: настоящие могли найтись за окном.
        snapshot["companies"] = _companies_to([c for c in companies if c.items])
        return snapshot

    async def _read_further(
        self,
        q: str,
        filter_by: str,
        snapshot: dict[str, Any],
        companies: list[Company],
        wanted: list[Company],
    ) -> None:
        """Дочитать общую выдачу, пока у каждой из wanted не появятся новые товары."""
        start_len = {id(c): len(c.items) for c in wanted}

        def hungry() -> list[Company]:
            return [c for c in wanted if len(c.items) == start_len[id(c)]]

        await self._read_pages(q, filter_by, snapshot, companies, lambda: bool(hungry()))

        # Выдача дочитана до конца, а товаров компании меньше, чем обещала
        # группа (индекс поменялся): компания кончается на том, что есть.
        for c in hungry():
            c.total = len(c.items)

    async def _read_pages(
        self,
        q: str,
        filter_by: str,
        snapshot: dict[str, Any],
        companies: list[Company],
        more: Callable[[], bool],
        kept_docs: list[dict[str, Any]] | None = None,
    ) -> None:
        """Читать страницы общей выдачи, пока more() и пока они есть, раскладывая
        товары по компаниям.

        Не фильтром по компании: Typesense подбирает варианты слов (опечатки,
        префиксы) уже с учётом фильтра, и `company_id:=16` по «обоям» нашёл 410
        товаров против 204 той же компании в общем поиске. Общий запрос — то же
        множество, что у групп, и в том же порядке внутри компании (сверено на
        проде), поэтому его товары просто дописываются своим компаниям.

        Мусор отбрасывается тем же правилом, что при сборке снимка, и
        дописывается в его список — для явной сортировки.
        """
        base = {**self._candidates_base(q, filter_by), "per_page": self._flat_page_size}
        by_id = {c.id: c for c in companies}
        known = {c.id: {item.id for item in c.items} for c in companies}
        # Мусор в общей выдаче остаётся — страниц столько, сколько нашёл Typesense.
        total_pages = -(-snapshot["found_docs"] // self._flat_page_size)
        words = query_words(q)
        junk = set(snapshot["junk"])

        while more() and snapshot["flat_pages"] < total_pages:
            first = snapshot["flat_pages"] + 1
            last = min(first + _FLAT_PAGES_PER_FETCH - 1, total_pages)
            results = [
                result
                for (result,) in await asyncio.gather(*(
                    self._call([{**base, "page": page}]) for page in range(first, last + 1)
                ))
            ]
            # Страницы раскладываются строго по порядку: товары компании с
            # ранних страниц обязаны встать раньше товаров с поздних. Порядок
            # «сначала категория запроса» уже дала сортировка Typesense.
            for result in results:
                for hit in result.get("hits") or []:
                    company = by_id.get(_doc_company_id(hit))
                    item = _item(hit)
                    if company is None or item is None or item.id in known[company.id] or item.id in junk:
                        continue
                    known[company.id].add(item.id)
                    if snapshot["filters_junk"] and _junk(hit, words):
                        junk.add(item.id)
                        snapshot["junk"].append(item.id)
                        continue
                    item.lead = _lead(hit, self._intent, words, self._refinement)
                    company.items.append(item)
                    if kept_docs is not None:
                        kept_docs.append(hit.get("document") or {})
            snapshot["flat_pages"] = last

    # ─── Страница ────────────────────────────────────────────────────────────

    async def _documents_by_id(self, ids: list[str], filter_by: str) -> list[dict[str, Any]]:
        # Те же фильтры, что у поиска: товар, снятый с публикации после снимка,
        # на страницу не попадёт (страница станет короче).
        search = {
            **self._base("*", f"id:=[{','.join(ids)}] && {filter_by}"),
            "page": 1,
            "per_page": len(ids),
        }
        (result,) = await self._call([search])
        by_id = {hit["document"]["id"]: hit for hit in _documents(result)}
        return [by_id[i] for i in ids if i in by_id]

    # ─── Typesense ───────────────────────────────────────────────────────────

    def _base(self, q: str, filter_by: str) -> dict[str, Any]:
        return {"collection": _COLLECTION, "preset": self._preset, "q": q, "filter_by": filter_by}

    def _candidates_base(self, q: str, filter_by: str) -> dict[str, Any]:
        fields = _CANDIDATE_FIELDS
        if self._refinement.constraints:
            # Уровень товара мозаика считает по документу — поля уточнений нужны в нём.
            fields = ",".join([fields, *sorted(self._refinement.fields)])
        base = {**self._base(q, filter_by), "include_fields": fields, "highlight_fields": "none"}
        boost = _boost(self._intent, self._refinement)
        if boost:
            # Товары из категорий запроса и подходящие под уточнения — первыми у
            # каждой компании, при любом окне: порядок даёт Typesense, а не
            # перестановка прочитанного. Явная сортировка (_sorted_order)
            # перекрывает это своим sort_by.
            base["sort_by"] = f"{boost}:desc,{SEARCH_PRODUCTS_PRESET['sort_by']}"
        return base

    async def _call(self, searches: list[dict[str, Any]]) -> list[dict[str, Any]]:
        try:
            results = await self._multi_search(searches)
        except Exception as e:
            logger.error(f"Поиск товаров: Typesense недоступен: {e}")
            raise ProductSearchUnavailable from e
        for result in results:
            if "error" in result:
                # 4xx здесь — ошибка нашего запроса (пресет, поле), а не клиента:
                # фильтры собирает сервер. Поэтому тоже 503, но громко в лог.
                logger.error(f"Поиск товаров: Typesense ответил ошибкой: {result}")
                raise ProductSearchUnavailable
        return results


def _texts(hit: dict[str, Any]) -> tuple[str | None, str | None]:
    document = hit.get("document") or {}
    return document.get("name"), document.get("category_name")


def _real(hit: dict[str, Any], words: list[str]) -> bool:
    return has_real_word(_texts(hit), words)


def _junk(hit: dict[str, Any], words: list[str]) -> bool:
    return is_junk(_texts(hit), words)


def _facets(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Фасеты по прочитанным документам — в той же форме, что у Typesense
    (приложение читает `counts[].value`/`count`). Булевы значения — строками
    "true"/"false", как их отдаёт Typesense; порядок — по убыванию числа."""
    facets = []
    for field in _FACET_FIELDS:
        counts: dict[str, int] = {}
        for doc in docs:
            value = doc.get(field)
            if value is None or value == "":
                continue
            key = ("true" if value else "false") if isinstance(value, bool) else str(value)
            counts[key] = counts.get(key, 0) + 1
        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:_MAX_FACET_VALUES]
        facets.append({
            "counts": [{"count": n, "highlighted": v, "value": v} for v, n in top],
            "field_name": field,
            "sampled": False,
            "stats": {"total_values": len(counts)},
        })
    return facets


def _empty_facet(field: str) -> dict[str, Any]:
    # Форма Typesense: у характеристики, которую ещё никто не заполнил, — ноль значений.
    return {"counts": [], "field_name": field, "sampled": False, "stats": {"total_values": 0}}


def _documents(result: dict[str, Any]) -> list[dict[str, Any]]:
    # Наружу — только документ: подсветка и оценки описывают служебный запрос
    # за id, а не пользовательский, и только сбили бы клиента.
    return [{"document": hit["document"]} for hit in result.get("hits", []) if "document" in hit]


def _item(hit: dict[str, Any]) -> Item | None:
    doc_id = str((hit.get("document") or {}).get("id", ""))
    # id уходит в фильтр без кавычек — пропускаем только цифры.
    if not doc_id.isdigit():
        return None
    info = hit.get("text_match_info") or {}
    try:
        score = int(info.get("score", hit.get("text_match", 0)))
    except (TypeError, ValueError):
        score = 0
    return Item(id=doc_id, score=score)


def _name_key(hit: dict[str, Any]) -> str:
    return " ".join(query_words(str((hit.get("document") or {}).get("name") or "")))


def _in_intent(hit: dict[str, Any], intent: frozenset[int]) -> bool:
    ids = (hit.get("document") or {}).get("category_ids")
    return bool(intent) and isinstance(ids, list) and any(i in intent for i in ids)


def _head_word(hit: dict[str, Any]) -> str | None:
    """Первое слово названия без артикулов: «П5 Плинтус напольный» → «плинтус»."""
    for word in query_words(str((hit.get("document") or {}).get("name") or "")):
        if len(word) >= 3 and word.isalpha():
            return word
    return None


def _is_the_product(hit: dict[str, Any], intent: frozenset[int], words: list[str]) -> bool:
    """Товар — то, что ищут: из категории запроса или назван словом запроса.

    Второе — для товара, заведённого в соседнюю категорию: плинтусы одной
    компании в «Лепнине и молдингах» уступали всей «Плинтусам и порогам»
    другой (прод, «плинтус», 2026-11-23). Слово — первое в названии: обои «…
    для кухни» кухней не становятся.
    """
    if _in_intent(hit, intent):
        return True
    head = _head_word(hit)
    return bool(intent) and head is not None and has_real_word([head], words)


# Вес «тот ли это товар» в уровне: больше любого уровня уточнений (0..3).
_PRODUCT_WEIGHT = 4


def _lead(
    hit: dict[str, Any], intent: frozenset[int], words: list[str], refinement: Refinement
) -> int:
    """Уровень товара: тот ли это товар и насколько подходит под уточнения.

    Сначала товар запроса — по уточнениям от «все точно» (7) через «все, с
    оттенком» и «часть» до «без уточнений» (4); затем чужие товары так же
    (3..0). Тот же порядок, что у `_boost`: мозаика и Typesense обязаны ставить
    товары одинаково.
    """
    document = hit.get("document") or {}
    return _PRODUCT_WEIGHT * int(_is_the_product(hit, intent, words)) + refinement.level(document)


def _boost(intent: frozenset[int], refinement: Refinement) -> str | None:
    """`_eval` для sort_by — уровни `_lead`, от старшего: у Typesense товар
    получает вес первого условия, под которое подошёл (сверено на проде).

    Только категорийная половина «того ли товара»: правило первого слова
    названия в фильтр не выражается и действует в первом окне (`_settle`).
    """
    in_intent = f"category_ids:=[{','.join(str(i) for i in sorted(intent))}]" if intent else None
    if not refinement.constraints:
        return f"_eval({in_intent})" if in_intent else None
    levels: list[tuple[str, int]] = []
    if in_intent:
        levels += [(f"{in_intent} && ({e})", _PRODUCT_WEIGHT + w) for e, w in refinement.expressions()]
        levels.append((in_intent, _PRODUCT_WEIGHT))
    levels += refinement.expressions()
    return "_eval([" + ", ".join(f"({expression}):{weight}" for expression, weight in levels) + "])"


def _settle(
    entries: list[tuple[Item, dict[str, Any]]],
    intent: frozenset[int],
    words: list[str],
    refinement: Refinement | None = None,
) -> list[Item]:
    """Первое окно компании: уровень товара и повторы названия — назад.

    Повтор названия (варианты одной доски по размерам — 12 одинаковых карточек
    «паркета» подряд на проде) уходит за уникальные товары того же уровня и
    теряет первенство категории запроса, но не пропадает. Только в первом окне: оно собирается один раз и лежит в
    снимке, поэтому страницы остаются срезами одного порядка. Окно — 99
    товаров компании, дальше первой страницы повторы почти не доживают.
    Сортировка устойчивая: при равном уровне — порядок Typesense.
    """
    seen: set[str] = set()
    for item, hit in entries:
        name = _name_key(hit)
        item.unique = int(not name or name not in seen)
        # Повтор не получает и первенства категории: иначе 20 одинаковых
        # карточек одного плинтуса из «Плинтусов» стояли выше настоящих
        # плинтусов другой компании, заведённых в «Лепнину» (прод, 2026-11-23).
        refinement = refinement or Refinement("*")
        lead = _lead(hit, intent, words, refinement)
        # Повтор, подходящий под все уточнения, остаётся среди подходящих:
        # «диван велюр» — велюровые цвета «Ричи» нужнее велюра нет вовсе.
        # Без уточнений повтор теряет уровень целиком (плинтусы, см. выше).
        item.lead = lead if item.unique or refinement.level(hit.get("document") or {}) >= 2 else 0
        seen.add(name)
    return sorted(
        (item for item, _ in entries),
        key=lambda it: (-it.lead, -(it.score >> TIER_SHIFT), -it.unique),
    )


def _doc_company_id(hit: dict[str, Any]) -> int | None:
    value = (hit.get("document") or {}).get("company_id")
    return value if isinstance(value, int) else None


def _rank(hit: dict[str, Any]) -> int | None:
    rank = (hit.get("document") or {}).get("company_priority_rank")
    return rank if isinstance(rank, int) else None


def _company_id(group_key: Any) -> int | None:
    value = group_key[0] if isinstance(group_key, list) and group_key else None
    try:
        return int(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


def _companies_to(companies: list[Company]) -> list[dict[str, Any]]:
    return [
        {
            "id": c.id, "total": c.total, "rank": c.priority_rank,
            "items": [[i.id, i.score, i.lead, i.unique] for i in c.items],
        }
        for c in companies
    ]


def _companies_from(snapshot: dict[str, Any]) -> list[Company]:
    return [
        Company(
            id=c["id"],
            total=int(c["total"]),
            priority_rank=c["rank"],
            items=[
                Item(id=str(i), score=int(s), lead=int(lead), unique=int(unique))
                for i, s, lead, unique in c["items"]
            ],
        )
        for c in snapshot["companies"]
    ]
