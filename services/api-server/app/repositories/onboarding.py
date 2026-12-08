from __future__ import annotations

from datetime import date

import asyncpg


class OnboardingRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def record_event(
        self,
        user_id: int,
        role: str,
        step: int,
        action: str,
    ) -> None:
        await self.pool.execute(
            """
            INSERT INTO mydb.onboarding_events (user_id, role, step, action)
            VALUES ($1, $2, $3, $4)
            """,
            user_id,
            role,
            step,
            action,
        )

    async def get_funnel(
        self,
        role: str,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> list[asyncpg.Record]:
        conditions = ["role = $1"]
        params: list = [role]
        idx = 2

        if date_from:
            conditions.append(f"created_at >= ${idx}::date")
            params.append(date_from)
            idx += 1
        if date_to:
            conditions.append(f"created_at < ${idx}::date + INTERVAL '1 day'")
            params.append(date_to)
            idx += 1

        where = " AND ".join(conditions)

        return await self.pool.fetch(
            f"""
            SELECT
                step,
                COUNT(DISTINCT user_id) FILTER (WHERE action = 'started')   AS started,
                COUNT(DISTINCT user_id) FILTER (WHERE action = 'completed') AS completed,
                COUNT(DISTINCT user_id) FILTER (WHERE action = 'skipped')   AS skipped,
                COUNT(DISTINCT user_id) FILTER (WHERE action = 'abandoned') AS abandoned
            FROM mydb.onboarding_events
            WHERE {where}
            GROUP BY step
            ORDER BY step
            """,
            *params,
        )
