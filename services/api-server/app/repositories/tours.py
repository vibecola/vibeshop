"""Отметки «аккаунт видел подсказку об обновлении» (миграция 203)."""

import asyncpg

_COLUMNS = "tour_id, outcome, step, seen_at"


class TourRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def list_for_user(self, user_id: int) -> list[dict]:
        rows = await self.pool.fetch(
            f"""
            SELECT {_COLUMNS}
              FROM mydb.user_tours
             WHERE user_id = $1
             ORDER BY seen_at DESC
            """,
            user_id,
        )
        return [dict(row) for row in rows]

    async def upsert(self, *, user_id: int, tour_id: str, outcome: str, step: int) -> dict:
        """Записать показ или перезаписать прежний.

        Последняя запись побеждает: подсказку можно посмотреть повторно со
        страницы «Что нового», и новый исход честнее старого.
        """
        row = await self.pool.fetchrow(
            f"""
            INSERT INTO mydb.user_tours (user_id, tour_id, outcome, step)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (user_id, tour_id) DO UPDATE SET
                outcome = EXCLUDED.outcome,
                step = EXCLUDED.step,
                seen_at = now()
            RETURNING {_COLUMNS}
            """,
            user_id,
            tour_id,
            outcome,
            step,
        )
        return dict(row)

    async def account_created_at(self, user_id: int):
        return await self.pool.fetchval("SELECT created_at FROM mydb.users WHERE id = $1", user_id)
