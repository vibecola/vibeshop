"""Админ-ручки слоя фильтров по характеристикам (NEC-634).

Переключатель, пересчёт, словари (имена, значения, единицы компаний, составные
строки), очередь неразобранного и покрытие разделов. Запись словаря товаров не
трогает — слой пересчитывается фоном. Дизайн:
docs/superpowers/specs/2026-11-12-attribute-filter-layer-design.md.
"""
from __future__ import annotations

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Path, Query, status

from app.database import get_db_pool
from app.models.filter_layer import (
    CompanyUnitIn,
    CompoundRuleIn,
    CoverageSection,
    LayerSettings,
    NameRuleIn,
    QueueRow,
    Reason,
    RecomputeIn,
    ValueRuleIn,
)
from app.models.procurement import MAX_DB_ID
from app.redis import get_redis
from app.services.filter_layer.admin import FilterLayerAdminService
from app.utils.admin_auth import AdminUserDep

router = APIRouter(prefix="/admin/filter-layer", tags=["Admin Filter Layer"])


async def _service(pool: asyncpg.Pool = Depends(get_db_pool), redis=Depends(get_redis)) -> FilterLayerAdminService:
    return FilterLayerAdminService(pool, redis)


ServiceDep = Annotated[FilterLayerAdminService, Depends(_service)]


@router.get("/settings", response_model=LayerSettings)
async def get_settings(service: ServiceDep, _: AdminUserDep):
    return await service.get_settings()


@router.put("/settings", response_model=LayerSettings)
async def put_settings(body: LayerSettings, service: ServiceDep, admin: AdminUserDep):
    return await service.set_enabled(body.enabled, admin["id"])


@router.post("/recompute", status_code=status.HTTP_202_ACCEPTED)
async def recompute(body: RecomputeIn, service: ServiceDep, _: AdminUserDep):
    service.recompute(body.company_id)
    return {"queued": True}


@router.put("/name-rules")
async def put_name_rule(body: NameRuleIn, service: ServiceDep, _: AdminUserDep):
    return await service.put_name_rule(body, "human")


@router.put("/value-rules")
async def put_value_rule(body: ValueRuleIn, service: ServiceDep, _: AdminUserDep):
    return await service.put_value_rule(body, "human")


@router.delete("/name-rules/{rule_id}")
async def delete_name_rule(service: ServiceDep, _: AdminUserDep, rule_id: int = Path(..., gt=0, le=MAX_DB_ID)):
    return await service.delete_rule("name", rule_id)


@router.delete("/value-rules/{rule_id}")
async def delete_value_rule(service: ServiceDep, _: AdminUserDep, rule_id: int = Path(..., gt=0, le=MAX_DB_ID)):
    return await service.delete_rule("value", rule_id)


@router.put("/company-units")
async def put_company_unit(body: CompanyUnitIn, service: ServiceDep, _: AdminUserDep):
    return await service.put_company_unit(body, "human")


@router.put("/compound-rules")
async def put_compound_rule(body: CompoundRuleIn, service: ServiceDep, _: AdminUserDep):
    return await service.put_compound_rule(body)


@router.get("/queue", response_model=list[QueueRow])
async def get_queue(
    service: ServiceDep,
    _: AdminUserDep,
    company_id: int | None = Query(None, gt=0, le=MAX_DB_ID),
    reason: Reason | None = None,
    target_attribute_id: int | None = Query(None, gt=0, le=MAX_DB_ID),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0, le=1_000_000),
):
    return await service.queue(company_id, reason, target_attribute_id, limit, offset)


@router.get("/coverage", response_model=list[CoverageSection])
async def get_coverage(
    service: ServiceDep,
    _: AdminUserDep,
    category_id: int | None = Query(None, gt=0, le=MAX_DB_ID),
):
    return await service.coverage(category_id)
