"""Сервис аналитики для admin-эндпоинтов."""
from __future__ import annotations

from app.repositories.users import UserRepository


class AdminAnalyticsService:
    def __init__(self, user_repo: UserRepository) -> None:
        self.user_repo = user_repo

    async def get_registration_stats(self) -> dict:
        specialists, companies = await _gather(
            self.user_repo.get_registration_stats("specialist"),
            self.user_repo.get_registration_stats("company"),
        )
        return {"specialists": specialists, "companies": companies}


async def _gather(*coros):
    import asyncio
    return await asyncio.gather(*coros)
