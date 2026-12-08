"""Tests for POST /internal/import/products/{product_id}/publish-if-ready."""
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
from app.config import settings  # noqa: E402  # см. комментарий выше
from app.models.products import ImportJobRef  # noqa: E402

ADMIN_TOKEN = settings.ADMIN_TOKEN
URL = "/internal/import/products/42/publish-if-ready"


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
    resp = client.post(URL, json={"company_id": 1, "publish_after_upload": True})
    assert resp.status_code == 403


@patch(
    "app.services.import_products.ProductImportService.publish_product_if_ready",
    new_callable=AsyncMock,
)
@patch("app.routers.internal.resync_company_products")
def test_endpoint_returns_publish_decision_without_resync_when_published(
    mock_resync, mock_publish, client
):
    mock_publish.return_value = {"product_id": 42, "published": True, "reasons": []}

    resp = client.post(
        URL,
        headers=_headers(),
        json={"company_id": 1, "publish_after_upload": True},
    )

    assert resp.status_code == 200
    assert resp.json() == {"product_id": 42, "published": True, "reasons": [], "changed": False}
    mock_publish.assert_awaited_once_with(1, 42, True, job=ImportJobRef(), new_product=False)
    mock_resync.assert_not_called()


@patch(
    "app.services.import_products.ProductImportService.publish_product_if_ready",
    new_callable=AsyncMock,
)
@patch("app.routers.internal.resync_company_products")
def test_endpoint_does_not_resync_when_not_published(mock_resync, mock_publish, client):
    mock_publish.return_value = {
        "product_id": 42,
        "published": False,
        "reasons": ["missing_images"],
    }

    resp = client.post(
        URL,
        headers=_headers(),
        json={"company_id": 1, "publish_after_upload": True},
    )

    assert resp.status_code == 200
    assert resp.json() == {
        "product_id": 42,
        "published": False,
        "reasons": ["missing_images"],
        "changed": False,
    }
    mock_publish.assert_awaited_once_with(1, 42, True, job=ImportJobRef(), new_product=False)
    mock_resync.assert_not_called()


@pytest.mark.asyncio
async def test_service_publishes_when_ready():
    from app.repositories.products import ProductRepository
    from app.services.import_products import ProductImportService

    repo = MagicMock(spec=ProductRepository)
    repo.pool = MagicMock()

    mock_conn = AsyncMock()
    mock_conn.transaction = MagicMock(
        return_value=AsyncMock(
            __aenter__=AsyncMock(return_value=None),
            __aexit__=AsyncMock(return_value=None),
        )
    )
    acquire_ctx = MagicMock()
    acquire_ctx.__aenter__ = AsyncMock(return_value=mock_conn)
    acquire_ctx.__aexit__ = AsyncMock(return_value=None)
    repo.pool.acquire = MagicMock(return_value=acquire_ctx)
    repo.get_publish_readiness = AsyncMock(return_value={
        "exists": True,
        "image_count": 1,
        "missing_axis_attrs": [],
        "price": 100,
        "company_id": 1,
        "group_deleted_at": None,
        "group_is_active": True,
    })
    repo.mark_product_published = AsyncMock()

    result = await ProductImportService(repo).publish_product_if_ready(1, 42, True)

    # Флаг включила эта публикация — документ товара в поиске поменялся.
    assert result == {"product_id": 42, "published": True, "reasons": [], "changed": True}
    repo.mark_product_published.assert_awaited_once_with(mock_conn, 42)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("readiness", "publish_after_upload", "expected_reason"),
    [
        (
            {
                "exists": False,
                "image_count": 0,
                "missing_axis_attrs": [],
                "price": None,
                "company_id": None,
                "group_deleted_at": None,
                "group_is_active": None,
            },
            True,
            "product_not_found",
        ),
        (
            {
                "exists": True,
                "image_count": 1,
                "missing_axis_attrs": [],
                "price": 100,
                "company_id": 1,
                "group_deleted_at": None,
                "group_is_active": True,
            },
            False,
            "publish_after_upload_false",
        ),
        (
            {
                "exists": True,
                "image_count": 1,
                "missing_axis_attrs": [],
                "price": None,
                "company_id": 1,
                "group_deleted_at": None,
                "group_is_active": True,
            },
            True,
            "missing_price",
        ),
        (
            {
                "exists": True,
                "image_count": 0,
                "missing_axis_attrs": [],
                "price": 100,
                "company_id": 1,
                "group_deleted_at": None,
                "group_is_active": True,
            },
            True,
            "missing_images",
        ),
        (
            {
                "exists": True,
                "image_count": 1,
                "missing_axis_attrs": [],
                "price": 100,
                "company_id": 2,
                "group_deleted_at": None,
                "group_is_active": True,
            },
            True,
            "wrong_company",
        ),
        (
            {
                "exists": True,
                "image_count": 1,
                "missing_axis_attrs": [],
                "price": 100,
                "company_id": 1,
                "group_deleted_at": "2026-04-28T00:00:00+00:00",
                "group_is_active": False,
            },
            True,
            "product_deleted",
        ),
    ],
)
async def test_service_does_not_publish_when_not_ready(
    readiness,
    publish_after_upload,
    expected_reason,
):
    from app.repositories.products import ProductRepository
    from app.services.import_products import ProductImportService

    repo = MagicMock(spec=ProductRepository)
    repo.pool = MagicMock()

    mock_conn = AsyncMock()
    mock_conn.transaction = MagicMock(
        return_value=AsyncMock(
            __aenter__=AsyncMock(return_value=None),
            __aexit__=AsyncMock(return_value=None),
        )
    )
    acquire_ctx = MagicMock()
    acquire_ctx.__aenter__ = AsyncMock(return_value=mock_conn)
    acquire_ctx.__aexit__ = AsyncMock(return_value=None)
    repo.pool.acquire = MagicMock(return_value=acquire_ctx)
    repo.get_publish_readiness = AsyncMock(return_value=readiness)
    repo.mark_product_published = AsyncMock()

    result = await ProductImportService(repo).publish_product_if_ready(
        1,
        42,
        publish_after_upload,
    )

    assert result["published"] is False
    assert expected_reason in result["reasons"]
    repo.mark_product_published.assert_not_awaited()
