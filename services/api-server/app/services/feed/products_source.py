"""FeedSource для товаров: режим → фильтр, каталог в памяти → кандидаты, строки БД → карточки.

С products_v3 порядок между компаниями решает не балл, а своя раскладка
(company_layout.layout_by_companies): компании с приоритетом, потом остальные по
близости к разделу, потом круги по всем. Поэтому источник отдаёт движку
собственный `arrange`, а балл (product_ranking) только упорядочивает товары
внутри компании.

Неизвестная категория или комната — пустая лента, а не ошибка: для клиента
«тут пока ничего нет» и «такого id нет» обрабатываются одинаково, а 404 на
ленте читается как поломка экрана. Испорченный режим — ValueError: он приезжает
из курсора, и движок переводит его в InvalidCursor, то есть в 400.
"""
from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import Mapping, Sequence
from datetime import datetime

from app.config import settings
from app.models.feed_products import ProductScope, ScopeKey
from app.repositories.feed_products import ProductFeedRepository
from app.services.feed.company_layout import layout_by_companies
from app.services.feed.product_catalog import CatalogProduct, ProductCatalogCache, catalog_cache, select_scope
from app.services.feed.product_ranking import ALGO, score_product_candidates
from app.services.products_card import build_product_card


class ProductsFeedSource:
    entity_type = "product"
    algo = ALGO

    def __init__(
        self,
        repo: ProductFeedRepository,
        catalog: ProductCatalogCache = catalog_cache,
    ):
        self._repo = repo
        self._catalog = catalog

    async def _relevance(self, key: ScopeKey) -> dict[int, tuple[int, int]] | None:
        """Категории раздела с близостью. None — фильтра нет («Рекомендуем»);
        пустой словарь — раздел ни на что не указывает."""
        if key.scope is ProductScope.RECOMMENDED:
            return None
        assert key.object_id is not None  # гарантировано ScopeKey
        if key.scope is ProductScope.CATEGORY:
            return await self._repo.category_relevance(key.object_id)
        return await self._repo.room_relevance(key.object_id)

    async def candidates(self, kind: str, *, feed_id: str) -> list[CatalogProduct]:
        key = ScopeKey.decode(kind)
        relevance = await self._relevance(key)
        if relevance is not None and not relevance:
            return []
        catalog = await self._catalog.get(self._repo)
        # Синхронный проход по всему каталогу — в поток.
        products = await asyncio.to_thread(
            select_scope,
            catalog,
            category_ids=None if relevance is None else relevance.keys(),
            city_id=key.city_id,
            discount_only=key.discount_only,
        )
        if relevance is None:
            return products
        return [dataclasses.replace(p, tier=relevance[p.category_id]) for p in products]

    def score(self, candidates: Sequence[CatalogProduct], *, now: datetime) -> dict[int, float]:
        return score_product_candidates(
            candidates,
            now=now,
            tau_days=settings.FEED_FRESHNESS_TAU_DAYS,
            ctr_smoothing=settings.ANALYTICS_CTR_MIN_IMPRESSIONS,
            cart_smoothing=settings.FEED_CART_MIN_VIEWS,
        )

    def random_order(self, kind: str) -> bool:
        return False

    def arrange(self, candidates: Sequence[CatalogProduct], scores: Mapping[int, float], seed: str) -> list[int]:
        ids = layout_by_companies(candidates, scores, seed, window=settings.FEED_SHUFFLE_WINDOW)
        limit = settings.FEED_PRODUCTS_MAX_ITEMS
        return ids[:limit] if limit > 0 else ids

    async def cards(self, ids: list[int], start_position: int, *, kind: str) -> list[dict]:
        # Каталог в памяти отстаёт на интервал обновления, снимок живёт часами:
        # скидку, снятую за это время, перепроверяет SQL страницы.
        rows = await self._repo.get_product_cards(ids, discount_only=ScopeKey.decode(kind).discount_only)
        # Позиция — место id в снимке, а не номер строки: карточки снятого с
        # публикации товара в rows нет, и enumerate сдвинул бы позиции всех
        # следующих. Позиция уезжает в аналитику, где из неё считают среднее
        # место в ленте.
        offsets = {product_id: index for index, product_id in enumerate(ids)}
        items: list[dict] = []
        for product in rows.products:
            product_id = int(product["id"])
            group_id = int(product["group_id"])
            variants = [
                v for v in rows.variants_by_group.get(group_id, []) if int(v["id"]) != product_id
            ]
            card = build_product_card(
                product,
                images=rows.images.get(product_id, []),
                attributes=rows.attributes.get(product_id, []),
                variants=variants,
                company_full=False,
            )
            card["position"] = start_position + offsets[product_id]
            items.append(card)
        return items
