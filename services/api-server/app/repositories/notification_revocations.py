import asyncpg


class NotificationRevocationRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def claim(self) -> asyncpg.Record | None:
        return await self.pool.fetchrow(
            """
            WITH next_job AS (
                SELECT id
                FROM customer.notifications_revocations
                WHERE next_attempt_at <= NOW()
                ORDER BY next_attempt_at, id
                LIMIT 1
                FOR UPDATE SKIP LOCKED
            )
            UPDATE customer.notifications_revocations AS revocation
            SET attempts = attempts + 1, next_attempt_at = NOW() + INTERVAL '30 seconds'
            FROM next_job
            WHERE revocation.id = next_job.id
            RETURNING revocation.id, oauth_account_id, device_id, revoked_at, attempts
            """
        )

    async def finish(self, job_id: int, attempt: int) -> None:
        await self.pool.execute(
            "DELETE FROM customer.notifications_revocations WHERE id = $1 AND attempts = $2",
            job_id,
            attempt,
        )

    async def retry(self, job_id: int, attempt: int) -> None:
        delay = min(300, 2 ** min(attempt, 9))
        await self.pool.execute(
            """
            UPDATE customer.notifications_revocations
            SET next_attempt_at = NOW() + make_interval(secs => $3)
            WHERE id = $1 AND attempts = $2
            """,
            job_id,
            attempt,
            delay,
        )
