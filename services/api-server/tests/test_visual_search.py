"""Роутер фото-поиска /api/visual/search.

Старый HTTP-прокси (эндпоинты /detect, /index, /health) удалён — фото-поиск
теперь работает через эмбеддинги и pgvector (см. app/routers/visual_search.py).
Логика сервиса и репозитория покрыта в test_visual_search_repo.py и
test_visual_search_threshold.py; здесь — контракт роутера.
"""
import os
from unittest.mock import AsyncMock, MagicMock

import pytest

os.environ.setdefault("JWT_SECRET_KEY", "test_secret_for_visual_search")

from fastapi.testclient import TestClient

from app.main import app
from app.redis import get_redis
from app.routers.visual_search import get_visual_search_service
from app.utils.hmac_auth import verify_hmac_signature


@pytest.fixture
def client():
    """TestClient без lifespan (не поднимаем БД/Redis) + мок сервиса."""
    service = MagicMock()
    service.search_by_photo = AsyncMock(return_value=[
        {
            "product_id": 1,
            "distance": 0.05,
            "image_url": "https://storage.yandexcloud.net/bucket/products/p1.jpg",
            "thumbnail_url": None,
        },
    ])
    app.dependency_overrides[get_visual_search_service] = lambda: service
    app.dependency_overrides[verify_hmac_signature] = lambda: None
    yield TestClient(app), service
    app.dependency_overrides.pop(get_visual_search_service, None)
    app.dependency_overrides.pop(verify_hmac_signature, None)
    app.dependency_overrides.pop(get_redis, None)


def test_search_similar_success(client):
    c, service = client
    files = {"file": ("test.jpg", b"fake-content", "image/jpeg")}

    response = c.post("/api/visual/search", files=files)

    assert response.status_code == 200
    body = response.json()
    assert body["results"][0]["product_id"] == 1
    assert body["results"][0]["distance"] == 0.05
    service.search_by_photo.assert_awaited_once()


def test_search_rejects_unsupported_content_type(client):
    c, service = client
    files = {"file": ("test.gif", b"fake-content", "image/gif")}

    response = c.post("/api/visual/search", files=files)

    assert response.status_code == 400
    service.search_by_photo.assert_not_awaited()


def test_search_rejects_partial_crop(client):
    c, service = client
    files = {"file": ("test.jpg", b"fake-content", "image/jpeg")}

    response = c.post(
        "/api/visual/search",
        files=files,
        data={"crop_x": "0.1", "crop_y": "0.1"},  # без crop_w/crop_h
    )

    assert response.status_code == 400
    service.search_by_photo.assert_not_awaited()


def test_search_requires_hmac_signature(client):
    c, service = client
    # Убираем заглушку HMAC — реальная проверка без подписи должна дать 401.
    # Redis мокаем: без lifespan в app.state его нет, а до nonce-проверки
    # запрос без заголовков всё равно не доходит.
    app.dependency_overrides.pop(verify_hmac_signature, None)
    app.dependency_overrides[get_redis] = lambda: AsyncMock()
    files = {"file": ("test.jpg", b"fake-content", "image/jpeg")}

    response = c.post("/api/visual/search", files=files)

    assert response.status_code == 401
    service.search_by_photo.assert_not_awaited()
