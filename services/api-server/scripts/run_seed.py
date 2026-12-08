"""
Запускает seed_test_data.sql через asyncpg.
Использует настройки из app.config.settings.

Запуск:
    uv run scripts/run_seed.py
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import asyncpg

from app.config import settings

SEED_FILE = os.path.join(os.path.dirname(__file__), "seed_test_data.sql")


async def main():
    sql = open(SEED_FILE, encoding="utf-8").read()

    conn = await asyncpg.connect(
        user=settings.DB_USER,
        password=settings.DB_PASSWORD,
        database=settings.DB_NAME,
        host=settings.DB_HOST,
        port=settings.DB_PORT,
    )
    try:
        await conn.execute(sql)
        print("✅  Тестовые данные успешно добавлены.")
    except Exception as e:
        print(f"❌  Ошибка: {e}")
        raise
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
