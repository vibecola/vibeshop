import os
import sys
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ["JWT_SECRET_KEY"] = "test_jwt_secret_key_for_testing_only_32chars"
os.environ["ADMIN_TOKEN"] = "test_admin_token_for_testing"

from app.database import get_db_pool
from app.exceptions import CategoryNotFound, ProductNotFound
from app.main import app
from app.models import UserType
from app.redis import get_redis
from app.utils import security

mock_pool = AsyncMock()
mock_redis = AsyncMock()

EMPTY_OVERVIEW = {
    "category": None, "total_products": 0, "rated_products": 0,
    "quality": {"average": None, "gaps": {
        "no_description": 0, "few_images": 0, "no_attributes": 0, "no_brand": 0, "no_price": 0}},
    "attention_30d": {"impressions": 0, "views": 0, "cart": 0},
    "companies": [],
}


async def mock_admin_user_optional():
    return {"id": 1, "username": "admin", "user_type": UserType.ADMIN}


async def mock_company_user_optional():
    return {"id": 2, "username": "company", "user_type": UserType.COMPANY}


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)):
        with patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)):
            with TestClient(app) as c:
                yield c
    app.dependency_overrides.clear()


@patch("app.services.catalog_overview.CatalogOverviewService.overview", new_callable=AsyncMock)
def test_overview_whole_catalog_for_admin(mock_overview, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_overview.return_value = EMPTY_OVERVIEW

    response = client.get("/api/admin/catalog/overview")

    assert response.status_code == 200
    assert response.json()["quality"]["average"] is None
    mock_overview.assert_awaited_once_with(None)


@patch("app.services.catalog_overview.CatalogOverviewService.overview", new_callable=AsyncMock)
def test_overview_passes_category(mock_overview, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_overview.return_value = {**EMPTY_OVERVIEW, "category": {"id": 7, "name": "Ламинат", "path": "Полы → Ламинат"}}

    response = client.get("/api/admin/catalog/overview?category_id=7")

    assert response.status_code == 200
    assert response.json()["category"]["path"] == "Полы → Ламинат"
    mock_overview.assert_awaited_once_with(7)


@patch("app.services.catalog_overview.CatalogOverviewService.overview", new_callable=AsyncMock)
def test_overview_unknown_category_is_404(mock_overview, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_overview.side_effect = CategoryNotFound("Категория не найдена")

    assert client.get("/api/admin/catalog/overview?category_id=999").status_code == 404


def test_overview_forbidden_for_company(client):
    app.dependency_overrides[security.get_current_user_optional] = mock_company_user_optional
    assert client.get("/api/admin/catalog/overview").status_code == 403


_CURRENT = {
    "score": 17.0, "version": 2,
    "breakdown": [{"key": "images", "points": 12.0, "max": 30.0}],
    "facts": {
        "image_count": 1, "attribute_count": 0, "has_brand": False, "has_price": True,
        "text_source": "description", "description_len": 0, "about_len": 0,
        "equipment_len": 0, "warranty_len": 0, "extra_info_len": 0,
    },
}


@patch("app.services.catalog_overview.CatalogOverviewService.product_quality", new_callable=AsyncMock)
def test_product_quality_for_admin(mock_quality, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_quality.return_value = {
        "score": None, "updated_at": None, "version": None, "breakdown": [],
        "category": {"id": 7, "name": "Ламинат", "average": None, "rated_products": 0},
        "current": _CURRENT,
    }

    response = client.get("/api/admin/products/42/quality")

    assert response.status_code == 200
    assert response.json()["score"] is None
    assert response.json()["current"]["facts"]["text_source"] == "description"
    mock_quality.assert_awaited_once_with(42)


@patch("app.services.catalog_overview.CatalogOverviewService.product_quality", new_callable=AsyncMock)
def test_product_quality_without_category_is_200(mock_quality, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_quality.return_value = {
        "score": None, "updated_at": None, "version": None, "breakdown": [], "category": None,
        "current": _CURRENT,
    }

    response = client.get("/api/admin/products/42/quality")

    assert response.status_code == 200
    assert response.json()["category"] is None


@patch("app.services.catalog_overview.CatalogOverviewService.product_quality", new_callable=AsyncMock)
def test_product_quality_unknown_product_is_404(mock_quality, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_quality.side_effect = ProductNotFound("Товар не найден")

    assert client.get("/api/admin/products/999/quality").status_code == 404


def test_product_quality_forbidden_for_company(client):
    app.dependency_overrides[security.get_current_user_optional] = mock_company_user_optional
    assert client.get("/api/admin/products/42/quality").status_code == 403
