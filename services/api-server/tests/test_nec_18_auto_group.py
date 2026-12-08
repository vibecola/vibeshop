import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ['JWT_SECRET_KEY'] = 'test_key'

from app.database import get_db_pool
from app.main import app
from app.models import UserType
from app.utils import security

mock_pool = MagicMock()
mock_pool.close = AsyncMock()

async def mock_connect_db():
    return mock_pool

@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    with patch("app.main.connect_db", mock_connect_db):
        with TestClient(app) as c:
            yield c
    app.dependency_overrides.clear()

async def mock_company_user():
    return {"id": 2, "username": "company", "user_type": UserType.COMPANY}

@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.create", new_callable=AsyncMock)
@patch("app.repositories.product_groups.ProductGroupRepository.create_product_group", new_callable=AsyncMock)
@patch("app.repositories.categories.CategoryRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_user_id", new_callable=AsyncMock)
def test_create_product_auto_group_success(
    mock_get_company, mock_cat_get_by_id, mock_create_group, mock_create_product,
    mock_get_by_id, mock_images, mock_attrs, mock_siblings, client
):
    """Test creating product without group_id but with category_id"""
    app.dependency_overrides[security.get_current_user] = mock_company_user

    mock_get_company.return_value = {"id": 10, "user_id": 2}
    mock_cat_get_by_id.return_value = {"id": 5, "name": "Категория"}
    mock_create_group.return_value = {"id": 100, "category_id": 5, "company_id": 10}
    mock_create_product.return_value = 200
    mock_get_by_id.return_value = {
        "id": 200, "group_id": 100, "name": "Auto Group Product", "sku": "AUTO-SKU",
        "price": 150, "description": None, "is_published": False, "is_custom": False,
        "unit": "шт", "quantity": None, "discount_percent": None, "old_price": None,
        "created_at": "2024-01-01T00:00:00", "category_id": 5, "company_id": 10,
    }
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []

    payload = {
        "category_id": 5,
        "sku": "AUTO-SKU",
        "name": "Auto Group Product",
        "price": 150.0
    }
    response = client.post("/api/products/", json=payload)

    assert response.status_code == 201
    assert response.json()["id"] == 200
    assert response.json()["product_group_id"] == 100

    # Verify group was created with correct params
    mock_create_group.assert_called_once()
    group_arg = mock_create_group.call_args[0][0]
    assert group_arg.category_id == 5
    assert group_arg.company_id == 10

@patch("app.repositories.products.ProductRepository.create", new_callable=AsyncMock)
def test_create_product_missing_both_fails(mock_create_product, client):
    """Test that missing both product_group_id and category_id returns 400"""
    app.dependency_overrides[security.get_current_user] = mock_company_user

    payload = {
        "sku": "FAIL-SKU",
        "name": "Fail Product",
        "price": 100.0
    }
    response = client.post("/api/products/", json=payload)

    assert response.status_code == 400
    assert "category_id или product_group_id" in response.json()["detail"]

@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.create", new_callable=AsyncMock)
@patch("app.repositories.product_groups.ProductGroupRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
def test_create_product_with_group_id_works_as_before(
    mock_get_company, mock_get_pg, mock_create_product,
    mock_get_by_id, mock_images, mock_attrs, mock_siblings, client
):
    """Test that providing product_group_id still works normally"""
    app.dependency_overrides[security.get_current_user] = mock_company_user

    mock_get_pg.return_value = {"id": 50, "company_id": 10}
    mock_get_company.return_value = {"id": 10, "user_id": 2}
    mock_create_product.return_value = 300
    mock_get_by_id.return_value = {
        "id": 300, "group_id": 50, "name": "Existing Group Product", "sku": "EXISTING-SKU",
        "price": 120, "description": None, "is_published": False, "is_custom": False,
        "unit": "шт", "quantity": None, "discount_percent": None, "old_price": None,
        "created_at": "2024-01-01T00:00:00", "category_id": 3, "company_id": 10,
    }
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []

    payload = {
        "product_group_id": 50,
        "sku": "EXISTING-SKU",
        "name": "Existing Group Product",
        "price": 120.0
    }
    response = client.post("/api/products/", json=payload)

    assert response.status_code == 201
    assert response.json()["product_group_id"] == 50
    # ensure create_product_group WAS NOT called
    # (actually I didn't patch it here, but it would have failed if it was)
