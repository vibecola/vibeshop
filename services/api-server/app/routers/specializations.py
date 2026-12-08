from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.database import get_db_pool
from app.exceptions import (
    ForbiddenError,
    SpecialistNotFound,
    SpecializationAlreadyExists,
    SpecializationNotFound,
    ValidationError,
)
from app.models.specialists import (
    SpecialistRole,
    SpecializationCreate,
    SpecializationListItem,
    SpecializationResponse,
    SpecializationUpdate,
)
from app.repositories.specialists import SpecialistRepository
from app.services.specialists import SpecialistService
from app.utils import security
from app.utils.logging import get_logger

router = APIRouter(prefix="/specializations", tags=["Specializations"])
logger = get_logger("routers.specializations")


# --- Response Models ---

class OperationResult(BaseModel):
    """Результат успешной операции"""
    ok: bool


# --- Dependencies ---

def get_specialist_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> SpecialistRepository:
    return SpecialistRepository(pool)

def get_specialist_service(
    repo: SpecialistRepository = Depends(get_specialist_repository),
) -> SpecialistService:
    return SpecialistService(repo)

SpecialistServiceDep = Annotated[SpecialistService, Depends(get_specialist_service)]


# --- Admin: specialization CRUD ---

@router.post("/", response_model=SpecializationResponse, status_code=status.HTTP_201_CREATED)
async def create_specialization(
    data: SpecializationCreate,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Создать специализацию (Только админ). Slug генерируется автоматически."""
    try:
        security.check_admin(current_user, "создавать специализации")
    except ForbiddenError as e:
        logger.warning(f"Unauthorized admin action attempt | user_id={current_user['id']} action=create_specialization")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    
    return await service.create_specialization(data)


@router.patch("/{specialization_id}", response_model=SpecializationResponse)
async def update_specialization(
    specialization_id: int,
    data: SpecializationUpdate,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Обновить специализацию (Только админ). При изменении name slug перегенерируется."""
    try:
        security.check_admin(current_user, "редактировать специализации")
    except ForbiddenError as e:
        logger.warning(f"Unauthorized admin action attempt | user_id={current_user['id']} action=update_specialization specialization_id={specialization_id}")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    
    try:
        return await service.update_specialization(specialization_id, data)
    except SpecializationNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/{specialization_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_specialization(
    specialization_id: int,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Физически удалить специализацию (Только админ)."""
    try:
        security.check_admin(current_user, "удалять специализации")
    except ForbiddenError as e:
        logger.warning(f"Unauthorized admin action attempt | user_id={current_user['id']} action=delete_specialization specialization_id={specialization_id}")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    
    try:
        await service.delete_specialization(specialization_id)
    except SpecializationNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


# --- Public: list ---

@router.get("/", response_model=list[SpecializationListItem])
async def list_specializations(
    service: SpecialistServiceDep,
    role: SpecialistRole | None = Query(None, description="Фильтр по роли (expert / master)"),
):
    """Справочник специализаций без пагинации (Публичный)"""
    return await service.list_specializations(
        role=role.value if role is not None else None,
    )


# --- Self-service: link to own profile ---

@router.post("/me/{specialization_id}", response_model=OperationResult, status_code=status.HTTP_201_CREATED)
async def add_my_specialization(
    specialization_id: int,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Привязать специализацию к собственному профилю"""
    try:
        await service.add_my_specialization(current_user["id"], specialization_id)
        return OperationResult(ok=True)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except SpecializationAlreadyExists as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/me/{specialization_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_my_specialization(
    specialization_id: int,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Отвязать специализацию от собственного профиля"""
    try:
        await service.remove_my_specialization(current_user["id"], specialization_id)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except SpecializationNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


# --- Admin: link to specialist ---

@router.post("/specialists/{specialist_id}/{specialization_id}", response_model=OperationResult, status_code=status.HTTP_201_CREATED)
async def add_specialization_to_specialist(
    specialist_id: int,
    specialization_id: int,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Привязать специализацию к специалисту (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать специалистов")
    except ForbiddenError as e:
        logger.warning(f"Unauthorized admin action attempt | user_id={current_user['id']} action=add_specialization specialist_id={specialist_id}")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    try:
        await service.add_specialization(specialist_id, specialization_id)
        return OperationResult(ok=True)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except SpecializationAlreadyExists as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/specialists/{specialist_id}/{specialization_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_specialization_from_specialist(
    specialist_id: int,
    specialization_id: int,
    service: SpecialistServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Отвязать специализацию от специалиста (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать специалистов")
    except ForbiddenError as e:
        logger.warning(f"Unauthorized admin action attempt | user_id={current_user['id']} action=remove_specialization specialist_id={specialist_id}")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))

    try:
        await service.remove_specialization(specialist_id, specialization_id)
    except (SpecialistNotFound, SpecializationNotFound) as e:
        raise HTTPException(status_code=404, detail=str(e))
