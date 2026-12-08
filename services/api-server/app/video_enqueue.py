"""Постановка задачи на транскодирование видео в Redis Stream.

Хендофф с транскодер-воркером (ffmpeg, services/video-transcoder) — по
образцу app/embed_enqueue.py (visual-search): после confirm_upload кладём job в
стрим вместо HTTP-поллинга (`GET /internal/video-posts/next-queued`, FOR UPDATE
SKIP LOCKED). Поллинг означал впустую опрашиваемую БД, задержку на интервал
опроса и отсутствие возврата в работу задачи умершего воркера — стрим с
consumer group (реализация группы — на стороне воркера) закрывает всё это.

source_url кладём прямо в сообщение: воркер, как и catalog-importer, не имеет
доступа к Postgres и ходит в api-server только по HTTP — без этого поля ему
пришлось бы делать лишний запрос за ссылкой перед тем как начать качать файл.

Graceful-degrade: SafeRedis.xadd глушит ошибки Redis (вернёт None), поэтому
недоступность Redis не должна ронять confirm_upload. Потерянный при этом job
не требует ручного вмешательства, в отличие от visual-search с её
enqueue_missing: _video_post_transcode_reaper_loop (app/main.py) раз в минуту
выбирает записи, застрявшие в 'queued' дольше VIDEO_POST_QUEUED_TIMEOUT_SECONDS,
и кладёт их в стрим заново. Цена потери — задержка на этот таймаут, не потеря
видео.
"""
from __future__ import annotations

import redis.asyncio as aioredis

from app.config import settings
from app.redis import SafeRedis
from app.utils.logging import get_logger
from app.utils.sentry_tracing import trace_fields

VIDEO_TRANSCODE_STREAM = "video_posts:transcode_jobs"

logger = get_logger("video_enqueue")
_redis: SafeRedis | None = None


def _client() -> SafeRedis:
    global _redis
    if _redis is None:
        _redis = SafeRedis(
            aioredis.from_url(settings.REDIS_URL, decode_responses=True)
        )
    return _redis


async def enqueue_transcode_job(video_post_id: int, source_url: str) -> None:
    """Поставить видео в очередь на транскодирование. Ошибки Redis не пробрасываются."""
    await _client().xadd(
        VIDEO_TRANSCODE_STREAM,
        {"video_post_id": str(video_post_id), "source_url": source_url, **trace_fields()},
    )
