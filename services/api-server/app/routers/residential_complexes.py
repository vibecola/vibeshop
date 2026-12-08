from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.database import get_db_pool
from app.exceptions import AlreadyExistsError, NotFoundError, ValidationError
from app.models.residential_complexes import (
    ResidentialComplexCreate,
    ResidentialComplexResponse,
    ResidentialComplexUpdate,
)
from app.repositories.residential_complexes import ResidentialComplexRepository
from app.services.residential_complexes import ResidentialComplexService
from app.utils import security

router = APIRouter(prefix="/residential-complexes", tags=["Residential complexes"])


def get_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> ResidentialComplexService:
    return ResidentialComplexService(ResidentialComplexRepository(pool))


ServiceDep = Annotated[ResidentialComplexService, Depends(get_service)]


@router.get("/", response_model=list[ResidentialComplexResponse])
async def list_residential_complexes(
    service: ServiceDep,
    city_id: int = Query(..., ge=1, description="Город (ID из /cities)"),
):
    """Жилые комплексы города для выбора в проекте (Публичный). Только активные."""
    return await service.list_by_city(city_id)


@router.get("/admin", response_model=list[ResidentialComplexResponse])
async def admin_list_residential_complexes(
    service: ServiceDep,
    city_id: int = Query(..., ge=1),
    current_user: dict = Depends(security.get_current_user),
):
    """Все ЖК города, включая скрытые (Только админ)."""
    security.check_admin(current_user, "просматривать справочник ЖК")
    return await service.list_by_city(city_id, include_inactive=True)


@router.post("/", response_model=ResidentialComplexResponse, status_code=status.HTTP_201_CREATED)
async def create_residential_complex(
    data: ResidentialComplexCreate,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Добавить ЖК в справочник (Только админ)."""
    security.check_admin(current_user, "добавлять ЖК")
    try:
        return await service.create(data)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AlreadyExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.patch("/{rc_id}", response_model=ResidentialComplexResponse)
async def update_residential_complex(
    rc_id: int,
    data: ResidentialComplexUpdate,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Переименовать, перенести или скрыть ЖК (Только админ). Удаления нет: на ЖК ссылаются проекты."""
    security.check_admin(current_user, "править ЖК")
    try:
        return await service.update(rc_id, data)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AlreadyExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
