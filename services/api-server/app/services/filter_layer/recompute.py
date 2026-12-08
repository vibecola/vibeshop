"""Пересчёт слоя фильтров компании: разбор → разница → запись → переиндексация.

Пишутся только товары, у которых набор строк слоя изменился, и только они идут
в Typesense — повтор по неизменившемуся каталогу ничего не трогает. Очередь
неразобранного компании перезаполняется целиком (при пересчёте всей компании).
Пока переключатель слоя выключен, индекс слой не читает — переиндексации нет.
"""
from __future__ import annotations

import asyncio
import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

import asyncpg

from app.repositories.filter_layer import (
    SON_AND_SOVA_COMPANY_ID,
    FilterLayerRepository,
    ProductInput,
    QueueItem,
    RowKey,
)
from app.repositories.filter_layer_settings import layer_enabled, overridden_product_ids
from app.typesense import sync as ts_sync
from app.typesense.sync import reindex_company_product_ids
from app.utils.filter_parse import Dictionaries, Row, Unparsed, key, parse_product
from app.utils.filter_title_rules import BEDS, SOFAS, WIDTH, TitleInput, sofa_type_rows, title_rows

logger = logging.getLogger(__name__)

__all__ = ["FilterLayerService", "ProductInput", "RecomputeResult", "diff_products", "row_key",
           "rows_for_product", "schedule_company", "schedule_products"]

_EXAMPLES = 3
# Пространство ключей pg_advisory_xact_lock для пересчёта слоя (номер задачи).
_LOCK_NAMESPACE = 634


@dataclass
class RecomputeResult:
    company_id: int
    products: int = 0
    changed: int = 0
    rows: int = 0
    queue: dict[str, int] = field(default_factory=dict)


def row_key(r: Row) -> RowKey:
    return (r.attribute_id, r.value_text, r.value_num, r.source_attribute_id, r.rule)


def diff_products(current: dict[int, set[RowKey]], new: dict[int, set[RowKey]]) -> set[int]:
    """Товары, у которых набор строк слоя не совпадает (новые, изменённые, опустевшие)."""
    return {pid for pid in current.keys() | new.keys() if current.get(pid, set()) != new.get(pid, set())}


def _name_share(products: list[ProductInput]) -> dict[int, dict[str, float]]:
    """Раздел → доля его товаров (в этой компании) с каждым именем поставщика."""
    total: Counter[int] = Counter(p.category_id for p in products)
    seen: dict[int, Counter[str]] = defaultdict(Counter)
    for p in products:
        seen[p.category_id].update({key(x.name) for x in p.pairs})
    return {cat: {k: n / total[cat] for k, n in names.items()} for cat, names in seen.items()}


def rows_for_product(
    p: ProductInput,
    company_id: int,
    sections: dict[int, set[int]],
    share: dict[int, dict[str, float]],
    d: Dictionaries,
) -> tuple[list[Row], list[Unparsed]]:
    targets = sections.get(p.category_id, set())
    rows, bad = parse_product(p.pairs, targets, company_id,
                              share.get(p.category_id, {}), d)
    # Значение поставщика главнее правила по названию, даже неразобранное
    # («Черный матовый» вне канона): иначе фильтр покажет то, чего поставщик
    # в этом поле не писал.
    have = {r.attribute_id for r in rows} | {u.target_attribute_id for u in bad if u.target_attribute_id}
    title_input = TitleInput(p.name, p.description, company_id, p.category_id, p.pairs)
    rows += title_rows(title_input, have)
    sofa_type_id = d.target_by_key.get("тип дивана")
    if (
        p.category_id == SOFAS and sofa_type_id is not None
        and sofa_type_id in targets and sofa_type_id not in have
    ):
        rows += sofa_type_rows(title_input, sofa_type_id)
    if company_id == SON_AND_SOVA_COMPANY_ID and p.category_id == SOFAS:
        # Поле этого фида содержит упаковочные размеры. Берём его только там,
        # где каталог производителя подтверждает ширину конкретной модели.
        rows = [r for r in rows if r.attribute_id != WIDTH]
        width = p.verified_sofa_width_mm
        raw_widths = {pair.value for pair in p.pairs if pair.source_attribute_id == WIDTH}
        if width is not None and WIDTH in targets and raw_widths == {str(width)}:
            rows.append(Row(WIDTH, str(width), Decimal(width), WIDTH, "catalog:son-and-sova"))
            bad = [u for u in bad if not (
                u.source_attribute_id == WIDTH and u.target_attribute_id == WIDTH
                and u.reason == "unit_unknown"
            )]
    return rows, bad


def _parse_all(
    products: list[ProductInput], company_id: int, sections: dict[int, set[int]], d: Dictionaries
) -> tuple[dict[int, set[RowKey]], dict[int, list[Row]], dict[tuple[int, str, str], tuple[Unparsed, list[int]]]]:
    share = _name_share(products)
    new: dict[int, set[RowKey]] = {}
    new_rows: dict[int, list[Row]] = {}
    bad: dict[tuple[int, str, str], tuple[Unparsed, list[int]]] = {}
    for p in products:
        rows, unparsed = rows_for_product(p, company_id, sections, share, d)
        if rows:
            new[p.id] = {row_key(r) for r in rows}
            new_rows[p.id] = rows
        for u in unparsed:
            bad.setdefault((u.source_attribute_id, u.raw_value, u.reason), (u, []))[1].append(p.id)
    return new, new_rows, bad


def _queue(company_bad: dict[tuple[int, str, str], tuple[Unparsed, list[int]]]) -> list[QueueItem]:
    return [
        QueueItem(u.source_attribute_id, u.target_attribute_id, u.raw_value, u.reason, u.deferred,
                  len(pids), pids[:_EXAMPLES])
        for u, pids in company_bad.values()
    ]


class FilterLayerService:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
        self.repo = FilterLayerRepository()

    async def recompute_company(
        self, company_id: int, *, apply: bool, product_ids: list[int] | None = None
    ) -> RecomputeResult:
        result = RecomputeResult(company_id)
        changed: list[int] = []
        async with self.pool.acquire() as conn:
            d = await self.repo.load_dictionaries(conn)
            sections = await self.repo.section_targets(conn)
            async with conn.transaction():
                # Один пересчёт компании за раз: импорт, сохранения, решение в
                # словаре и ночной проход сходятся на одной компании, а разница
                # считается от прочитанного — без замка второй проход не увидел
                # бы строк первого и оставил бы у товара оба набора.
                await conn.execute("SELECT pg_advisory_xact_lock($1, $2)", _LOCK_NAMESPACE, company_id)
                products = await self.repo.company_products(conn, company_id, product_ids, (BEDS, SOFAS))
                # Разбор — чистый Python на десятки тысяч пар: вне цикла событий,
                # иначе API стоит секунды (15 тыс. товаров ≈ 6 с).
                new, new_rows, bad = await asyncio.to_thread(_parse_all, products, company_id, sections, d)

                scope = product_ids if product_ids is not None else [p.id for p in products]
                current = await self.repo.current_rows(conn, scope)
                changed = sorted(diff_products(current, new))
                result.products = len(products)
                result.changed = len(changed)
                result.rows = sum(len(v) for v in new.values())
                result.queue = dict(Counter(u.reason for u, _ in bad.values()))
                if not apply:
                    return result
                if changed:
                    await self.repo.replace_rows(
                        conn, changed, [(pid, r) for pid in changed for r in new_rows.get(pid, [])]
                    )
                if product_ids is None:
                    await self.repo.replace_queue(conn, company_id, _queue(bad))

        if changed and not await layer_enabled(self.pool):
            changed = await overridden_product_ids(self.pool, changed)
        if changed:
            await reindex_company_product_ids(self.pool, company_id, changed)
        return result

    async def recompute_products(self, product_ids: list[int]) -> None:
        async with self.pool.acquire() as conn:
            by_company = await self.repo.companies_of_products(conn, product_ids)
        for company_id, ids in by_company.items():
            await self.recompute_company(company_id, apply=True, product_ids=ids)

    async def recompute_all(self, *, apply: bool) -> list[RecomputeResult]:
        async with self.pool.acquire() as conn:
            companies = await self.repo.companies_with_products(conn)
        return [await self.recompute_company(c, apply=apply) for c in companies]


async def _safe(coro, what: str) -> None:
    try:
        await coro
    except Exception:
        logger.exception("Пересчёт слоя фильтров не прошёл: %s", what)


def schedule_company(pool: asyncpg.Pool, company_id: int) -> None:
    ts_sync.schedule(_safe(FilterLayerService(pool).recompute_company(company_id, apply=True),
                           f"компания {company_id}"))


def schedule_products(pool: asyncpg.Pool, product_ids: list[int]) -> None:
    if product_ids:
        ts_sync.schedule(_safe(FilterLayerService(pool).recompute_products(product_ids),
                               f"товары {product_ids[:5]}"))
