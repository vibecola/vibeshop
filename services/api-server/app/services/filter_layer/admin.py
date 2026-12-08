"""Админка слоя фильтров (NEC-634): переключатель, пересчёт, словари, очередь, покрытие."""
from __future__ import annotations

import asyncpg
from fastapi import HTTPException

from app.models.activity import ActivityAction, ActivityEntity
from app.models.filter_layer import CompanyUnitIn, CompoundRuleIn, NameRuleIn, ValueRuleIn
from app.repositories.filter_layer_admin import FilterLayerAdminRepository
from app.repositories.filter_layer_settings import layer_enabled, set_layer_enabled
from app.services.activity import record_user_activity
from app.services.common import invalidate_all_filter_cache
from app.services.filter_layer.recompute import FilterLayerService, _safe, schedule_company
from app.typesense import sync as ts_sync

_HAS_UNDO = "У этого написания решение, которое меняло товары: сначала отмените его, затем запишите в словарь"


def schedule_all(pool: asyncpg.Pool) -> None:
    ts_sync.schedule(_safe(FilterLayerService(pool).recompute_all(apply=True), "весь каталог"))


class FilterLayerAdminService:
    def __init__(self, pool: asyncpg.Pool, redis):
        self.pool = pool
        self.redis = redis
        self.repo = FilterLayerAdminRepository()

    async def get_settings(self) -> dict:
        return {"enabled": await layer_enabled(self.pool)}

    async def set_enabled(self, enabled: bool, admin_id: int) -> dict:
        async with self.pool.acquire() as conn:
            previous = await set_layer_enabled(conn, enabled)
        # Рубильник, после которого запись перестаёт сводить и индекс берёт
        # фильтры из слоя: «кто и когда» спросят обязательно.
        await record_user_activity(
            self.pool,
            actor_user_id=admin_id,
            action=ActivityAction.SETTINGS_CHANGED,
            entity_type=ActivityEntity.SETTINGS,
            metadata={"scope": "filter_layer", "changes": {"enabled": {"before": previous, "after": enabled}}},
        )
        await invalidate_all_filter_cache(self.redis)
        return {"enabled": enabled}

    def recompute(self, company_id: int | None) -> None:
        if company_id is None:
            schedule_all(self.pool)
        else:
            schedule_company(self.pool, company_id)

    def _recompute(self, companies: list[int]) -> None:
        for company_id in sorted(set(companies)):
            schedule_company(self.pool, company_id)

    async def put_name_rule(self, body: NameRuleIn, decided_by: str) -> dict:
        async with self.pool.acquire() as conn:
            if body.attribute_id is not None and not await self.repo.attribute_exists(conn, body.attribute_id):
                raise HTTPException(status_code=422, detail="Нет такой характеристики")
            rule_id = await self.repo.upsert_name_rule(conn, body.raw_name, body.action, body.attribute_id,
                                                       body.factor, body.source_unit, decided_by)
            if rule_id is None:
                raise HTTPException(status_code=409, detail=_HAS_UNDO)
            companies = await self.repo.companies_by_name(conn, body.raw_name)
        self._recompute(companies)
        return {"id": rule_id, "companies": len(set(companies))}

    async def put_value_rule(self, body: ValueRuleIn, decided_by: str) -> dict:
        async with self.pool.acquire() as conn:
            canon = set(body.canonical_value_ids)
            if canon and await self.repo.canonical_count(conn, list(canon)) != len(canon):
                raise HTTPException(status_code=422, detail="Значение не из канона")
            rule_id = await self.repo.upsert_value_rule(conn, body.attribute_id, body.raw_value, body.action,
                                                        body.canonical_value_ids, decided_by)
            if rule_id is None:
                raise HTTPException(status_code=409, detail=_HAS_UNDO)
            companies = await self.repo.companies_by_target(conn, body.attribute_id)
        self._recompute(companies)
        return {"id": rule_id, "companies": len(set(companies))}

    async def delete_rule(self, kind: str, rule_id: int) -> dict:
        """Убрать правило словаря слоя (name | value); прежние решения — только откатом."""
        async with self.pool.acquire() as conn:
            if kind == "name":
                raw_name = await self.repo.delete_name_rule(conn, rule_id)
                companies = await self.repo.companies_by_name(conn, raw_name) if raw_name else None
            else:
                attribute_id = await self.repo.delete_value_rule(conn, rule_id)
                companies = await self.repo.companies_by_target(conn, attribute_id) if attribute_id else None
        if companies is None:
            raise HTTPException(status_code=404, detail="Правила словаря слоя с таким id нет")
        self._recompute(companies)
        return {"companies": len(set(companies))}

    async def put_company_unit(self, body: CompanyUnitIn, decided_by: str) -> dict:
        async with self.pool.acquire() as conn:
            await self.repo.upsert_company_unit(conn, body.company_id, body.attribute_id, body.unit, decided_by)
        schedule_company(self.pool, body.company_id)
        return {"companies": 1}

    async def put_compound_rule(self, body: CompoundRuleIn) -> dict:
        async with self.pool.acquire() as conn:
            for aid in [body.source_attribute_id, *body.axes]:
                if not await self.repo.attribute_exists(conn, aid):
                    raise HTTPException(status_code=422, detail=f"Нет характеристики {aid}")
            await self.repo.upsert_compound_rule(conn, body.source_attribute_id, body.company_id, body.axes,
                                                 body.unit, body.largest_first)
            companies = ([body.company_id] if body.company_id is not None
                         else await self.repo.companies_by_source(conn, body.source_attribute_id))
        self._recompute(companies)
        return {"companies": len(set(companies))}

    async def queue(self, company_id: int | None, reason: str | None, target_attribute_id: int | None,
                    limit: int, offset: int) -> list[dict]:
        async with self.pool.acquire() as conn:
            return await self.repo.queue(conn, company_id, reason, target_attribute_id, limit, offset)

    async def coverage(self, category_id: int | None) -> list[dict]:
        async with self.pool.acquire() as conn:
            return await self.repo.coverage(conn, category_id)
