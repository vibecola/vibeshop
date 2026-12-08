"""Решения по значениям характеристик (NEC-591): две двери к одному сервису.

- `/internal/attribute-normalization/*` — для скилла нейронки, по `X-Admin-Token`,
  как остальные межсервисные ручки. Решения записываются как `ai`; очередь
  без `skip` — то, в чём нейронка уже не уверена, ей повторно не показывается.
- `/admin/attribute-normalization/*` — для экрана словаря в админке, по
  админской сессии (или `X-Service-Token`). Решения — `human`; в очереди
  есть и `skip`: их и решает человек.

Дизайн: docs/plans/2026-09-23-attribute-value-normalization-design.md.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.database import get_db_pool
from app.models.attribute_normalization import (
    Decision,
    DecisionResult,
    MappingOut,
    NameDecision,
    NameMappingOut,
    NameQueue,
    QueueItem,
)
from app.redis import get_redis
from app.routers.internal import _require_admin_token
from app.services.attribute_normalization import AttributeNormalizationService
from app.utils.admin_auth import AdminUserDep


async def _service(pool=Depends(get_db_pool), redis=Depends(get_redis)) -> AttributeNormalizationService:
    return AttributeNormalizationService(pool, redis)


ServiceDep = Annotated[AttributeNormalizationService, Depends(_service)]

internal_router = APIRouter(
    prefix="/internal/attribute-normalization",
    tags=["Internal"],
    dependencies=[Depends(_require_admin_token)],
)
admin_router = APIRouter(prefix="/admin/attribute-normalization", tags=["Admin Attribute Normalization"])


@internal_router.get("/queue", response_model=list[QueueItem])
async def internal_queue(
    service: ServiceDep,
    attribute_id: int | None = Query(None, gt=0),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """Неразобранные значения важных характеристик — работа для нейронки."""
    return await service.queue(include_skipped=False, attribute_id=attribute_id, limit=limit, offset=offset)


@internal_router.post("/decide", response_model=DecisionResult)
async def internal_decide(decision: Decision, service: ServiceDep):
    """Решение нейронки по одному значению; применяется к товарам сразу."""
    return await service.decide(decision, "ai")


@admin_router.get("/queue", response_model=list[QueueItem])
async def admin_queue(
    service: ServiceDep,
    _: AdminUserDep,
    attribute_id: int | None = Query(None, gt=0),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return await service.queue(include_skipped=True, attribute_id=attribute_id, limit=limit, offset=offset)


@admin_router.get("/mappings", response_model=list[MappingOut])
async def admin_mappings(service: ServiceDep, _: AdminUserDep, attribute_id: int = Query(..., gt=0)):
    """Какие написания сведены в канон этой характеристики и кто решил."""
    return await service.mappings(attribute_id)


@admin_router.post("/decide", response_model=DecisionResult)
async def admin_decide(decision: Decision, service: ServiceDep, _: AdminUserDep):
    return await service.decide(decision, "human")


@admin_router.delete("/mappings/{mapping_id}", response_model=DecisionResult)
async def admin_value_undo(mapping_id: int, service: ServiceDep, _: AdminUserDep):
    """Отменить решение по значению: сырое значение возвращается товарам решения (NEC-634)."""
    return await service.undo_value(mapping_id)


# ── имена характеристик (NEC-590) ───────────────────────────────────────────
# Те же две двери: нейронка сводит имена поставщиков к нашим характеристикам
# («Ширина (см)» → «Ширина» с пересчётом в миллиметры), человек разбирает то,
# в чём она не уверена, и может отменить решение.


@internal_router.get("/name-queue", response_model=NameQueue)
async def internal_name_queue(
    service: ServiceDep,
    search: str | None = Query(None, max_length=100),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """Имена поставщиков без решения и наши характеристики, к которым сводят."""
    return await service.name_queue(include_skipped=False, search=search, limit=limit, offset=offset)


@internal_router.post("/name-decide", response_model=DecisionResult)
async def internal_name_decide(decision: NameDecision, service: ServiceDep):
    """Решение нейронки по одному имени; применяется к товарам сразу."""
    return await service.decide_name(decision, "ai")


@admin_router.get("/name-queue", response_model=NameQueue)
async def admin_name_queue(
    service: ServiceDep,
    _: AdminUserDep,
    search: str | None = Query(None, max_length=100),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return await service.name_queue(include_skipped=True, search=search, limit=limit, offset=offset)


@admin_router.post("/name-decide", response_model=DecisionResult)
async def admin_name_decide(decision: NameDecision, service: ServiceDep, _: AdminUserDep):
    return await service.decide_name(decision, "human")


@admin_router.get("/name-mappings", response_model=list[NameMappingOut])
async def admin_name_mappings(
    service: ServiceDep, _: AdminUserDep, attribute_id: int | None = Query(None, gt=0)
):
    """Принятые решения по именам; с `attribute_id` — сведённые к этой характеристике."""
    return await service.name_mappings(attribute_id)


@admin_router.delete("/name-mappings/{mapping_id}", response_model=DecisionResult)
async def admin_name_undo(mapping_id: int, service: ServiceDep, _: AdminUserDep):
    """Отменить решение: характеристика поставщика и связи товаров возвращаются."""
    return await service.undo_name(mapping_id)
