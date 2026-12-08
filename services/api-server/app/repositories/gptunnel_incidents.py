"""Журнал сбоев связи с GPTunnel — ai.gptunnel_incidents (миграция 212)."""
from __future__ import annotations

import asyncpg

_ERROR_MAX = 2000

_COLUMNS = "id, started_at, last_failed_at, ended_at, failed_checks, reason, error, alerted"


class GptunnelIncidentsRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def record_failure(self, *, reason: str, error: str) -> dict:
        """Неудачная проверка: продлевает открытый сбой или открывает новый."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    f"""
                    UPDATE ai.gptunnel_incidents
                    SET failed_checks = failed_checks + 1,
                        last_failed_at = now(),
                        reason = $1,
                        error = $2
                    WHERE ended_at IS NULL
                    RETURNING {_COLUMNS}
                    """,
                    reason,
                    error[:_ERROR_MAX],
                )
                if row is None:
                    row = await conn.fetchrow(
                        f"""
                        INSERT INTO ai.gptunnel_incidents (reason, error)
                        VALUES ($1, $2)
                        RETURNING {_COLUMNS}
                        """,
                        reason,
                        error[:_ERROR_MAX],
                    )
                return dict(row)

    async def mark_alerted(self, incident_id: int) -> None:
        await self.pool.execute(
            "UPDATE ai.gptunnel_incidents SET alerted = true WHERE id = $1",
            incident_id,
        )

    async def close_open(self) -> dict | None:
        """Удачная проверка: закрывает открытый сбой, если он был."""
        row = await self.pool.fetchrow(
            f"""
            UPDATE ai.gptunnel_incidents
            SET ended_at = now()
            WHERE ended_at IS NULL
            RETURNING {_COLUMNS}
            """
        )
        return dict(row) if row else None

    async def list_recent(self, limit: int) -> list[dict]:
        rows = await self.pool.fetch(
            f"""
            SELECT {_COLUMNS}
            FROM ai.gptunnel_incidents
            ORDER BY started_at DESC
            LIMIT $1
            """,
            limit,
        )
        return [dict(row) for row in rows]
