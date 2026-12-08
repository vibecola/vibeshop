from __future__ import annotations

from datetime import date

from fastapi import HTTPException, status

from app.models.onboarding import OnboardingFunnelResponse, OnboardingStepStats
from app.repositories.onboarding import OnboardingRepository

STEPS_BY_ROLE: dict[str, int] = {
    "specialist": 6,
    "company": 5,
}


class OnboardingService:
    def __init__(self, repo: OnboardingRepository) -> None:
        self.repo = repo

    async def track_event(
        self,
        user_id: int,
        user_type: str,
        step: int,
        action: str,
    ) -> None:
        max_steps = STEPS_BY_ROLE.get(user_type)
        if max_steps is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Онбординг доступен только для специалистов и компаний",
            )
        if step > max_steps:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Максимальный шаг для {user_type} — {max_steps}",
            )

        await self.repo.record_event(user_id, user_type, step, action)

    async def get_funnel(
        self,
        role: str,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> OnboardingFunnelResponse:
        if role not in STEPS_BY_ROLE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="role должен быть 'specialist' или 'company'",
            )

        rows = await self.repo.get_funnel(role, date_from, date_to)

        steps = [
            OnboardingStepStats(
                step=row["step"],
                started=row["started"],
                completed=row["completed"],
                skipped=row["skipped"],
                abandoned=row["abandoned"],
            )
            for row in rows
        ]

        return OnboardingFunnelResponse(role=role, steps=steps)
