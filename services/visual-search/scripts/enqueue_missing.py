"""Разовый producer очереди эмбеддингов: фото без актуального вектора -> Redis Stream.

Обслуживает холодный старт, смену модели, recovery. Идемпотентно (consumer перезапишет
тем же вектором). Запускать в контейнере visual-search — роль visual_search имеет ровно
нужные гранты (SELECT product_images.id/embedding_model/product_id, products.company_id):

  docker exec visual-search python -m scripts.enqueue_missing [--company-id N]

IS DISTINCT FROM $current_model ловит и NULL (холодный старт), и старую модель (миграция).
--company-id — опциональный фильтр (напр. конец импорта конкретной компании).
"""
import argparse
import asyncio

import asyncpg
import redis.asyncio as aioredis

from app.config import DB_DSN, REDIS_URL, EMBED_STREAM, EMBEDDING_MODEL
from app.logging import get_logger

logger = get_logger("enqueue_missing")

SQL = """
    SELECT pi.id
      FROM mydb.product_images pi
      JOIN mydb.products p ON p.id = pi.product_id
     WHERE pi.embedding_model IS DISTINCT FROM $1
       AND ($2::int IS NULL OR p.company_id = $2)
"""


async def main() -> None:
    ap = argparse.ArgumentParser(description="Enqueue product images missing an embedding.")
    ap.add_argument("--company-id", type=int, default=None)
    args = ap.parse_args()

    conn = await asyncpg.connect(DB_DSN)
    try:
        rows = await conn.fetch(SQL, EMBEDDING_MODEL, args.company_id)
    finally:
        await conn.close()

    r = aioredis.from_url(REDIS_URL, decode_responses=True)
    try:
        for row in rows:
            await r.xadd(EMBED_STREAM, {"image_id": str(row["id"])})
    finally:
        await r.aclose()

    logger.info(
        f"enqueued {len(rows)} jobs "
        f"(model={EMBEDDING_MODEL}, company={args.company_id}, stream={EMBED_STREAM})"
    )


if __name__ == "__main__":
    asyncio.run(main())
