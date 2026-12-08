"""Почта глазами админа: чья почта отвечает отказом.

Только чтение: `email_bounces`, по одному последнему отказу на адрес, с аккаунтом, чей
текущий адрес он задевает.
"""

import asyncpg

from app.repositories.procurement import _escape_like


class AdminMailRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def list_bounces(self, days: int, q: str | None) -> list[dict]:
        """Адреса с окончательным отказом за `days` дней: последний отказ, их число, чей адрес.

        Адрес, который сейчас не принадлежит ни одному аккаунту (сменили, опечатка при
        регистрации), тоже здесь — с пустым аккаунтом.
        """
        q = (q or "").strip()
        pattern = f"%{_escape_like(q)}%" if q else None
        rows = await self.pool.fetch(
            """
            SELECT last.*, acc.*
            FROM (
                SELECT DISTINCT ON (b.recipient)
                       b.recipient, b.status, b.diagnostic, b.bounced_at,
                       COUNT(*) OVER (PARTITION BY b.recipient) AS bounces_count
                FROM mydb.email_bounces b
                WHERE b.permanent AND b.bounced_at > now() - make_interval(days => $1)
                ORDER BY b.recipient, b.bounced_at DESC
            ) last
            LEFT JOIN LATERAL (
                SELECT u.id AS user_id, u.user_type,
                       c.id AS company_id, c.name AS company_name,
                       sp.id AS specialist_id, sp.full_name AS specialist_name,
                       d.dismissed_at
                FROM mydb.users u
                LEFT JOIN mydb.companies c ON c.user_id = u.id AND c.deleted_at IS NULL
                LEFT JOIN mydb.specialists sp ON sp.user_id = u.id AND sp.deleted_at IS NULL
                LEFT JOIN mydb.email_bounce_dismissals d ON d.user_id = u.id
                WHERE lower(trim(u.email)) = last.recipient AND u.deleted_at IS NULL
                ORDER BY u.id
                LIMIT 1
            ) acc ON true
            WHERE $2::text IS NULL
               OR last.recipient ILIKE $2 OR acc.company_name ILIKE $2 OR acc.specialist_name ILIKE $2
            ORDER BY last.bounced_at DESC
            LIMIT 500
            """,
            days,
            pattern,
        )
        return [dict(r) for r in rows]
