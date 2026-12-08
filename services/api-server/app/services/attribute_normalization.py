"""Решения по значениям характеристик (NEC-591): одна логика для нейронки и экрана.

К сервису ведут две двери — `/internal` для скилла нейронки и `/api/admin` для
экрана словаря, — и отличаются они только тем, кто решил (`decided_by`).
Дизайн: docs/plans/2026-09-23-attribute-value-normalization-design.md.
"""

import asyncio
from collections import defaultdict

import asyncpg
from fastapi import HTTPException

from app.models.attribute_normalization import Decision, NameDecision
from app.repositories.attribute_mappings import AttributeMappingRepository
from app.repositories.attribute_name_mappings import AttributeNameMappingRepository
from app.repositories.attribute_value_undo import undo_value_mapping
from app.repositories.filter_layer_settings import layer_enabled
from app.services.common import invalidate_all_filter_cache
from app.services.filter_layer.recompute import schedule_products
from app.services.search import invalidate_attr_labels_cache
from app.typesense.sync import reindex_company_product_ids
from app.utils.logging import get_logger
from app.utils.units import split_unit, unit_factor

logger = get_logger("services.attribute_normalization")

# asyncio держит на задачи только слабые ссылки: без этого множества пересинк
# мог бы быть собран сборщиком мусора на полпути.
_background: set[asyncio.Task] = set()


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _background.add(task)
    task.add_done_callback(_background.discard)


async def drain_background() -> None:
    """Дождаться фоновых пересинков — для тестов."""
    while _background:
        await asyncio.gather(*list(_background), return_exceptions=True)


# Слой фильтров включён (NEC-634): решения, которые перевешивают товары,
# закрыты — карточка остаётся словами поставщика, а словарь пишется ручками
# /admin/filter-layer. Откаты прежних решений открыты: они возвращают карточки.
_LAYER_ON_DETAIL = (
    "Слой фильтров включён: решения больше не меняют товары. "
    "Соответствия записываются в словарь слоя (/admin/filter-layer)"
)


async def _refuse_when_layer_on(pool) -> None:
    if await layer_enabled(pool):
        raise HTTPException(status_code=409, detail=_LAYER_ON_DETAIL)


class AttributeNormalizationService:
    def __init__(self, pool: asyncpg.Pool, redis):
        self.pool = pool
        self.redis = redis

    async def decide(self, decision: Decision, decided_by: str) -> dict:
        if decision.action != "canonize":  # канон товаров не трогает и нужен словарю слоя
            await _refuse_when_layer_on(self.pool)
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                if decision.action == "canonize":
                    found = await conn.fetchval(
                        "UPDATE mydb.attribute_values SET is_canonical = true WHERE id = $1 RETURNING id",
                        decision.value_id,
                    )
                    if found is None:
                        raise HTTPException(status_code=404, detail="Значение не найдено")
                    touched: list[tuple[int, int]] = []
                else:
                    try:
                        touched = await AttributeMappingRepository.decide(
                            conn, decision.value_id, decision.action,
                            decision.canonical_value_ids, decided_by,
                        )
                    except ValueError as e:
                        raise HTTPException(status_code=400, detail=str(e)) from e
                    except LookupError as e:
                        raise HTTPException(status_code=404, detail="Значение не найдено") from e

        # Канон и значения — то, из чего строится фильтр категории.
        await invalidate_all_filter_cache(self.redis)
        self._reindex(touched)

        logger.info(
            "Решение по значению %s: %s (%s), товаров %d",
            decision.value_id, decision.action, decided_by, len(touched),
        )
        return {"products": len(touched)}

    async def queue(
        self, *, include_skipped: bool, attribute_id: int | None, limit: int, offset: int
    ) -> list[dict]:
        async with self.pool.acquire() as conn:
            return await AttributeMappingRepository.queue(
                conn, include_skipped=include_skipped, attribute_id=attribute_id,
                limit=limit, offset=offset,
            )

    async def mappings(self, attribute_id: int) -> list[dict]:
        async with self.pool.acquire() as conn:
            return await AttributeMappingRepository.mappings_for(conn, attribute_id)

    def _reindex(self, touched: list[tuple[int, int]]) -> None:
        by_company: dict[int, list[int]] = defaultdict(list)
        for company_id, product_id in touched:
            by_company[company_id].append(product_id)
        for company_id, product_ids in by_company.items():
            _spawn(reindex_company_product_ids(self.pool, company_id, product_ids))

    # ── имена характеристик (NEC-590) ───────────────────────────────────────

    async def _names_changed(self, touched: list[tuple[int, int]]) -> None:
        # Характеристика поставщика исчезла или вернулась: это и набор фильтров,
        # и подписи полей attr_* в поиске.
        await invalidate_all_filter_cache(self.redis)
        await invalidate_attr_labels_cache(self.redis)
        self._reindex(touched)

    async def decide_name(self, decision: NameDecision, decided_by: str) -> dict:
        await _refuse_when_layer_on(self.pool)
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                try:
                    touched = await AttributeNameMappingRepository.decide(
                        conn, decision.attribute_id, decision.action,
                        decision.target_attribute_id, decision.factor,
                        decision.source_unit, decided_by,
                    )
                except ValueError as e:
                    raise HTTPException(status_code=400, detail=str(e)) from e
                except LookupError as e:
                    raise HTTPException(status_code=404, detail="Характеристика не найдена") from e
        await self._names_changed(touched)
        logger.info(
            "Решение по имени характеристики %s: %s (%s), товаров %d",
            decision.attribute_id, decision.action, decided_by, len(touched),
        )
        return {"products": len(touched)}

    async def undo_name(self, mapping_id: int) -> dict:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                try:
                    touched = await AttributeNameMappingRepository.undo(conn, mapping_id)
                except LookupError as e:
                    raise HTTPException(status_code=404, detail="Решение не найдено") from e
        await self._names_changed(touched)
        schedule_products(self.pool, [p for _, p in touched])
        logger.info("Отменено решение по имени характеристики %s, товаров %d", mapping_id, len(touched))
        return {"products": len(touched)}

    async def undo_value(self, mapping_id: int) -> dict:
        """Откатить решение по значению: товары получают сырое значение обратно (NEC-634)."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                try:
                    touched = await undo_value_mapping(conn, mapping_id)
                except LookupError as e:
                    raise HTTPException(status_code=404, detail="Решение не найдено") from e
        await invalidate_all_filter_cache(self.redis)
        self._reindex(touched)
        schedule_products(self.pool, [p for _, p in touched])
        logger.info("Отменено решение по значению %s, товаров %d", mapping_id, len(touched))
        return {"products": len(touched)}

    async def name_queue(
        self, *, include_skipped: bool, search: str | None, limit: int, offset: int
    ) -> dict:
        async with self.pool.acquire() as conn:
            canon = await AttributeNameMappingRepository.canon(conn)
            items = await AttributeNameMappingRepository.queue(
                conn, include_skipped=include_skipped, search=search, limit=limit, offset=offset,
            )
        by_key = {c["key"]: c for c in canon}
        for item in items:
            item["suggestion"] = _suggest(item["name"], by_key)
        return {"canon": canon, "items": items}

    async def name_mappings(self, attribute_id: int | None) -> list[dict]:
        async with self.pool.acquire() as conn:
            return await AttributeNameMappingRepository.mappings(conn, attribute_id)


def _name_key(name: str) -> str:
    """Приближение `mydb.attr_value_key` — только для подсказки в очереди."""
    return " ".join(name.split()).lower().replace("ё", "е")


def _suggest(name: str, canon_by_key: dict[str, dict]) -> dict | None:
    """«Ширина (см)» → наша «Ширина» с единицей источника «см» и множителем 10."""
    parts = split_unit(name)
    if parts is None:
        return None
    base, unit = parts
    target = canon_by_key.get(_name_key(base))
    if target is None:
        return None
    return {
        "target_attribute_id": target["id"],
        "source_unit": unit,
        "factor": unit_factor(unit, target["unit"]),
    }
