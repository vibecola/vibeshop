"""Постановка job'а на визуальный эмбеддинг фото в Redis Stream.

Событийная индексация: после attach фото товара кладём {image_id} в стрим, который
слушает сервис visual-search (см. services/visual-search/app/indexer.py). Имя стрима
общее с visual-search EMBED_STREAM — держать синхронным.

Graceful-degrade: SafeRedis.xadd глушит ошибки Redis (вернёт None), поэтому потерянный
job НЕ роняет загрузку фото. Потеря восстанавливается maintenance-скриптом
enqueue_missing (фильтр по embedding_model IS DISTINCT FROM). Мониторить отставание.
"""
from __future__ import annotations

import redis.asyncio as aioredis

from app.config import settings
from app.redis import SafeRedis
from app.utils.logging import get_logger

# Синхронно с visual-search app/config.py EMBED_STREAM.
EMBED_STREAM = "visual_search:embed_jobs"

logger = get_logger("embed_enqueue")
_redis: SafeRedis | None = None


def _client() -> SafeRedis:
    global _redis
    if _redis is None:
        _redis = SafeRedis(
            aioredis.from_url(settings.REDIS_URL, decode_responses=True)
        )
    return _redis


async def enqueue_embed_job(image_id: int) -> None:
    """Поставить фото в очередь на эмбеддинг. Ошибки Redis не пробрасываются."""
    await _client().xadd(EMBED_STREAM, {"image_id": str(image_id)})
