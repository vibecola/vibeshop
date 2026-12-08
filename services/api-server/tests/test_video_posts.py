"""Тесты эндпоинтов видео-постов. Mock-и на уровне VideoPostService."""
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
from app.utils import security
from app.utils.short_code import encode_id

mock_pool = MagicMock()
mock_pool.close = AsyncMock()
mock_redis = AsyncMock()
mock_redis.get = AsyncMock(return_value=None)


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[security.get_current_user] = lambda: {
        "id": 42, "user_type": "specialist",
    }
    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)):
        with patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)):
            with TestClient(app) as c:
                yield c
    app.dependency_overrides.clear()


def test_init_upload_returns_presigned_post(client):
    with patch(
        "app.routers.video_posts.VideoPostService.init_upload",
        AsyncMock(return_value={
            "video_post_id": 1,
            "upload_url": "https://s3",
            "upload_fields": {"key": "video-posts/1/original.mp4"},
        }),
    ):
        response = client.post(
            "/api/video-posts/me/init",
            json={"content_type": "video/mp4", "title": "Ремонт"},
        )
    assert response.status_code == 201
    assert response.json()["video_post_id"] == 1


def test_confirm_upload_returns_queued(client):
    with patch(
        "app.routers.video_posts.VideoPostService.confirm_upload",
        AsyncMock(return_value={"id": 1, "author_type": "specialist", "author_id": 5,
                                 "title": "Ремонт", "description": None, "status": "queued",
                                 "is_verified": False, "is_active": True,
                                 "duration_seconds": None, "poster_url": None,
                                 "hls_master_url": None, "error_message": None,
                                 "progress_percent": None,
                                 "created_at": "2026-07-31T00:00:00+00:00",
                                 "updated_at": "2026-07-31T00:00:00+00:00"}),
    ):
        response = client.post("/api/video-posts/me/1/confirm")
    assert response.status_code == 200
    assert response.json()["status"] == "queued"


def test_admin_verify_requires_admin(client):
    response = client.patch("/api/video-posts/1/verify", json={"is_verified": True})
    assert response.status_code == 403


def test_transfer_requires_admin(client):
    response = client.post(
        "/api/video-posts/1/transfer", json={"author_type": "company", "author_id": 3},
    )
    assert response.status_code == 403


def test_admin_update_requires_admin(client):
    """Правка чужой карточки — админский путь. Специалисту сюда нельзя даже к
    своему ролику: у него для этого PATCH /me/{id}."""
    response = client.patch("/api/video-posts/1", json={"title": "Другое название"})
    assert response.status_code == 403


def test_admin_delete_requires_admin(client):
    response = client.delete("/api/video-posts/1")
    assert response.status_code == 403


def test_admin_update_ignores_is_active():
    """is_active — тумблер автора: модератор им не распоряжается, у него есть
    is_verified. Лишнее поле не должно уехать в UPDATE."""
    from app.models.video_posts import VideoPostAdminUpdate

    data = VideoPostAdminUpdate(title="Заголовок", is_active=False)
    assert not hasattr(data, "is_active")


def test_admin_paths_do_not_shadow_me_paths(client):
    """`me` — литерал, а не video_post_id: PATCH /me/{id} обязан остаться за
    авторской ручкой, иначе FastAPI попытается привести "me" к int."""
    with patch(
        "app.routers.video_posts.VideoPostService.update_my_video",
        AsyncMock(return_value={
            "id": 1, "author_type": "specialist", "author_id": 5, "title": "Новое",
            "description": None, "status": "ready", "is_verified": False,
            "is_active": True, "duration_seconds": 10, "poster_url": None,
            "error_message": None, "progress_percent": None,
            "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-01T00:00:00Z",
        }),
    ):
        response = client.patch("/api/video-posts/me/1", json={"title": "Новое"})
    assert response.status_code == 200


def test_transfer_rejects_unknown_author_type():
    """Получатель — только специалист или компания. Передавать ролик роли
    admin нечего: он и так админский."""
    from pydantic import ValidationError as PydanticValidationError

    from app.models.video_posts import VideoPostTransferRequest

    with pytest.raises(PydanticValidationError):
        VideoPostTransferRequest(author_type="admin", author_id=1)


_MASTER_URL = "https://storage.yandexcloud.net/b/video-posts/1/hls/master.m3u8"


def test_playlist_redirects_by_numeric_id(client):
    with patch(
        "app.routers.video_posts.VideoPostService.get_playlist_url",
        AsyncMock(return_value=_MASTER_URL),
    ):
        response = client.get("/api/video-posts/1/playlist", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == _MASTER_URL
    assert response.headers["cache-control"] == "no-store"


def test_playlist_accepts_share_code(client):
    """Ссылка erablaga.ru/v/{code} должна играть без отдельного резолва кода:
    приложение открывает диплинк и сразу отдаёт этот путь плееру."""
    code = encode_id(1)
    with patch(
        "app.routers.video_posts.VideoPostService.get_playlist_url",
        AsyncMock(return_value=_MASTER_URL),
    ) as mocked:
        response = client.get(f"/api/video-posts/{code}/playlist", follow_redirects=False)
    assert response.status_code == 307
    # Код обязан раскодироваться именно в исходный id, иначе ссылка играла бы
    # чужое видео — молча и без единой ошибки.
    assert mocked.await_args.args[0] == 1


def test_playlist_rejects_garbage_ref(client):
    """Мусор вместо id — 404, а не 500 на попытке подставить его в запрос."""
    response = client.get("/api/video-posts/not-a-code/playlist", follow_redirects=False)
    assert response.status_code == 404
