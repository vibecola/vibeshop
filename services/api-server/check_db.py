import asyncio
import os
import sys

import asyncpg

sys.path.append(os.getcwd())
from app.config import settings


async def main():
    try:
        conn = await asyncpg.connect(
            user=settings.DB_USER,
            password=settings.DB_PASSWORD,
            database=settings.DB_NAME,
            host=settings.DB_HOST,
            port=settings.DB_PORT,
        )
        products = await conn.fetch("SELECT id, category_id FROM mydb.products WHERE category_id IS NULL")
        print(f"Products with NULL category_id: {len(products)}")
        for p in products:
            print(dict(p))
            
        # Check FK constraint?
        # Postres specific query to see constraints
        # ...
        
        await conn.close()
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    asyncio.run(main())
