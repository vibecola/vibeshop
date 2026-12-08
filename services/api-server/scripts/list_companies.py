#!/usr/bin/env python3
"""Показывает компании с количеством товаров."""

import asyncio
import asyncpg
from app.config import settings


async def main():
    pool = await asyncpg.create_pool(
        host=settings.DB_HOST,
        port=settings.DB_PORT,
        user=settings.DB_USER,
        password=settings.DB_PASSWORD,
        database=settings.DB_NAME,
        timeout=5,
    )

    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT c.id, c.name, COUNT(p.id) as product_count
            FROM mydb.companies c
            LEFT JOIN mydb.productgroup pg ON pg.company_id = c.id
            LEFT JOIN mydb.products p ON p.group_id = pg.id
            WHERE c.deleted_at IS NULL
            GROUP BY c.id, c.name
            ORDER BY c.id
            LIMIT 20
            """
        )
        print("Компании в системе:")
        for row in rows:
            print(f"  ID {row['id']}: {row['name']} - {row['product_count']} товаров")

    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
