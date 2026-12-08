"""Каталог ленты товаров в памяти процесса и отбор раздела из него.

Раньше пул собирал один SQL на каждую первую страницу: он проходил весь
каталог (12 тысяч публичных товаров, ~230 МБ таблиц с описаниями и
картинками) на каждое открытие ленты — 650 мс на проде, а на машине с 4 ГБ
памяти такой проход ещё и вытеснял из кэша базы всё остальное. Теперь база
видит один такой запрос раз в FEED_PRODUCTS_CATALOG_TTL_SECONDS: каталог —
узкие строки без описаний — живёт в памяти, отсортированный по
предварительному баллу, и отбор под раздел и город идёт по нему.

Предварительный балл и сортировка считаются при обновлении, не на запрос: от
запроса зависит только фильтр. Свежесть, замороженная
на пять минут, ничего не ломает — SQL брал now() в момент запроса, то есть
балл при пересборке потерянного снимка «плыл» и раньше, и контракт приложения
это уже оговаривает.

В памяти, а не в Redis: 12 тысяч строк — это ~1 МБ JSON, и GET с разбором
стоили бы ~30 мс на каждую первую страницу, а воркер uvicorn один — общий кэш
делить не с кем. Снимок порядка сессии остаётся в Redis: он должен переживать
процесс, чтобы работал курсор.

Отбор — все показываемые товары раздела (категория с поддеревом, комната,
город, скидка), без потолка: с products_v3 лента идёт кругами по компаниям до
последнего товара раздела (services/feed/company_layout.py). Прежний пул из 600
тёплых и 200 холодных с квотой компании обрывал ленту на ~800 карточках и
решал, какие товары вообще попадут в выдачу, — теперь это решают приоритет
компании и круги.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from app.config import settings
from app.services.feed.product_ranking import ProductCandidate, preliminary_score
from app.utils.logging import get_logger

logger = get_logger("feed.catalog")

# Кэш старше стольких интервалов обновления пересобирается прямо на запросе:
# значит, фоновый цикл его не обновляет, и вечно старый каталог хуже одной
# медленной страницы.
_STALE_FACTOR = 3


@dataclass(frozen=True)
class CatalogProduct(ProductCandidate):
    company_id: int
    category_id: int
    is_nationwide: bool
    prelim: float
    has_discount: bool = False
    # Выбран компанией для первого показа (products.feed_featured_at).
    is_featured: bool = False
    # Близость категории товара к открытому разделу, меньше — ближе. В каталоге
    # пустая: её ставит источник под конкретный раздел (ProductsFeedSource).
    tier: tuple[int, ...] = ()


@dataclass(frozen=True)
class ProductCatalog:
    """Показываемые товары по убыванию предварительного балла (при равенстве —
    по убыванию id, как в прежнем SQL) и города компаний."""

    products: tuple[CatalogProduct, ...]
    company_cities: Mapping[int, frozenset[int]]
    built_at: float  # time.monotonic()


def build_catalog(
    rows: Iterable[Mapping],
    city_rows: Iterable[Mapping],
    *,
    now: datetime,
    tau_days: float,
    ctr_smoothing: int,
    cart_smoothing: int,
) -> ProductCatalog:
    products = []
    for r in rows:
        candidate = ProductCandidate(
            id=int(r["id"]),
            author_key=f"company:{r['company_id']}",
            quality_score=float(r.get("quality_score") or 0.0),
            created_at=r["created_at"],
            impressions_30d=int(r.get("impressions_30d") or 0),
            views_30d=int(r.get("views_30d") or 0),
            cart_30d=int(r.get("cart_30d") or 0),
            manual_rank=r.get("priority_rank"),
        )
        prelim = preliminary_score(
            candidate, now=now, tau_days=tau_days,
            ctr_smoothing=ctr_smoothing, cart_smoothing=cart_smoothing,
        )
        products.append(CatalogProduct(
            **vars(candidate),
            company_id=int(r["company_id"]),
            category_id=int(r["category_id"]),
            is_nationwide=bool(r.get("is_nationwide")),
            prelim=prelim,
            has_discount=bool(r.get("has_discount")),
            is_featured=bool(r.get("is_featured")),
        ))
    products.sort(key=lambda p: (-p.prelim, -p.id))
    cities: dict[int, set[int]] = {}
    for r in city_rows:
        cities.setdefault(int(r["company_id"]), set()).add(int(r["city_id"]))
    return ProductCatalog(
        products=tuple(products),
        company_cities={company: frozenset(ids) for company, ids in cities.items()},
        built_at=time.monotonic(),
    )


def select_scope(
    catalog: ProductCatalog,
    *,
    category_ids: Collection[int] | None,
    city_id: int | None,
    discount_only: bool = False,
) -> list[CatalogProduct]:
    """Все показываемые товары раздела в порядке каталога. Чистая функция.

    None в category_ids — фильтра по категории нет («Рекомендуем»), пустой
    набор — раздел ни на что не указывает. Город оставляет федеральные
    компании и компании с этим городом в city_company.
    """
    categories = None if category_ids is None else set(category_ids)
    if categories is not None and not categories:
        return []
    cities = catalog.company_cities

    def eligible(p: CatalogProduct) -> bool:
        if discount_only and not p.has_discount:
            return False
        if categories is not None and p.category_id not in categories:
            return False
        if city_id is not None and not p.is_nationwide and city_id not in cities.get(p.company_id, ()):
            return False
        return True

    return [p for p in catalog.products if eligible(p)]


class ProductCatalogCache:
    """Один каталог на процесс. Фоновый цикл обновляет его по TTL; запрос
    ждёт базу только на пустом кэше (первые секунды после старта) или когда
    цикл явно не работает (_STALE_FACTOR)."""

    def __init__(self) -> None:
        self._catalog: ProductCatalog | None = None
        self._lock = asyncio.Lock()

    @property
    def current(self) -> ProductCatalog | None:
        return self._catalog

    def _too_stale(self, catalog: ProductCatalog) -> bool:
        return time.monotonic() - catalog.built_at > settings.FEED_PRODUCTS_CATALOG_TTL_SECONDS * _STALE_FACTOR

    async def get(self, repo) -> ProductCatalog:
        catalog = self._catalog
        if catalog is not None and not self._too_stale(catalog):
            return catalog
        async with self._lock:
            catalog = self._catalog
            if catalog is not None and not self._too_stale(catalog):
                return catalog
            if catalog is not None:
                logger.warning("Лента: каталог товаров не обновлялся %.0f с, пересобираем на запросе",
                               time.monotonic() - catalog.built_at)
            return await self._refresh_locked(repo)

    async def refresh(self, repo) -> ProductCatalog:
        async with self._lock:
            return await self._refresh_locked(repo)

    async def _refresh_locked(self, repo) -> ProductCatalog:
        rows = await repo.list_feed_catalog()
        city_rows = await repo.list_company_cities()
        # Сборка — синхронный CPU на десятки миллисекунд (балл и сортировка по
        # всему каталогу); в поток, чтобы цикл событий не стоял.
        catalog = await asyncio.to_thread(
            build_catalog,
            rows,
            city_rows,
            now=datetime.now(UTC),
            tau_days=float(settings.FEED_FRESHNESS_TAU_DAYS),
            ctr_smoothing=settings.ANALYTICS_CTR_MIN_IMPRESSIONS,
            cart_smoothing=settings.FEED_CART_MIN_VIEWS,
        )
        self._catalog = catalog
        return catalog


catalog_cache = ProductCatalogCache()
