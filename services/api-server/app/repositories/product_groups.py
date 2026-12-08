
import asyncpg

from app.exceptions import ProductGroupExists
from app.models import (
    ProductGroupCreate,
    ProductGroupUpdate,
)
from app.utils.logging import get_logger

logger = get_logger("repositories.product_groups")


class ProductGroupRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    # ==================== Product Groups ====================

    # --- Create ---
    # --- Create ---
    async def create_product_group(self, product: ProductGroupCreate) -> asyncpg.Record:
        # Руками заведённая группа: категорию выбрал человек, импорт её не тронет.
        query = """
            INSERT INTO mydb.productGroup (category_id, is_active, company_id, category_source)
            VALUES ($1, $2, $3, 'manual')
            RETURNING *
        """
        try:
            return await self.pool.fetchrow(query, product.category_id, product.is_active, product.company_id)
        except asyncpg.UniqueViolationError:
            raise ProductGroupExists("Группа товаров с такими параметрами уже существует")

    # --- Read ---
    async def get_product_groups(
        self,
        company_id: int | None = None,
        category_id: int | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> list[asyncpg.Record]:
        if not category_id:
            query = "SELECT * FROM mydb.productGroup WHERE 1=1"
        else:
            # Recursive CTE to get category and all its children
            query = """
                WITH RECURSIVE category_tree AS (
                    SELECT id FROM mydb.categories WHERE id = $1
                    UNION ALL
                    SELECT c.id FROM mydb.categories c
                    JOIN category_tree ct ON c.parent_id = ct.id
                )
                SELECT * FROM mydb.productGroup 
                WHERE category_id IN (SELECT id FROM category_tree)
            """
        
        params = []
        idx = 1

        if category_id:
            # category_id is already used in the CTE query as $1
            params.append(category_id)
            idx += 1

        if company_id:
            query += f" AND company_id = ${idx}"
            params.append(company_id)
            idx += 1

        query += f" ORDER BY created_at DESC LIMIT ${idx} OFFSET ${idx+1}"
        params.extend([limit, offset])
        return await self.pool.fetch(query, *params)

    async def get_by_id(self, product_group_id: int) -> asyncpg.Record | None:
        query = "SELECT * FROM mydb.productGroup WHERE id = $1"
        return await self.pool.fetchrow(query, product_group_id)

    # --- Update ---
    async def update_product_group(self, product_group_id: int, product: ProductGroupUpdate) -> asyncpg.Record | None:
        fields = []
        values = []
        idx = 1

        model_dump = product.model_dump(exclude_unset=True)
        for key, value in model_dump.items():
            fields.append(f"{key} = ${idx}")
            values.append(value)
            idx += 1

        # Категорию сменил человек: импорт больше её не переписывает (миграция 170).
        if "category_id" in model_dump:
            fields.append("category_source = 'manual'")

        if not fields:
            return await self.get_by_id(product_group_id)

        values.append(product_group_id)
        query = f"UPDATE mydb.productGroup SET {', '.join(fields)}, updated_at = NOW() WHERE id = ${idx} RETURNING *"
        try:
            return await self.pool.fetchrow(query, *values)
        except asyncpg.UniqueViolationError:
            raise ProductGroupExists("Группа товаров с такими параметрами уже существует")

    # --- Delete ---
    async def delete_product_group(self, product_group_id: int):
        await self.pool.execute(
            """
            UPDATE mydb.productgroup
            SET deleted_at = NOW(), is_active = false, updated_at = NOW()
            WHERE id = $1 AND deleted_at IS NULL
            """,
            product_group_id,
        )

    async def restore_product_group(self, product_group_id: int) -> bool:
        result = await self.pool.execute(
            """
            UPDATE mydb.productgroup
            SET deleted_at = NULL, is_active = true, updated_at = NOW()
            WHERE id = $1 AND deleted_at IS NOT NULL
            """,
            product_group_id,
        )
        return result == "UPDATE 1"

    async def get_variation_attributes(self, group_id: int) -> list[asyncpg.Record]:
        return await self.pool.fetch(
            """
            SELECT pgva.attribute_id, a.name AS attribute_name
            FROM mydb.productgroup_variation_attributes pgva
            JOIN mydb.attributes a ON a.id = pgva.attribute_id
            WHERE pgva.productgroup_id = $1
            ORDER BY a.name
            """,
            group_id,
        )

    async def add_variation_attribute(self, group_id: int, attribute_id: int) -> None:
        try:
            await self.pool.execute(
                "INSERT INTO mydb.productgroup_variation_attributes (productgroup_id, attribute_id) VALUES ($1, $2)",
                group_id, attribute_id,
            )
        except asyncpg.UniqueViolationError:
            pass  # уже есть — идемпотентно

    async def set_variation_attributes(self, group_id: int, attribute_ids: list[int]) -> None:
        """Заменяет весь список осей атомарно."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "DELETE FROM mydb.productgroup_variation_attributes WHERE productgroup_id = $1",
                    group_id,
                )
                if attribute_ids:
                    await conn.executemany(
                        "INSERT INTO mydb.productgroup_variation_attributes (productgroup_id, attribute_id) "
                        "VALUES ($1, $2)",
                        [(group_id, attr_id) for attr_id in attribute_ids],
                    )

    async def remove_variation_attribute(self, group_id: int, attribute_id: int) -> bool:
        result = await self.pool.execute(
            "DELETE FROM mydb.productgroup_variation_attributes WHERE productgroup_id = $1 AND attribute_id = $2",
            group_id, attribute_id,
        )
        return result == "DELETE 1"


