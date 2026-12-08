"""Словарь работ мастеров — экран /admin/master-works.

Одна ручка чтения на весь экран: в словаре сотни строк, и постраничный список
с серверным поиском был бы запросом на каждую букву ради того, что помещается
в один ответ. Очередь формулировок мастеров — те же строки с
`is_canonical: false`, отдельного адреса у неё нет.

Авторизация — общая `require_admin`: админская сессия или `X-Service-Token`.
"""
import asyncpg
from fastapi import APIRouter, Depends, HTTPException, status

from app.database import get_db_pool
from app.exceptions import AlreadyExistsError, NotFoundError, ValidationError
from app.models.master_works import (
    AdminMasterWork,
    AdminMasterWorkChange,
    AdminMasterWorkCreate,
    AdminMasterWorkMerge,
    AdminMasterWorksResponse,
    AdminMasterWorkUpdate,
)
from app.repositories.master_works import MasterWorksAdminRepository
from app.services.master_works_admin import MasterWorksAdminService
from app.utils.admin_auth import AdminUserDep

router = APIRouter(prefix="/admin/master-works", tags=["Admin Master Works"])


def get_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> MasterWorksAdminService:
    return MasterWorksAdminService(MasterWorksAdminRepository(pool))


def _http(error: Exception) -> HTTPException:
    if isinstance(error, NotFoundError):
        return HTTPException(status_code=404, detail=str(error))
    if isinstance(error, AlreadyExistsError):
        return HTTPException(status_code=409, detail=str(error))
    return HTTPException(status_code=400, detail=str(error))


@router.get("", response_model=AdminMasterWorksResponse)
async def list_master_works(
    current_user: AdminUserDep,
    service: MasterWorksAdminService = Depends(get_service),
):
    """Весь словарь: работы и формулировки мастеров, специализации, единицы."""
    return await service.list_all()


@router.post("", response_model=AdminMasterWork, status_code=status.HTTP_201_CREATED)
async def create_master_work(
    data: AdminMasterWorkCreate,
    current_user: AdminUserDep,
    service: MasterWorksAdminService = Depends(get_service),
):
    """Добавить работу в словарь."""
    try:
        return await service.create(data)
    except (AlreadyExistsError, ValidationError) as e:
        raise _http(e)


@router.patch("/{work_id}", response_model=AdminMasterWork)
async def update_master_work(
    work_id: int,
    data: AdminMasterWorkUpdate,
    current_user: AdminUserDep,
    service: MasterWorksAdminService = Depends(get_service),
):
    """Править работу; `is_canonical: true` принимает формулировку мастера в словарь."""
    try:
        return await service.update(work_id, data)
    except (NotFoundError, AlreadyExistsError, ValidationError) as e:
        raise _http(e)


@router.delete("/{work_id}", response_model=AdminMasterWorkChange)
async def delete_master_work(
    work_id: int,
    current_user: AdminUserDep,
    service: MasterWorksAdminService = Depends(get_service),
):
    """Удалить работу — вместе со строками в прайсах мастеров."""
    try:
        return await service.delete(work_id)
    except NotFoundError as e:
        raise _http(e)


@router.post("/{work_id}/merge", response_model=AdminMasterWorkChange)
async def merge_master_work(
    work_id: int,
    data: AdminMasterWorkMerge,
    current_user: AdminUserDep,
    service: MasterWorksAdminService = Depends(get_service),
):
    """Свести работу к другой: прайсы переезжают, название остаётся алиасом."""
    try:
        return await service.merge(work_id, data.into_id)
    except (NotFoundError, ValidationError) as e:
        raise _http(e)
