from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Query, status

from app.database import get_db_pool
from app.models import (
    AttributeCreate,
    AttributeResponse,
    AttributeUpdate,
    AttributeValueCreate,
    AttributeValueResponse,
    AttributeValueUpdate,
    AttributeValueUsage,
)
from app.models.attributes import ColorPaletteCreate, ColorPaletteResponse, ColorPaletteUpdate
from app.redis import SafeRedis, get_redis
from app.repositories.attributes import AttributeRepository
from app.services.attributes import AttributeService
from app.utils.admin_auth import require_admin

router = APIRouter(prefix="/attributes", tags=["Attributes"])


# --- Dependencies ---

def get_attribute_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> AttributeRepository:
    return AttributeRepository(pool)

def get_attribute_service(
    repo: AttributeRepository = Depends(get_attribute_repository),
    redis: SafeRedis = Depends(get_redis),
) -> AttributeService:
    return AttributeService(repo, redis)

AttributeServiceDep = Annotated[AttributeService, Depends(get_attribute_service)]

# Запись — общая `require_admin` из admin_auth: админская сессия или
# X-Service-Token. Словарь характеристик по всему каталогу приводят скриптом,
# а с одной лишь кукой (вход через капчу) скрипт получал бы 401.


# --- Attributes ---

# --- Create ---
@router.post("/", response_model=AttributeResponse, status_code=status.HTTP_201_CREATED)
async def create_attribute(
    attribute: AttributeCreate,
    service: AttributeServiceDep,
    _: dict = Depends(require_admin)
):
    return await service.create_attribute(attribute)


# --- Color Palette ---

@router.get("/color-palette", response_model=list[ColorPaletteResponse])
async def get_color_palette(service: AttributeServiceDep):
    """Публичный справочник базовых цветов."""
    return await service.get_color_palette()


@router.post("/color-palette", response_model=ColorPaletteResponse, status_code=status.HTTP_201_CREATED)
async def create_color_palette(
    data: ColorPaletteCreate,
    service: AttributeServiceDep,
    _: dict = Depends(require_admin),
):
    return await service.create_color_palette(data)


@router.patch("/color-palette/{color_id}", response_model=ColorPaletteResponse)
async def update_color_palette(
    color_id: int,
    data: ColorPaletteUpdate,
    service: AttributeServiceDep,
    _: dict = Depends(require_admin),
):
    return await service.update_color_palette(color_id, data)


@router.delete("/color-palette/{color_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_color_palette(
    color_id: int,
    service: AttributeServiceDep,
    _: dict = Depends(require_admin),
):
    await service.delete_color_palette(color_id)


# --- Read ---
@router.get("/", response_model=list[AttributeResponse])
async def get_attributes(
    service: AttributeServiceDep,
    limit: int = Query(50, ge=0),
    offset: int = Query(0, ge=0),
    search: str | None = Query(None, description="Поиск по названию"),
    is_filterable: bool | None = Query(None, description="Фильтр по признаку фильтруемости"),
):
    return await service.get_attributes(limit, offset, search=search, is_filterable=is_filterable)

@router.get("/{attribute_id}", response_model=AttributeResponse)
async def get_attribute(attribute_id: int, service: AttributeServiceDep):
    return await service.get_attribute_by_id(attribute_id)


# --- Update ---
@router.patch("/{attribute_id}", response_model=AttributeResponse)
async def update_attribute(
    attribute_id: int,
    attribute: AttributeUpdate,
    service: AttributeServiceDep,
    _: dict = Depends(require_admin)
):
    return await service.update_attribute(attribute_id, attribute)


# --- Delete ---
@router.delete("/{attribute_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_attribute(
    attribute_id: int,
    service: AttributeServiceDep,
    _: dict = Depends(require_admin)
):
    await service.delete_attribute(attribute_id)

# --- Values ---

# --- Create ---
@router.post("/values", response_model=AttributeValueResponse, status_code=status.HTTP_201_CREATED)
async def create_value(
    value: AttributeValueCreate,
    service: AttributeServiceDep,
    _: dict = Depends(require_admin)
):
    return await service.create_value(value)


# --- Read ---
@router.get("/{attribute_id}/values", response_model=list[AttributeValueResponse])
async def get_attribute_values(attribute_id: int, service: AttributeServiceDep):
    return await service.get_attribute_values(attribute_id)


@router.get("/{attribute_id}/values/usage", response_model=list[AttributeValueUsage])
async def get_attribute_values_usage(
    attribute_id: int,
    service: AttributeServiceDep,
    _: dict = Depends(require_admin),
    category_id: int | None = Query(None, description="Считать товары только этой ветки"),
):
    """Значения характеристики по убыванию числа товаров.

    На этом списке отбирают словарь: у «Стиля» 578 значений, но верхние 20
    покрывают 80% товаров, а 139 стоят у одного товара каждое. Человек читает
    верхушку, а не пятьсот строк.
    """
    return await service.get_attribute_values_with_usage(attribute_id, category_id)


# --- Update ---
@router.patch("/values/{value_id}", response_model=AttributeValueResponse)
async def update_value(
    value_id: int,
    data: AttributeValueUpdate,
    service: AttributeServiceDep,
    _: dict = Depends(require_admin),
):
    """Правка значения: имя, цвет и признак «входит в словарь»."""
    return await service.update_value(value_id, data)


# --- Delete ---
@router.delete("/values/{value_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_value(
    value_id: int,
    service: AttributeServiceDep,
    _: dict = Depends(require_admin)
):
    await service.delete_value(value_id)
