"""Tests for GET /internal/import/companies/{company_id}/access"""
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token")

parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

mock_pool = MagicMock()
mock_pool.close = AsyncMock()


async def mock_connect_db():
    return mock_pool


with patch("app.database.connect_db", mock_connect_db):
    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis

mock_redis = MagicMock()
mock_redis.get = AsyncMock(return_value=None)
mock_redis.set = AsyncMock()

# Берём токен из settings, а не из os.environ: settings создаётся один раз
# при первом импорте app, а другие тестовые модули (test_attributes,
# test_products, test_product_groups) при импорте перезаписывают
# os.environ["ADMIN_TOKEN"]. Из-за этого в полном прогоне заголовок
# расходился с тем, что проверяет роутер, и все запросы падали в 403.
from app.config import settings

ADMIN_TOKEN = settings.ADMIN_TOKEN


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    with patch("app.main.connect_db", mock_connect_db):
        with TestClient(app) as c:
            yield c
    app.dependency_overrides.clear()


def _headers():
    return {"X-Admin-Token": ADMIN_TOKEN}


def test_no_token_returns_403(client):
    resp = client.get("/internal/import/companies/1/access")
    assert resp.status_code == 403


def test_wrong_token_returns_403(client):
    resp = client.get("/internal/import/companies/1/access", headers={"X-Admin-Token": "wrong"})
    assert resp.status_code == 403


def test_company_not_found_returns_404(client, import_company_state):
    import_company_state.return_value = "missing"
    resp = client.get("/internal/import/companies/999/access", headers=_headers())
    assert resp.status_code == 404


def test_company_with_deleted_account_is_denied(client, import_company_state):
    """Импортёр читает 404 как отказ компании в доступе (403 — как «не тот
    токен»). Через эту проверку идут ручная загрузка файла и кнопка
    «Синхронизировать», так что удалённый аккаунт не запустит ни то, ни другое."""
    import_company_state.return_value = "deleted"
    resp = client.get("/internal/import/companies/7/access", headers=_headers())
    assert resp.status_code == 404
    assert "удалён" in resp.json()["detail"]


@pytest.mark.parametrize(("path", "body"), [
    ("/internal/import/products/upsert-batch", {"company_id": 7, "mode": "apply", "products": [
        {"group_key": "G1", "sku": "SKU-001", "name": "Плитка", "category_id": 5, "price": "499.99"},
    ]}),
    ("/internal/import/products/images-batch", {"company_id": 7, "images": [
        {"product_id": 5, "image_urls": ["https://s3/x/a.jpg"], "publish": False},
    ]}),
    ("/internal/import/products/finalize", {"company_id": 7, "all_skus": ["SKU-001"], "delete_missing": True}),
    ("/internal/import/products/5/publish-if-ready", {"company_id": 7, "publish_after_upload": True}),
])
def test_import_of_deleted_account_is_refused(client, import_company_state, path, body):
    """Задача, уже шедшая в момент удаления, и просьба об остановке, не дошедшая
    до импортёра: импорт воскресил бы товары и вернул бы в бакет стёртые фото."""
    import_company_state.return_value = "deleted"

    resp = client.post(path, json=body, headers=_headers())

    assert resp.status_code == 409, resp.text
    assert "удалён" in resp.json()["detail"]


def test_company_found_returns_200(client):
    resp = client.get("/internal/import/companies/1/access", headers=_headers())
    assert resp.status_code == 200
    data = resp.json()
    assert data["allowed"] is True
    assert data["company_id"] == 1
