"""Тесты internal-эндпоинтов хендоффа video_posts <-> транскодер-воркер."""
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.database import get_db_pool
from app.main import app
from app.redis import get_redis

mock_pool = MagicMock()
mock_pool.close = AsyncMock()
mock_redis = AsyncMock()
mock_redis.get = AsyncMock(return_value=None)


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)):
        with patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)):
            with TestClient(app) as c:
                yield c
    app.dependency_overrides.clear()


def test_start_requires_admin_token(client):
    response = client.post("/internal/video-posts/1/start")
    assert response.status_code == 403


def test_start_marks_processing(client):
    with patch(
        "app.routers.internal.VideoPostRepository.mark_processing",
        AsyncMock(return_value={"id": 1, "status": "processing"}),
    ) as mark_processing:
        response = client.post(
            "/internal/video-posts/1/start",
            headers={"X-Admin-Token": "test_admin_token_for_testing"},
        )
    assert response.status_code == 200
    assert response.json()["status"] == "processing"
    mark_processing.assert_awaited_once_with(1)


def test_start_returns_404_when_missing(client):
    with patch(
        "app.routers.internal.VideoPostRepository.mark_processing",
        AsyncMock(return_value=None),
    ), patch(
        "app.routers.internal.VideoPostRepository.get_by_id_raw",
        AsyncMock(return_value=None),
    ):
        response = client.post(
            "/internal/video-posts/999/start",
            headers={"X-Admin-Token": "test_admin_token_for_testing"},
        )
    assert response.status_code == 404


def test_start_returns_409_when_already_finished(client):
    """Дубль задачи не должен выглядеть как потерянная запись.

    mark_processing берёт только queued/processing, поэтому на уже готовом
    видео он вернёт None — но запись существует, и воркеру надо сказать
    «снимай сообщение», а не «записи нет».
    """
    with patch(
        "app.routers.internal.VideoPostRepository.mark_processing",
        AsyncMock(return_value=None),
    ), patch(
        "app.routers.internal.VideoPostRepository.get_by_id_raw",
        AsyncMock(return_value={"id": 1, "status": "ready"}),
    ):
        response = client.post(
            "/internal/video-posts/1/start",
            headers={"X-Admin-Token": "test_admin_token_for_testing"},
        )
    assert response.status_code == 409
    assert "ready" in response.json()["detail"]


def test_complete_marks_ready(client):
    with patch(
        "app.routers.internal.VideoPostRepository.mark_ready",
        AsyncMock(return_value={"id": 1, "status": "ready"}),
    ) as mark_ready:
        response = client.post(
            "/internal/video-posts/1/complete",
            headers={"X-Admin-Token": "test_admin_token_for_testing"},
            json={
                "duration_seconds": 120,
                "poster_url": "https://s3/video-posts/1/poster_640.webp",
                "hls_master_url": "https://s3/video-posts/1/hls/master.m3u8",
            },
        )
    assert response.status_code == 200
    mark_ready.assert_awaited_once()


def test_complete_requires_admin_token(client):
    response = client.post(
        "/internal/video-posts/1/complete",
        json={
            "duration_seconds": 120,
            "poster_url": "https://s3/video-posts/1/poster_640.webp",
            "hls_master_url": "https://s3/video-posts/1/hls/master.m3u8",
        },
    )
    assert response.status_code == 403


def test_complete_returns_404_when_missing(client):
    with patch(
        "app.routers.internal.VideoPostRepository.mark_ready",
        AsyncMock(return_value=None),
    ):
        response = client.post(
            "/internal/video-posts/999/complete",
            headers={"X-Admin-Token": "test_admin_token_for_testing"},
            json={
                "duration_seconds": 120,
                "poster_url": "https://s3/video-posts/1/poster_640.webp",
                "hls_master_url": "https://s3/video-posts/1/hls/master.m3u8",
            },
        )
    assert response.status_code == 404


def test_fail_marks_failed(client):
    with patch(
        "app.routers.internal.VideoPostRepository.mark_failed",
        AsyncMock(return_value={"id": 1, "status": "failed", "error_message": "ffmpeg exited 1"}),
    ) as mark_failed:
        response = client.post(
            "/internal/video-posts/1/fail",
            headers={"X-Admin-Token": "test_admin_token_for_testing"},
            json={"error_message": "ffmpeg exited 1"},
        )
    assert response.status_code == 200
    assert response.json()["status"] == "failed"
    mark_failed.assert_awaited_once_with(1, "ffmpeg exited 1")


def test_fail_requires_admin_token(client):
    response = client.post(
        "/internal/video-posts/1/fail",
        json={"error_message": "ffmpeg exited 1"},
    )
    assert response.status_code == 403


def test_fail_returns_404_when_missing(client):
    with patch(
        "app.routers.internal.VideoPostRepository.mark_failed",
        AsyncMock(return_value=None),
    ):
        response = client.post(
            "/internal/video-posts/999/fail",
            headers={"X-Admin-Token": "test_admin_token_for_testing"},
            json={"error_message": "ffmpeg exited 1"},
        )
    assert response.status_code == 404


def test_heartbeat_requires_admin_token(client):
    response = client.post("/internal/video-posts/1/heartbeat", json={})
    assert response.status_code == 403


def test_heartbeat_touches_progress(client):
    with patch(
        "app.routers.internal.VideoPostRepository.touch_heartbeat",
        AsyncMock(return_value={"id": 1, "status": "processing", "progress_percent": 40}),
    ) as touch_heartbeat:
        response = client.post(
            "/internal/video-posts/1/heartbeat",
            headers={"X-Admin-Token": "test_admin_token_for_testing"},
            json={"progress_percent": 40},
        )
    assert response.status_code == 200
    assert response.json()["progress_percent"] == 40
    touch_heartbeat.assert_awaited_once_with(1, 40)


def test_heartbeat_without_progress(client):
    with patch(
        "app.routers.internal.VideoPostRepository.touch_heartbeat",
        AsyncMock(return_value={"id": 1, "status": "processing", "progress_percent": None}),
    ) as touch_heartbeat:
        response = client.post(
            "/internal/video-posts/1/heartbeat",
            headers={"X-Admin-Token": "test_admin_token_for_testing"},
            json={},
        )
    assert response.status_code == 200
    touch_heartbeat.assert_awaited_once_with(1, None)


def test_heartbeat_returns_404_when_missing(client):
    with patch(
        "app.routers.internal.VideoPostRepository.touch_heartbeat",
        AsyncMock(return_value=None),
    ):
        response = client.post(
            "/internal/video-posts/999/heartbeat",
            headers={"X-Admin-Token": "test_admin_token_for_testing"},
            json={},
        )
    assert response.status_code == 404


def test_heartbeat_rejects_out_of_range_progress(client):
    response = client.post(
        "/internal/video-posts/1/heartbeat",
        headers={"X-Admin-Token": "test_admin_token_for_testing"},
        json={"progress_percent": 150},
    )
    assert response.status_code == 422
