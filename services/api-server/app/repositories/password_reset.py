import uuid

from asyncpg import Pool

from app.utils.logging import get_logger

logger = get_logger("repositories.password_reset")


class PasswordResetRepository:
    def __init__(self, pool: Pool):
        self.pool = pool

    async def create_token(self, user_id: int) -> dict:
        """Создаёт новый токен для пользователя. Возвращает row с token и expires_at."""
        row = await self.pool.fetchrow(
            """
            INSERT INTO mydb.password_reset_tokens (user_id)
            VALUES ($1)
            RETURNING token, user_id, created_at, expires_at, is_used
            """,
            user_id,
        )
        return dict(row)

    async def get_by_token(self, token: str) -> dict | None:
        """Находит токен по UUID-строке. Возвращает None если не найден."""
        row = await self.pool.fetchrow(
            """
            SELECT id, token, user_id, created_at, expires_at, used_at, is_used
            FROM mydb.password_reset_tokens
            WHERE token = $1
            """,
            uuid.UUID(token),
        )
        return dict(row) if row else None

    async def delete_pending_tokens_for_user(self, user_id: int) -> None:
        """Удаляет все неиспользованные и не истёкшие токены пользователя."""
        await self.pool.execute(
            """
            DELETE FROM mydb.password_reset_tokens
            WHERE user_id = $1
              AND is_used = FALSE
              AND expires_at > NOW()
            """,
            user_id,
        )

    async def get_pending_token_for_user(self, user_id: int) -> dict | None:
        """Возвращает неиспользованный и не истёкший токен для пользователя, или None."""
        row = await self.pool.fetchrow(
            """
            SELECT id, token, user_id, created_at, expires_at, is_used
            FROM mydb.password_reset_tokens
            WHERE user_id = $1
              AND is_used = FALSE
              AND expires_at > NOW()
            ORDER BY created_at DESC
            LIMIT 1
            """,
            user_id,
        )
        return dict(row) if row else None

    async def mark_used(self, token_id: int) -> None:
        """Помечает токен как использованный."""
        await self.pool.execute(
            """
            UPDATE mydb.password_reset_tokens
            SET is_used = TRUE, used_at = NOW()
            WHERE id = $1
            """,
            token_id,
        )
