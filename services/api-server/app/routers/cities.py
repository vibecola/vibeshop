from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.clients.dadata import CitySuggestion, suggest_cities
from app.database import get_db_pool
from app.exceptions import CityExists, CityNotFound
from app.models import CitiesListResponse, CityCreate, CityResponse
from app.redis import SafeRedis, get_redis
from app.repositories.cities import CityRepository
from app.services.cities import CityService
from app.utils import security
from app.utils.hmac_auth import verify_hmac_signature
from app.utils.rate_limit import RATE_LIMIT_DEFAULT, limiter

router = APIRouter(prefix="/cities", tags=["Cities"])

# --- Dependencies ---

def get_city_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> CityRepository:
    return CityRepository(pool)

def get_city_service(
    repo: CityRepository = Depends(get_city_repository),
    redis: SafeRedis = Depends(get_redis),
) -> CityService:
    return CityService(repo, redis)

CityServiceDep = Annotated[CityService, Depends(get_city_service)]

# --- Routes ---

class CitySuggestRequest(BaseModel):
    q: str = Field(..., min_length=2, max_length=100, description="Строка для автодополнения города")
    count: int = Field(10, ge=1, le=20, description="Количество подсказок")


@router.post("/suggest", response_model=list[CitySuggestion])
@limiter.limit(RATE_LIMIT_DEFAULT)
async def suggest_city(
    request: Request,
    body: CitySuggestRequest,
    current_user: dict = Depends(security.get_current_user),
):
    """Автодополнение города через DaData — регион/координаты/fias подставляются автоматически (Только админ)."""
    security.check_admin(current_user, "искать города")
    return await suggest_cities(body.q, body.count)


@router.post("/", response_model=CityResponse, status_code=status.HTTP_201_CREATED)
async def add_city(
    city: CityCreate,
    service: CityServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Добавление города (Только админ)"""
    security.check_admin(current_user, "добавлять города")

    try:
        new_city = await service.add_city(city)
        return new_city
    except CityExists as e:
        raise HTTPException(status_code=409, detail=str(e))

@router.delete("/{city_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_city(
    city_id: int,
    service: CityServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Удаление города (Только админ)"""
    security.check_admin(current_user, "удалять города")

    try:
        await service.remove_city(city_id)
    except CityNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))

@router.put("/{city_id}", response_model=CityResponse)
async def update_city(
    city_id: int,
    city: CityCreate,
    service: CityServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Переименование города (Только админ)"""
    security.check_admin(current_user, "редактировать города")

    try:
        return await service.update_city(city_id, city)
    except CityNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except CityExists as e:
        raise HTTPException(status_code=409, detail=str(e))

@router.get("/", response_model=CitiesListResponse)
async def list_cities(request: Request, service: CityServiceDep):
    """Список всех городов (Публичный)"""
    return await service.list_cities()


class CityResolveRequest(BaseModel):
    lat: float = Field(..., ge=-90, le=90, description="Широта")
    lon: float = Field(..., ge=-180, le=180, description="Долгота")


@router.post("/resolve", response_model=CityResponse | None)
@limiter.limit(RATE_LIMIT_DEFAULT)
async def resolve_city(
    request: Request,
    body: CityResolveRequest,
    service: CityServiceDep,
    _: None = Depends(verify_hmac_signature),
):
    """Город по координатам пользователя (Публичный, HMAC как /search/key).

    Вызывается ещё до логина — например, для фильтрации каталога по городу.
    null, если рядом нет ни одного города (см. mydb.city_id_for_point).
    """
    return await service.resolve_by_location(body.lat, body.lon)
