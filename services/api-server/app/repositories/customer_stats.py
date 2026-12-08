"""Сводка по мобильным аккаунтам — запросы к `customer.*`.

Сутки режутся по Москве, тем же поясом, что у агрегатов аналитики
(`internal/aggday` в сервисе аналитики) и у заказов в кабинете компании:
«сегодня» на одном экране не должно начинаться в двух разных местах.

Живой аккаунт — `deleted_at IS NULL`. Регистрации за период считаются по всем
строкам, включая удалённые потом: регистрация была, и удаление позже её не
отменяет. Разрезы (провайдер, платформа) — только по живым.
"""
from __future__ import annotations

from datetime import date

import asyncpg

_TZ = "Europe/Moscow"

# Границы периода — местные полуночи дат ГГГГ-ММ-ДД.
_PERIOD_FROM = f"($1::date::timestamp AT TIME ZONE '{_TZ}')"
_PERIOD_TO = f"(($2::date + 1)::timestamp AT TIME ZONE '{_TZ}')"
_PREV_FROM = f"($3::date::timestamp AT TIME ZONE '{_TZ}')"
_PREV_TO = f"(($4::date + 1)::timestamp AT TIME ZONE '{_TZ}')"

TOTALS_SQL = f"""
SELECT
    count(*) FILTER (WHERE deleted_at IS NULL)                                   AS accounts,
    count(*) FILTER (WHERE deleted_at IS NOT NULL)                               AS deleted,
    count(*) FILTER (WHERE created_at >= {_PERIOD_FROM} AND created_at < {_PERIOD_TO}) AS new_period,
    count(*) FILTER (WHERE created_at >= {_PREV_FROM} AND created_at < {_PREV_TO})     AS new_previous_period
FROM customer.oauth_accounts
"""

ACTIVE_SQL = f"""
SELECT
    count(DISTINCT oauth_account_id) FILTER (
        WHERE created_at >= {_PERIOD_FROM} AND created_at < {_PERIOD_TO}) AS active_period,
    count(DISTINCT oauth_account_id) FILTER (
        WHERE created_at >= {_PREV_FROM} AND created_at < {_PREV_TO})     AS active_previous_period
FROM customer.sessions
WHERE created_at >= LEAST({_PERIOD_FROM}, {_PREV_FROM})
  AND created_at <  GREATEST({_PERIOD_TO}, {_PREV_TO})
"""

NEW_PER_DAY_SQL = f"""
SELECT (created_at AT TIME ZONE '{_TZ}')::date AS day, count(*) AS accounts
FROM customer.oauth_accounts
WHERE created_at >= {_PERIOD_FROM} AND created_at < {_PERIOD_TO}
GROUP BY 1
ORDER BY 1
"""

BY_PROVIDER_SQL = """
SELECT provider AS value, count(*) AS accounts
FROM customer.oauth_accounts
WHERE deleted_at IS NULL
GROUP BY 1
ORDER BY 2 DESC, 1
"""

# Платформа последнего входа: DISTINCT ON по аккаунту, самая свежая строка
# сессии. Аккаунт без единой сессии (не бывает, но) в разрез не попадает.
BY_PLATFORM_SQL = """
SELECT s.platform AS value, count(*) AS accounts
FROM (
    SELECT DISTINCT ON (oauth_account_id) oauth_account_id, platform
    FROM customer.sessions
    ORDER BY oauth_account_id, created_at DESC
) s
JOIN customer.oauth_accounts a ON a.id = s.oauth_account_id AND a.deleted_at IS NULL
GROUP BY 1
ORDER BY 2 DESC, 1
"""

class CustomerStatsRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    # Даты — объектами date, не строками: asyncpg кодирует параметр по типу
    # плейсхолдера ($1::date) и строку в него не примет.
    async def totals(self, date_from: date, date_to: date, prev_from: date, prev_to: date) -> dict:
        row = await self.pool.fetchrow(TOTALS_SQL, date_from, date_to, prev_from, prev_to)
        return dict(row)

    async def active(self, date_from: date, date_to: date, prev_from: date, prev_to: date) -> dict:
        row = await self.pool.fetchrow(ACTIVE_SQL, date_from, date_to, prev_from, prev_to)
        return dict(row)

    async def new_per_day(self, date_from: date, date_to: date) -> list[dict]:
        rows = await self.pool.fetch(NEW_PER_DAY_SQL, date_from, date_to)
        return [{"day": r["day"].isoformat(), "accounts": r["accounts"]} for r in rows]

    async def by_provider(self) -> list[dict]:
        return [dict(r) for r in await self.pool.fetch(BY_PROVIDER_SQL)]

    async def by_platform(self) -> list[dict]:
        return [dict(r) for r in await self.pool.fetch(BY_PLATFORM_SQL)]
