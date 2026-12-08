import asyncpg


class PrivacyConsentRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def accepted_version(self, user_id: int) -> str | None:
        return await self.pool.fetchval(
            "SELECT privacy_accepted_version FROM mydb.users WHERE id = $1", user_id
        )

    async def accept(
        self, user_id: int, version: str, ip: str | None, user_agent: str | None
    ) -> None:
        """Записать принятие редакции: отметка у пользователя и строка журнала."""
        async with self.pool.acquire() as conn, conn.transaction():
            await conn.execute(
                """
                UPDATE mydb.users
                SET privacy_accepted_version = $2, privacy_accepted_at = now()
                WHERE id = $1
                """,
                user_id,
                version,
            )
            await conn.execute(
                """
                INSERT INTO mydb.user_privacy_consents (user_id, version, ip, user_agent)
                VALUES ($1, $2, $3::inet, $4)
                """,
                user_id,
                version,
                ip,
                user_agent,
            )
