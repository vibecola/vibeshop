from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.database import get_db_pool
from app.exceptions import AlreadyExistsError, NotFoundError, ValidationError
from app.models import (
    RoomCategoryBatchRequest,
    RoomCategoryIdsResponse,
    RoomCategoryReorderItem,
    RoomCreate,
    RoomReorderItem,
    RoomResponse,
    RoomUpdate,
)
from app.models.categories import CatalogImageFile
from app.redis import SafeRedis, get_redis
from app.repositories.categories import CategoryRepository
from app.repositories.rooms import RoomRepository
from app.services.rooms import RoomService
from app.utils import security
from app.utils.admin_auth import AdminUserDep

router = APIRouter(prefix="/rooms", tags=["Rooms"])

# --- Dependencies ---

def get_room_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> RoomRepository:
    return RoomRepository(pool)

# CategoryRepository already defined elsewhere, but good to have local helper or reuse
def get_category_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> CategoryRepository:
    return CategoryRepository(pool)

def get_room_service(
    room_repo: RoomRepository = Depends(get_room_repository),
    cat_repo: CategoryRepository = Depends(get_category_repository),
    redis: SafeRedis = Depends(get_redis),
) -> RoomService:
    return RoomService(room_repo, cat_repo, redis)

RoomServiceDep = Annotated[RoomService, Depends(get_room_service)]

# --- Routes ---

@router.post("/", response_model=RoomResponse, status_code=status.HTTP_201_CREATED)
async def create_room(
    room: RoomCreate,
    service: RoomServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Создать комнату (Только админ)"""
    security.check_admin(current_user, "создавать комнаты")
    try:
        return await service.create(room)
    except AlreadyExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))

@router.get("/", response_model=list[RoomResponse])
async def list_rooms(service: RoomServiceDep):
    """Получить список всех комнат с категориями (Публичный)"""
    return await service.get_all()

@router.get("/{room_id}", response_model=RoomResponse)
async def get_room(room_id: int, service: RoomServiceDep):
    """Получить комнату по ID (Публичный)"""
    try:
        return await service.get_by_id(room_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))

@router.patch("/reorder", status_code=status.HTTP_204_NO_CONTENT)
async def reorder_rooms(
    items: list[RoomReorderItem],
    service: RoomServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Обновить sort_order для нескольких комнат (Только админ)"""
    security.check_admin(current_user, "изменять порядок комнат")
    await service.reorder(items)


@router.patch("/{room_id}", response_model=RoomResponse)
async def update_room(
    room_id: int,
    room: RoomUpdate,
    service: RoomServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Обновить комнату (Только админ)"""
    security.check_admin(current_user, "обновлять комнаты")
    try:
        return await service.update(room_id, room)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AlreadyExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))

@router.delete("/{room_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_room(
    room_id: int,
    service: RoomServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Удалить комнату (Только админ)"""
    security.check_admin(current_user, "удалять комнаты")
    try:
        await service.delete(room_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))

# --- Room Categories ---

@router.get("/{room_id}/categories", response_model=RoomCategoryIdsResponse)
async def get_room_category_ids(room_id: int, service: RoomServiceDep):
    """Получить список ID категорий комнаты (Публичный)"""
    try:
        ids = await service.get_category_ids(room_id)
        return RoomCategoryIdsResponse(category_ids=ids)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


# Состав комнаты правит и скрипт проходки по дереву категорий (X-Service-Token):
# листья переезжают из-под узлов, и привязки надо перенести в том же прогоне,
# иначе комнаты стоят без товаров, пока кто-то не зайдёт в админку.

@router.post("/{room_id}/categories", status_code=status.HTTP_200_OK)
async def add_categories_to_room(
    room_id: int,
    body: RoomCategoryBatchRequest,
    service: RoomServiceDep,
    _: AdminUserDep,
):
    """Добавить несколько категорий в комнату (Только админ)"""
    try:
        await service.add_categories_batch(room_id, body.category_ids)
        return {"ok": True}
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{room_id}/categories", status_code=status.HTTP_204_NO_CONTENT)
async def remove_categories_from_room(
    room_id: int,
    body: RoomCategoryBatchRequest,
    service: RoomServiceDep,
    _: AdminUserDep,
):
    """Удалить несколько категорий из комнаты (Только админ)"""
    try:
        await service.remove_categories_batch(room_id, body.category_ids)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.patch("/{room_id}/categories/reorder", status_code=status.HTTP_204_NO_CONTENT)
async def reorder_room_categories(
    room_id: int,
    items: list[RoomCategoryReorderItem],
    service: RoomServiceDep,
    _: AdminUserDep,
):
    """Задать приоритет выдачи категорий внутри комнаты (Только админ).

    Меньше `sort_order` — выше в списке; при равных значениях порядок по имени.
    """
    try:
        await service.reorder_categories(room_id, items)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{room_id}/categories/{category_id}", status_code=status.HTTP_201_CREATED)
async def add_category_to_room(
    room_id: int,
    category_id: int,
    service: RoomServiceDep,
    _: AdminUserDep,
):
    """Добавить одну категорию в комнату (Только админ)"""
    try:
        await service.add_category(room_id, category_id)
        return {"ok": True}
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.delete("/{room_id}/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_category_from_room(
    room_id: int,
    category_id: int,
    service: RoomServiceDep,
    _: AdminUserDep,
):
    """Удалить одну категорию из комнаты (Только админ)"""
    try:
        await service.remove_category(room_id, category_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


# --- Room Images ---

@router.post("/{room_id}/image", status_code=status.HTTP_200_OK)
async def upload_room_image(
    room_id: int,
    service: RoomServiceDep,
    file: UploadFile = File(...),
    current_user: dict = Depends(security.get_current_user)
):
    """Загрузить изображение комнаты (Только админ)"""
    security.check_admin(current_user, "загружать изображения комнат")
    return await service.upload_image(room_id, file)


@router.post("/images/upload", response_model=CatalogImageFile, status_code=status.HTTP_201_CREATED)
async def upload_room_image_file(
    service: RoomServiceDep,
    file: UploadFile = File(...),
    current_user: dict = Depends(security.get_current_user)
):
    """Загрузить снимок комнаты до сохранения: в БД ничего не пишет, отдаёт адреса.

    Привязка — `PUT /{room_id}/image`. Так файл уезжает сразу при выборе,
    в том числе в форме новой комнаты (Только админ).
    """
    security.check_admin(current_user, "загружать изображения комнат")
    return await service.upload_image_file(file)


@router.put("/{room_id}/image", response_model=CatalogImageFile)
async def attach_room_image(
    room_id: int,
    data: CatalogImageFile,
    service: RoomServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Поставить в комнату снимок, загруженный через `POST /images/upload` (Только админ)."""
    security.check_admin(current_user, "менять изображения комнат")
    return await service.attach_image(room_id, data.image_url, data.thumbnail_url)


@router.delete("/{room_id}/image", status_code=status.HTTP_204_NO_CONTENT)
async def delete_room_image(
    room_id: int,
    service: RoomServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Удалить изображение комнаты (Только админ)"""
    security.check_admin(current_user, "удалять изображения комнат")
    await service.delete_image(room_id)
