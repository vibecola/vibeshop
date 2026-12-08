"""Подсказки об обновлениях сайта: что аккаунт уже видел.

Логики здесь почти нет, и это правильно: какие подсказки существуют, кому и
где они показываются, решает сайт по своему реестру. Сервер отвечает на один
вопрос («видел ли этот аккаунт вот эту?») и запоминает ответ. Право на запись
проверять нечего: аккаунт пишет только про себя, `user_id` берётся из сессии,
а не из тела.
"""

from app.models.tours import TourSeenRequest, TourSeenResponse, ToursResponse
from app.repositories.tours import TourRepository


class TourService:
    def __init__(self, repo: TourRepository):
        self.repo = repo

    async def list_seen(self, user: dict) -> ToursResponse:
        rows = await self.repo.list_for_user(user["id"])
        created_at = await self.repo.account_created_at(user["id"])
        return ToursResponse(
            seen=[TourSeenResponse(**row) for row in rows],
            account_created_at=created_at,
        )

    async def mark_seen(self, user: dict, tour_id: str, body: TourSeenRequest) -> TourSeenResponse:
        row = await self.repo.upsert(
            user_id=user["id"],
            tour_id=tour_id,
            outcome=body.outcome.value,
            step=body.step,
        )
        return TourSeenResponse(**row)
