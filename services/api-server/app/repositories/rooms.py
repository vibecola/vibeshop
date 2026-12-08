
import asyncpg

from app.exceptions import AlreadyExistsError
from app.models import RoomCreate, RoomUpdate


class RoomRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def create(self, room: RoomCreate) -> dict:
        query = """
            INSERT INTO mydb.rooms (name, sort_order, image_url)
            VALUES ($1, $2, $3)
            RETURNING *
        """
        try:
            row = await self.pool.fetchrow(query, room.name, room.sort_order, None)
            return dict(row)
        except asyncpg.UniqueViolationError:
            raise AlreadyExistsError(f"Комната '{room.name}' уже существует")

    async def get_all(self) -> list[dict]:
        query = "SELECT * FROM mydb.rooms ORDER BY sort_order, id"
        rows = await self.pool.fetch(query)
        return [dict(row) for row in rows]

    async def get_all_with_categories(self) -> list[dict]:
        query = """
            SELECT
                r.id, r.name, r.sort_order, r.image_url, r.thumbnail_url,
                COALESCE(
                    json_agg(
                        json_build_object(
                            'id', c.id,
                            'name', c.name,
                            'parent_id', c.parent_id,
                            'sort_order', c.sort_order,
                            'icon', c.icon
                        ) ORDER BY rc.sort_order, c.name
                    ) FILTER (WHERE c.id IS NOT NULL),
                    '[]'::json
                ) AS categories
            FROM mydb.rooms r
            LEFT JOIN mydb.room_categories rc ON r.id = rc.room_id
            LEFT JOIN mydb.categories c ON c.id = rc.category_id
            GROUP BY r.id
            ORDER BY r.sort_order, r.id
        """
        rows = await self.pool.fetch(query)
        result = []
        for row in rows:
            d = dict(row)
            cats = d.get("categories")
            if isinstance(cats, str):
                import json as _json
                d["categories"] = _json.loads(cats)
            elif cats is None:
                d["categories"] = []
            result.append(d)
        return result

    async def get_by_id(self, room_id: int) -> dict | None:
        query = "SELECT * FROM mydb.rooms WHERE id = $1"
        row = await self.pool.fetchrow(query, room_id)
        if not row:
            return None
        
        room_dict = dict(row)
        room_dict['categories'] = await self.get_room_categories(room_id)
        return room_dict

    async def update(self, room_id: int, room: RoomUpdate) -> dict | None:
        query = """
            UPDATE mydb.rooms
            SET name = COALESCE($1, name),
                sort_order = COALESCE($2, sort_order)
            WHERE id = $3
            RETURNING *
        """
        try:
            row = await self.pool.fetchrow(query, room.name, room.sort_order, room_id)
            if not row:
                return None
            
            room_dict = dict(row)
            room_dict['categories'] = await self.get_room_categories(room_id)
            return room_dict
        except asyncpg.UniqueViolationError:
            raise AlreadyExistsError(f"Комната '{room.name}' уже существует")

    async def delete(self, room_id: int) -> bool:
        query = "DELETE FROM mydb.rooms WHERE id = $1"
        result = await self.pool.execute(query, room_id)
        return result != "DELETE 0"

    async def reorder(self, items: list[dict]) -> None:
        """Обновить sort_order для списка комнат одной транзакцией."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                for item in items:
                    await conn.execute(
                        "UPDATE mydb.rooms SET sort_order = $1 WHERE id = $2",
                        item["sort_order"], item["id"],
                    )

    async def set_image_url(self, room_id: int, image_url: str | None, thumbnail_url: str | None = None) -> bool:
        """Установить или сбросить image_url и thumbnail_url комнаты."""
        query = "UPDATE mydb.rooms SET image_url = $2, thumbnail_url = $3 WHERE id = $1 RETURNING id"
        row = await self.pool.fetchrow(query, room_id, image_url, thumbnail_url)
        return row is not None

    async def add_category(self, room_id: int, category_id: int):
        # Новая категория встаёт в конец списка комнаты, не сбивая заданный приоритет
        query = """
            INSERT INTO mydb.room_categories (room_id, category_id, sort_order)
            SELECT $1, $2, COALESCE(
                (SELECT MAX(sort_order) FROM mydb.room_categories WHERE room_id = $1), 0
            ) + 1
            ON CONFLICT DO NOTHING
        """
        try:
            await self.pool.execute(query, room_id, category_id)
        except asyncpg.ForeignKeyViolationError:
            pass

    async def find_blocked_by_ancestor(self, room_id: int, category_ids: list[int]) -> list[dict]:
        """Вернуть категории из списка, у которых есть предок уже добавленный в комнату.

        Результат: [{"category_id": X, "ancestor_name": "..."}]
        """
        query = """
            WITH RECURSIVE ancestors AS (
                SELECT id AS orig_id, id, parent_id
                FROM mydb.categories
                WHERE id = ANY($1::int[])

                UNION ALL

                SELECT a.orig_id, c.id, c.parent_id
                FROM mydb.categories c
                JOIN ancestors a ON c.id = a.parent_id
            )
            SELECT DISTINCT a.orig_id AS category_id, cat.name AS ancestor_name
            FROM ancestors a
            JOIN mydb.room_categories rc ON rc.category_id = a.id
            JOIN mydb.categories cat ON cat.id = a.id
            WHERE rc.room_id = $2
              AND a.id != a.orig_id
        """
        rows = await self.pool.fetch(query, category_ids, room_id)
        return [dict(r) for r in rows]

    async def add_categories_batch(self, room_id: int, category_ids: list[int]) -> None:
        query = """
            WITH base AS (
                SELECT COALESCE(MAX(sort_order), 0) AS max_sort
                FROM mydb.room_categories
                WHERE room_id = $1
            )
            INSERT INTO mydb.room_categories (room_id, category_id, sort_order)
            SELECT $1, item.category_id, base.max_sort + item.ord
            FROM unnest($2::int[]) WITH ORDINALITY AS item(category_id, ord), base
            ON CONFLICT DO NOTHING
        """
        await self.pool.execute(query, room_id, category_ids)

    async def remove_category(self, room_id: int, category_id: int):
        query = "DELETE FROM mydb.room_categories WHERE room_id = $1 AND category_id = $2"
        await self.pool.execute(query, room_id, category_id)

    async def remove_categories_batch(self, room_id: int, category_ids: list[int]) -> None:
        query = "DELETE FROM mydb.room_categories WHERE room_id = $1 AND category_id = ANY($2::int[])"
        await self.pool.execute(query, room_id, category_ids)

    async def set_categories(self, room_id: int, category_ids: list[int]) -> None:
        """Атомарно заменить все категории комнаты на переданный список.

        Порядок элементов списка задаёт приоритет выдачи внутри комнаты.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "DELETE FROM mydb.room_categories WHERE room_id = $1", room_id
                )
                if category_ids:
                    await conn.execute(
                        """
                        INSERT INTO mydb.room_categories (room_id, category_id, sort_order)
                        SELECT $1, item.category_id, item.ord
                        FROM unnest($2::int[]) WITH ORDINALITY AS item(category_id, ord)
                        ON CONFLICT DO NOTHING
                        """,
                        room_id, category_ids,
                    )

    async def reorder_categories(self, room_id: int, items: list[dict]) -> None:
        """Обновить sort_order категорий внутри комнаты одной транзакцией."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                for item in items:
                    await conn.execute(
                        """
                        UPDATE mydb.room_categories
                        SET sort_order = $1
                        WHERE room_id = $2 AND category_id = $3
                        """,
                        item["sort_order"], room_id, item["category_id"],
                    )

    async def get_room_category_ids(self, room_id: int) -> list[int]:
        """Получить все category_id, связанные с комнатой (в порядке приоритета)."""
        query = """
            SELECT rc.category_id
            FROM mydb.room_categories rc
            LEFT JOIN mydb.categories c ON c.id = rc.category_id
            WHERE rc.room_id = $1
            ORDER BY rc.sort_order, c.name, rc.category_id
        """
        rows = await self.pool.fetch(query, room_id)
        return [r['category_id'] for r in rows]

    async def get_room_categories(self, room_id: int) -> list[dict]:
        query = """
            SELECT c.*
            FROM mydb.categories c
            JOIN mydb.room_categories rc ON c.id = rc.category_id
            WHERE rc.room_id = $1
            ORDER BY rc.sort_order, c.name
        """
        rows = await self.pool.fetch(query, room_id)
        # Нам нужно вернуть объекты, совместимые с CategoryResponse
        # CategoryResponse ожидает subcategories=None по умолчанию
        return [dict(row) for row in rows]
