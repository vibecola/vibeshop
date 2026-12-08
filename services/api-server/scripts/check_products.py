#!/usr/bin/env python3
"""Проверяет соответствие товаров в БД с фото в папке."""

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
        # Проверяем есть ли товары с ID из папки
        result = await conn.fetch("""
            SELECT id, group_id, name FROM mydb.products
            WHERE id IN (99046302, 99046303, 99046304, 99046305)
            LIMIT 5;
        """)

        if result:
            print("Товары найдены в БД:")
            for row in result:
                print(f"  ID {row['id']}: group_id={row['group_id']}, name={row['name']}")
        else:
            print("❌ Товары с этими ID не найдены в БД")

        # Проверяем, есть ли вообще группа 99046294
        group = await conn.fetchrow("""
            SELECT id, category_id, company_id FROM mydb.productgroup
            WHERE id = 99046294;
        """)

        if group:
            print(f"\n✅ Группа 99046294 найдена:")
            print(f"   category_id: {group['category_id']}")
            print(f"   company_id: {group['company_id']}")

            # Проверяем, есть ли товары в этой группе
            count = await conn.fetchval("""
                SELECT COUNT(*) FROM mydb.products
                WHERE group_id = 99046294;
            """)
            print(f"   товаров в группе: {count}")
        else:
            print(f"\n❌ Группа 99046294 не найдена в БД")

        # Показываем всего групп и товаров
        total_groups = await conn.fetchval("SELECT COUNT(*) FROM mydb.productgroup;")
        total_products = await conn.fetchval("SELECT COUNT(*) FROM mydb.products;")

        print(f"\n📊 Всего в БД:")
        print(f"   Групп: {total_groups}")
        print(f"   Товаров: {total_products}")

    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
