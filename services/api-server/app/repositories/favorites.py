
import asyncpg

from app.utils.company_discount import apply_company_discount


class FavoritesRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def add(self, specialist_id: int, product_id: int) -> bool:
        """
        Добавить товар в избранное. Возвращает True если добавлен,
        False если уже существует (ON CONFLICT DO NOTHING).
        """
        query = """
            INSERT INTO mydb.specialist_favorites (specialist_id, product_id)
            VALUES ($1, $2)
            ON CONFLICT (specialist_id, product_id) DO NOTHING
            RETURNING id
        """
        async with self.pool.acquire() as conn:
            result = await conn.fetchval(query, specialist_id, product_id)
            return result is not None

    async def remove(self, specialist_id: int, product_id: int) -> bool:
        """
        Убрать товар из избранного. Возвращает True если удалён,
        False если не было в избранном.
        """
        query = """
            DELETE FROM mydb.specialist_favorites
            WHERE specialist_id = $1 AND product_id = $2
            RETURNING id
        """
        async with self.pool.acquire() as conn:
            result = await conn.fetchval(query, specialist_id, product_id)
            return result is not None

    async def list_favorites(
        self,
        specialist_id: int,
        limit: int = 20,
        offset: int = 0,
        search: str | None = None,
    ) -> tuple[list[dict], int]:
        """
        Список избранных товаров с пагинацией и опциональным поиском по названию.
        Возвращает (items, total).
        """
        conditions = [
            "sf.specialist_id = $1",
            "p.is_published = TRUE",
            "p.deleted_at IS NULL",
            "pg.is_active = TRUE",
            "pg.deleted_at IS NULL",
        ]
        params: list = [specialist_id]

        if search:
            params.append(f"%{search}%")
            conditions.append(f"p.name ILIKE ${len(params)}")

        where = " AND ".join(conditions)
        next_param = len(params) + 1

        query = f"""
            SELECT
                p.id,
                p.name,
                p.sku,
                p.price,
                p.old_price,
                p.discount_percent,
                p.unit,
                p.group_id AS product_group_id,
                sf.created_at AS added_at,
                (
                    SELECT pi.image_url
                    FROM mydb.product_images pi
                    WHERE pi.product_id = p.id
                    ORDER BY pi.sort_order
                    LIMIT 1
                ) AS thumbnail_url
            FROM mydb.specialist_favorites sf
            JOIN mydb.products p ON p.id = sf.product_id
            JOIN mydb.productgroup pg ON pg.id = p.group_id
            WHERE {where}
            ORDER BY sf.created_at DESC
            LIMIT ${next_param} OFFSET ${next_param + 1}
        """
        count_query = f"""
            SELECT COUNT(*)
            FROM mydb.specialist_favorites sf
            JOIN mydb.products p ON p.id = sf.product_id
            JOIN mydb.productgroup pg ON pg.id = p.group_id
            WHERE {where}
        """
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(query, *params, limit, offset)
            total = await conn.fetchval(count_query, *params)
            return [apply_company_discount(r) for r in rows], total

    async def is_favorited(self, specialist_id: int, product_id: int) -> bool:
        """Проверить, есть ли товар в избранном у специалиста."""
        query = """
            SELECT 1 FROM mydb.specialist_favorites
            WHERE specialist_id = $1 AND product_id = $2
        """
        async with self.pool.acquire() as conn:
            result = await conn.fetchval(query, specialist_id, product_id)
            return result is not None

    async def product_exists(self, product_id: int) -> bool:
        """Проверить, что активный товар существует."""
        query = """
            SELECT 1 FROM mydb.products p
            JOIN mydb.productgroup pg ON pg.id = p.group_id
            WHERE p.id = $1
              AND p.is_published = TRUE
              AND p.deleted_at IS NULL
              AND pg.is_active = TRUE
              AND pg.deleted_at IS NULL
        """
        async with self.pool.acquire() as conn:
            result = await conn.fetchval(query, product_id)
            return result is not None
