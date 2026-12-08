from __future__ import annotations

from datetime import date

import asyncpg
from fastapi import APIRouter, Depends, Query

from app.database import get_db_pool
from app.models.onboarding import OnboardingEventCreate, OnboardingFunnelResponse
from app.repositories.onboarding import OnboardingRepository
from app.services.onboarding import OnboardingService
from app.utils import security

router = APIRouter(tags=["Onboarding Analytics"])


def get_onboarding_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> OnboardingService:
    return OnboardingService(OnboardingRepository(pool))


@router.post("/onboarding/event", status_code=204)
async def track_onboarding_event(
    body: OnboardingEventCreate,
    current_user: dict = Depends(security.get_current_user),
    service: OnboardingService = Depends(get_onboarding_service),
):
    """Записать событие онбординга (started / completed / skipped)."""
    await service.track_event(
        user_id=current_user["id"],
        user_type=current_user["user_type"],
        step=body.step,
        action=body.action.value,
    )


@router.get("/admin/onboarding/funnel", response_model=OnboardingFunnelResponse)
async def get_onboarding_funnel(
    role: str = Query(..., pattern="^(specialist|company)$"),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    current_user: dict = Depends(security.get_current_user),
    service: OnboardingService = Depends(get_onboarding_service),
):
    """Воронка онбординга по шагам. Только для админов."""
    if current_user["user_type"] != "admin":
        from fastapi import HTTPException, status
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Доступ только для администраторов",
        )

    return await service.get_funnel(role, date_from, date_to)
