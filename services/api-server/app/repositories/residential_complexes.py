import asyncpg

_COLUMNS = "id, city_id, name, is_active, created_at, updated_at"


class ResidentialComplexRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def list_by_city(self, city_id: int, include_inactive: bool = False) -> list[dict]:
        rows = await self.pool.fetch(
            f"""
            SELECT {_COLUMNS}
            FROM mydb.residential_complexes
            WHERE city_id = $1 AND ($2 OR is_active)
            ORDER BY lower(name)
            """,
            city_id,
            include_inactive,
        )
        return [dict(r) for r in rows]

    async def get(self, rc_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            f"SELECT {_COLUMNS} FROM mydb.residential_complexes WHERE id = $1", rc_id
        )
        return dict(row) if row else None

    async def city_exists(self, city_id: int) -> bool:
        return bool(await self.pool.fetchval("SELECT 1 FROM mydb.cities WHERE id = $1", city_id))

    async def count_projects(self, rc_id: int) -> int:
        return await self.pool.fetchval(
            """
            SELECT count(*) FROM mydb.projects
            WHERE residential_complex_id = $1 AND deleted_at IS NULL
            """,
            rc_id,
        )

    async def create(self, city_id: int, name: str) -> dict:
        row = await self.pool.fetchrow(
            f"""
            INSERT INTO mydb.residential_complexes (city_id, name)
            VALUES ($1, $2)
            RETURNING {_COLUMNS}
            """,
            city_id,
            name,
        )
        return dict(row)

    async def update(self, rc_id: int, fields: dict) -> dict | None:
        set_parts = [f"{key} = ${i + 2}" for i, key in enumerate(fields)]
        set_parts.append("updated_at = now()")
        row = await self.pool.fetchrow(
            f"""
            UPDATE mydb.residential_complexes
            SET {', '.join(set_parts)}
            WHERE id = $1
            RETURNING {_COLUMNS}
            """,
            rc_id,
            *fields.values(),
        )
        return dict(row) if row else None
