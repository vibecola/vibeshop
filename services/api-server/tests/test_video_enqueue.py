"""Контракт постановки job'а на транскодирование видео в Redis Stream.

По образцу tests/test_products_embedding_enqueue.py (visual-search) — здесь
только контракт XADD, сам стрим читает воркер вне этого репо.
"""
import pytest
from unittest.mock import AsyncMock, patch

from app import video_enqueue
from app.video_enqueue import VIDEO_TRANSCODE_STREAM


@pytest.mark.asyncio
async def test_enqueue_transcode_job_xadd_contract():
    fake = AsyncMock()
    with patch.object(video_enqueue, "_client", return_value=fake):
        await video_enqueue.enqueue_transcode_job(7, "https://s3/video-posts/7/original.mp4")
    fake.xadd.assert_awaited_once_with(
        VIDEO_TRANSCODE_STREAM,
        {"video_post_id": "7", "source_url": "https://s3/video-posts/7/original.mp4"},
    )


@pytest.mark.asyncio
async def test_enqueue_transcode_job_swallows_redis_errors():
    """Graceful-degrade: SafeRedis.xadd вернёт None при ошибке, исключение не летит наверх."""
    fake = AsyncMock()
    fake.xadd = AsyncMock(return_value=None)
    with patch.object(video_enqueue, "_client", return_value=fake):
        result = await video_enqueue.enqueue_transcode_job(7, "https://s3/x.mp4")
    assert result is None
