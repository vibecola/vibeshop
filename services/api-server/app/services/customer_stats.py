"""Сводка по мобильным аккаунтам для админки.

Период приходит датами ГГГГ-ММ-ДД по Москве; «предыдущий период» — такой же
по длине и примыкающий спереди, как у `compare=previous` в кабинете компании:
окно в 30 дней никогда не сравнивается с 31.
"""
from __future__ import annotations

import asyncio
from datetime import date, timedelta

from app.repositories.customer_stats import CustomerStatsRepository

MAX_PERIOD_DAYS = 400


class InvalidPeriod(ValueError):
    pass


def period_bounds(date_from: str, date_to: str) -> tuple[date, date, date, date]:
    """(from, to, prev_from, prev_to) или InvalidPeriod."""
    try:
        start = date.fromisoformat(date_from)
        end = date.fromisoformat(date_to)
    except ValueError as exc:
        raise InvalidPeriod("Даты ожидаются в формате ГГГГ-ММ-ДД") from exc
    if end < start:
        raise InvalidPeriod("date_to раньше date_from")
    days = (end - start).days + 1
    if days > MAX_PERIOD_DAYS:
        raise InvalidPeriod(f"Период шире потолка {MAX_PERIOD_DAYS} суток")
    prev_to = start - timedelta(days=1)
    prev_from = prev_to - timedelta(days=days - 1)
    return start, end, prev_from, prev_to


class CustomerStatsService:
    def __init__(self, repo: CustomerStatsRepository) -> None:
        self.repo = repo

    async def report(self, date_from: str, date_to: str) -> dict:
        start, end, prev_from, prev_to = period_bounds(date_from, date_to)

        totals, active, per_day, by_provider, by_platform = await asyncio.gather(
            self.repo.totals(start, end, prev_from, prev_to),
            self.repo.active(start, end, prev_from, prev_to),
            self.repo.new_per_day(start, end),
            self.repo.by_provider(),
            self.repo.by_platform(),
        )
        return {
            "date_from": start.isoformat(),
            "date_to": end.isoformat(),
            "totals": {
                "accounts": totals["accounts"],
                "deleted": totals["deleted"],
                "new_period": totals["new_period"],
                "new_previous_period": totals["new_previous_period"],
                "active_period": active["active_period"],
                "active_previous_period": active["active_previous_period"],
            },
            "by_provider": by_provider,
            "by_platform": by_platform,
            "new_per_day": per_day,
        }
