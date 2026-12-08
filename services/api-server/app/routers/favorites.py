from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Query, status

from app.database import get_db_pool
from app.models.favorites import FavoriteListResponse
from app.repositories.favorites import FavoritesRepository
from app.repositories.specialists import SpecialistRepository
from app.services.favorites import FavoritesService
from app.utils import security

router = APIRouter(prefix="/favorites", tags=["Favorites"])


def get_favorites_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> FavoritesRepository:
    return FavoritesRepository(pool)


def get_specialist_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> SpecialistRepository:
    return SpecialistRepository(pool)


def get_favorites_service(
    favorites_repo: FavoritesRepository = Depends(get_favorites_repository),
    specialist_repo: SpecialistRepository = Depends(get_specialist_repository),
) -> FavoritesService:
    return FavoritesService(favorites_repo, specialist_repo)


FavoritesServiceDep = Annotated[FavoritesService, Depends(get_favorites_service)]


@router.get(
    "/{product_id}/check",
    summary="Проверить, есть ли товар в избранном",
)
async def check_favorite(
    product_id: int,
    service: FavoritesServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.is_favorited(product_id, current_user)


@router.post(
    "/{product_id}",
    status_code=status.HTTP_200_OK,
    summary="Добавить товар в избранное",
)
async def add_to_favorites(
    product_id: int,
    service: FavoritesServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.add_to_favorites(product_id, current_user)


@router.delete(
    "/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Убрать товар из избранного",
)
async def remove_from_favorites(
    product_id: int,
    service: FavoritesServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    await service.remove_from_favorites(product_id, current_user)


@router.get(
    "/",
    response_model=FavoriteListResponse,
    summary="Список избранных товаров специалиста",
)
async def list_favorites(
    service: FavoritesServiceDep,
    current_user: dict = Depends(security.get_current_user),
    page: int = Query(1, ge=1, description="Номер страницы"),
    page_size: int = Query(20, ge=1, le=100, description="Размер страницы"),
    search: str = Query(None, description="Поиск по названию товара"),
):
    return await service.list_favorites(current_user, page=page, page_size=page_size, search=search)
