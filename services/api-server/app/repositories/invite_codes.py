from asyncpg import Pool

from app.exceptions import DatabaseError, InviteCodeNotFound
from app.utils.logging import get_logger

logger = get_logger("repositories.invite_codes")


class InviteCodeRepository:
    def __init__(self, pool: Pool):
        self.pool = pool

    async def bulk_create(
        self, tokens: list[str], target_type: str, role: str | None, company_name: str | None
    ) -> list[dict]:
        query = """
            INSERT INTO mydb.invite_codes (token, target_type, role, company_name)
            SELECT unnest($1::text[]), $2, $3, $4
            RETURNING id, token AS invite_code, target_type, role, company_name,
                      is_used, created_at, used_at
        """
        try:
            rows = await self.pool.fetch(query, tokens, target_type, role, company_name)
            return [dict(row) for row in rows]
        except Exception as e:
            logger.error(f"Database error in invite_codes.bulk_create: {e}")
            raise DatabaseError("Ошибка базы данных при создании инвайт-кодов")

    async def get_by_token(self, token: str) -> dict | None:
        query = """
            SELECT id, token AS invite_code, target_type, role, company_name,
                   is_used, created_at, used_at
            FROM mydb.invite_codes
            WHERE token = $1
        """
        row = await self.pool.fetchrow(query, token)
        return dict(row) if row else None

    async def mark_used(self, token: str) -> None:
        query = """
            UPDATE mydb.invite_codes
            SET is_used = true, used_at = NOW()
            WHERE token = $1
            RETURNING id
        """
        result = await self.pool.fetchval(query, token)
        if result is None:
            raise InviteCodeNotFound(f"Инвайт-код '{token}' не найден")

    async def delete(self, code_id: int) -> bool:
        query = "DELETE FROM mydb.invite_codes WHERE id = $1 RETURNING id"
        result = await self.pool.fetchval(query, code_id)
        return result is not None

    async def list_all(self) -> list[dict]:
        query = """
            SELECT id, token AS invite_code, target_type, role, company_name,
                   is_used, created_at, used_at
            FROM mydb.invite_codes
            ORDER BY created_at DESC
        """
        rows = await self.pool.fetch(query)
        return [dict(row) for row in rows]
