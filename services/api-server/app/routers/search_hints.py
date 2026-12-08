"""`/internal/search-hints` — значения только для поиска (NEC-627).

Для скриптов разбора и нейронки, по `X-Admin-Token`. Не под `/api` и не в
мобильной спецификации. Значения уходят только в фильтры поиска, в
характеристики товара — никогда (см. services/search_hints.py).
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path

from app.database import get_db_pool
from app.models.search_hints import Origin, SearchHintsOrigin, SearchHintsReplace, SearchHintsResult
from app.routers.internal import _require_admin_token
from app.services.search_hints import SearchHintsService


async def _service(pool=Depends(get_db_pool)) -> SearchHintsService:
    return SearchHintsService(pool)


ServiceDep = Annotated[SearchHintsService, Depends(_service)]

router = APIRouter(
    prefix="/internal/search-hints",
    tags=["Internal"],
    dependencies=[Depends(_require_admin_token)],
)


@router.put("", response_model=SearchHintsResult)
async def replace_hints(body: SearchHintsReplace, service: ServiceDep):
    """Заменить значения прохода `origin` у товаров из `items` и `product_ids`.

    Повтор того же запроса ничего не меняет. Затронутые товары переиндексируются
    в фоне.
    """
    return await service.replace(body)


@router.delete("/{origin}", response_model=SearchHintsResult)
async def delete_origin(service: ServiceDep, origin: Annotated[Origin, Path()]):
    """Снять проход целиком: товары вернутся в поиск такими, какими их дал производитель."""
    return await service.delete_origin(origin)


@router.get("", response_model=list[SearchHintsOrigin])
async def list_origins(service: ServiceDep):
    """Какие проходы записаны: сколько значений и товаров, когда в последний раз."""
    return await service.origins()
