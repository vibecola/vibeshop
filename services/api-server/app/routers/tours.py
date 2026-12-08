"""Подсказки об обновлениях сайта, которые текущий аккаунт уже видел."""

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Path

from app.database import get_db_pool
from app.models.tours import TOUR_ID_PATTERN, TourSeenRequest, TourSeenResponse, ToursResponse
from app.repositories.tours import TourRepository
from app.services.tours import TourService
from app.utils import security

router = APIRouter(prefix="/users/me/tours", tags=["Tours"])


def get_tour_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> TourService:
    return TourService(TourRepository(pool))


TourServiceDep = Annotated[TourService, Depends(get_tour_service)]


@router.get("", response_model=ToursResponse)
async def list_seen(
    service: TourServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.list_seen(current_user)


# PUT, а не POST: повторный показ той же подсказки перезаписывает отметку, а не
# добавляет вторую, и сайт вправе слать его столько раз, сколько показывал.
@router.put("/{tour_id}", response_model=TourSeenResponse)
async def mark_seen(
    body: TourSeenRequest,
    service: TourServiceDep,
    tour_id: str = Path(pattern=TOUR_ID_PATTERN),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.mark_seen(current_user, tour_id, body)
