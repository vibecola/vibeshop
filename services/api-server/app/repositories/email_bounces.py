"""Отказы доставки писем: запись разобранных DSN и «у кого почта не доходит».

Отказ привязан к **адресу**, а не к компании: пользователя находят по текущему
`mydb.users.email`. Сменил адрес — старые отказы к нему больше не относятся, и плашка
уходит сама. Учитываются только окончательные отказы (`permanent`, код 5.x.x) за
последние `days` дней: временные («ящик недоступен, повторю») человеку ничего не говорят.
"""

import asyncpg

from app.utils.dsn import Bounce

# Отказ, который относится к пользователю сейчас: его текущий адрес, окончательный, свежий
# и после того, как человек нажал «Я проверил адрес». Алиасы: u — пользователь, b — отказ,
# d — его отметка. $days — номер параметра со сроком.
_PROBLEM_SQL = """
    lower(b.recipient) = lower(trim(u.email))
    AND b.permanent
    AND b.bounced_at > now() - make_interval(days => {days})
    AND (d.dismissed_at IS NULL OR b.bounced_at > d.dismissed_at)
"""


class EmailBouncesRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def insert(self, bounces: list[Bounce]) -> list[str]:
        """Записать отказы; возвращает `source_key` новых — повторно разобранные пропускаются."""
        if not bounces:
            return []
        rows = await self.pool.fetch(
            """
            INSERT INTO mydb.email_bounces
                (source_key, recipient, message_id, status, diagnostic, permanent, bounced_at)
            SELECT k, r, m, s, d, p, COALESCE(t, now())
            FROM unnest($1::text[], $2::text[], $3::text[], $4::text[], $5::text[], $6::boolean[],
                        $7::timestamptz[]) AS u(k, r, m, s, d, p, t)
            ON CONFLICT (source_key) DO NOTHING
            RETURNING source_key
            """,
            [b.source_key for b in bounces],
            [b.recipient for b in bounces],
            [b.message_id for b in bounces],
            [b.status for b in bounces],
            [b.diagnostic for b in bounces],
            [b.permanent for b in bounces],
            [b.bounced_at for b in bounces],
        )
        return [r["source_key"] for r in rows]

    async def problem_for_user(self, user_id: int, days: int) -> dict | None:
        """Последний отказ на текущий адрес пользователя, если плашку надо показывать."""
        row = await self.pool.fetchrow(
            f"""
            SELECT b.recipient, b.status, b.diagnostic, b.bounced_at
            FROM mydb.users u
            -- Отметка раньше отказов: условие соединения с отказами читает d.dismissed_at.
            LEFT JOIN mydb.email_bounce_dismissals d ON d.user_id = u.id
            JOIN mydb.email_bounces b ON {_PROBLEM_SQL.format(days="$2")}
            WHERE u.id = $1
            ORDER BY b.bounced_at DESC
            LIMIT 1
            """,
            user_id,
            days,
        )
        return dict(row) if row else None

    async def dismiss(self, user_id: int) -> None:
        """«Я проверил адрес»: плашка скрыта до следующего отказа."""
        await self.pool.execute(
            """
            INSERT INTO mydb.email_bounce_dismissals (user_id) VALUES ($1)
            ON CONFLICT (user_id) DO UPDATE SET dismissed_at = now()
            """,
            user_id,
        )

    async def list_problems(self, days: int) -> list[dict]:
        """Кабинеты, у которых почта не доходит: по последнему отказу на аккаунт.

        Отмеченные «Я проверил адрес» тоже здесь, с `dismissed_at`: админу важно знать, что
        человек видел плашку, а следующего письма ещё не было.
        """
        rows = await self.pool.fetch(
            """
            SELECT * FROM (
                SELECT DISTINCT ON (u.id)
                       u.id AS user_id, u.user_type,
                       c.id AS company_id, c.name AS company_name,
                       sp.id AS specialist_id, sp.full_name AS specialist_name,
                       b.recipient, b.status, b.diagnostic, b.bounced_at, d.dismissed_at,
                       COUNT(*) OVER (PARTITION BY u.id) AS bounces_count
                FROM mydb.email_bounces b
                JOIN mydb.users u ON lower(trim(u.email)) = lower(b.recipient) AND u.deleted_at IS NULL
                LEFT JOIN mydb.companies c ON c.user_id = u.id AND c.deleted_at IS NULL
                LEFT JOIN mydb.specialists sp ON sp.user_id = u.id AND sp.deleted_at IS NULL
                LEFT JOIN mydb.email_bounce_dismissals d ON d.user_id = u.id
                WHERE b.permanent AND b.bounced_at > now() - make_interval(days => $1)
                ORDER BY u.id, b.bounced_at DESC
            ) last
            ORDER BY bounced_at DESC
            LIMIT 200
            """,
            days,
        )
        return [dict(r) for r in rows]
