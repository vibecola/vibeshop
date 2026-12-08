"""Экран «Пользователи» админки: аккаунты приложения и начисление генераций.

Зачем начисление отдельно от `POST /mobile/photo-generation/admin/balance`: та
ручка записывает ИТОГ, а здесь админ выдаёт сотруднику N генераций. Итог,
посчитанный на экране, вернул бы генерацию, потраченную между открытием
карточки и нажатием; прибавка считается под блокировкой строки.

Выдают сумму, а не число генераций: цена генерации меняется, а в проводке
остаётся то, что реально начислили. Сколько это генераций, экран считает сам.
"""
from __future__ import annotations

from fastapi import HTTPException, status

from app.models.admin_app_users import (
    AppUserBalance,
    AppUserCard,
    AppUserGrantRequest,
    AppUserGrantResponse,
    AppUserListResponse,
)
from app.repositories.admin_app_users import AccountGone, AdminAppUsersRepository
from app.repositories.photo_generation import PhotoGenerationRepository
from app.utils.generation_errors import short_error

RECENT_JOBS = 20
RECENT_TRANSACTIONS = 20
ALLOWED_DAYS = (7, 30, 90)


def _balance(balance: int, reserved: int, price: int | None) -> AppUserBalance:
    available = balance - reserved
    return AppUserBalance(
        balance=balance,
        reserved_balance=reserved,
        available=available,
        generation_price=price,
        generations_left=(max(available, 0) // price) if price else None,
    )


def _duration(job: dict) -> float | None:
    if job["status"] != "completed" or job["completed_at"] is None:
        return None
    start = job["started_at"] or job["created_at"]
    return max((job["completed_at"] - start).total_seconds(), 0.0)


def _job(job: dict) -> dict:
    raw = job.get("error_message")
    short = short_error(raw)
    return {
        **job,
        "duration_seconds": _duration(job),
        "error_message": short,
        "error_detail": raw if raw and raw != short else None,
    }


class AdminAppUsersService:
    def __init__(self, repo: AdminAppUsersRepository, pricing: PhotoGenerationRepository) -> None:
        self.repo = repo
        self.pricing = pricing

    async def list(
        self, *, q: str, provider: str | None, offset: int, limit: int
    ) -> AppUserListResponse:
        items, total = await self.repo.list_accounts(
            q=q, provider=provider, offset=offset, limit=limit
        )
        price = await self.pricing.get_generation_price()
        return AppUserListResponse(items=items, total=total, generation_price=price or None)

    async def card(self, account_id: int, days: int) -> AppUserCard:
        if days not in ALLOWED_DAYS:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Период: 7, 30 или 90 дней")
        account = await self.repo.get_account(account_id)
        if account is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Аккаунт не найден")

        price = await self.pricing.get_generation_price()
        stats = await self.repo.generation_stats(account_id)
        daily = await self.repo.daily(account_id, days)
        jobs = await self.repo.recent_jobs(account_id, RECENT_JOBS)
        transactions = await self.repo.recent_transactions(account_id, RECENT_TRANSACTIONS)

        avg = stats.get("avg_duration_seconds")
        return AppUserCard(
            account=account,
            balance=_balance(account["balance"], account["reserved_balance"], price or None),
            stats={
                **stats,
                "avg_duration_seconds": float(avg) if avg is not None else None,
                "spent": int(stats.get("spent") or 0),
            },
            days=days,
            daily=daily,
            jobs=[_job(job) for job in jobs],
            transactions=transactions,
        )

    async def grant(
        self, account_id: int, data: AppUserGrantRequest, admin_user_id: int | None
    ) -> AppUserGrantResponse:
        # Без цены начисление всё равно проходит: выдают деньги, цена нужна только подписи.
        price = await self.pricing.get_generation_price() or None
        try:
            result = await self.repo.grant(
                account_id=account_id,
                amount=data.amount,
                price=price,
                admin_user_id=admin_user_id,
                reason=data.reason.strip(),
                request_key=data.request_key,
            )
        except AccountGone:
            raise HTTPException(status.HTTP_409_CONFLICT, "Аккаунт удалён")
        if result is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Аккаунт не найден")

        return AppUserGrantResponse(
            balance=_balance(result["balance"], result["reserved_balance"], price),
            amount=result["amount"],
            transaction_id=result["transaction_id"],
            repeated=result["repeated"],
        )
