"""Проверить разбор без создания проекта/рассылки, БД только для чтения."""
import asyncio
import json

import asyncpg

from app.config import settings
from app.services.procurement_categorizer import review_positions

TEXT = (
    "Мебель и освещение. Мебель: кухонный гарнитур, барная стойка, шкафы хранения; "
    "кровати, прикроватные тумбы, шкафы.\n"
    "Освещение: люстры, бра, балки, встроенный свет."
)


async def main():
    conn = await asyncpg.connect(
        user=settings.DB_USER, password=settings.DB_PASSWORD, database=settings.DB_NAME,
        host=settings.DB_HOST, port=settings.DB_PORT,
    )
    try:
        async with conn.transaction(readonly=True):
            result = await review_positions(conn, [
                {"text": TEXT, "category_id": 6, "category_source": "designer"},
            ])
            print(json.dumps(result, ensure_ascii=True))
            assert len(result) > 1, "Смешанная позиция не разделена"
            known = {p["category_id"] for p in result if p["category_id"]}
            assert len(known) > 1, "Разные товары остались в одной категории"
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
