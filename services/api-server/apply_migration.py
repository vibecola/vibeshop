import asyncio
import os

import asyncpg


async def run_migration():
    conn = await asyncpg.connect(
        user=os.getenv("DB_USER", "buildshop_user"),
        password=os.getenv("DB_PASSWORD", "postgres"),
        database=os.getenv("DB_NAME", "buildshop_db"),
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=os.getenv("DB_PORT", "6432")
    )
    try:
        with open("c:/Users/Ruslan/Desktop/BuildShop/services/api-server/migrations/mediabucket_integration.sql", encoding="utf-8") as f:
            sql = f.read()
        
        await conn.execute(sql)
        print("Migration applied successfully.")
    except Exception as e:
        print(f"Failed to apply migration: {e}")
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(run_migration())
