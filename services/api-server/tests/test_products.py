import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ['JWT_SECRET_KEY'] = 'test_key'
os.environ['ADMIN_TOKEN'] = 'test_token'

from app.database import get_db_pool
from app.main import app
from app.models import UserType
from app.repositories.products import ProductRepository
from app.services.products import ProductService
from app.utils import security

mock_pool = MagicMock()
mock_pool.close = AsyncMock()
mock_pool.fetchrow = AsyncMock()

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


class AsyncBytesFile:
    filename = "photo.jpg"
    content_type = "image/jpeg"

    async def read(self, size: int = -1) -> bytes:
        return b""


def make_company_user_override(user_id=2):
    async def override():
        return {"id": user_id, "username": "company", "user_type": UserType.COMPANY}
    return override


# ==================== Get Product Tests ====================

@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
def test_get_product_unverified_company_returns_404(
    mock_get_by_id, mock_images, mock_attrs, mock_siblings, client
):
    """Публичный эндпоинт должен возвращать 404 для товара от неверифицированной компании"""
    mock_get_by_id.return_value = {
        "id": 1,
        "name": "Test Product",
        "is_published": True,
        "company_is_verified": False,
        "group_id": 10,
        "company_id": 5,
        "category_id": 3,
        "company_about": None,
        "sku": "SKU001",
        "price": 1000,
        "description": "",
        "is_custom": False,
        "search_attributes": {},
        "discount_percent": 0,
        "old_price": None,
        "unit": None,
        "quantity": None,
        "brand": None,
        "about_product": None,
        "equipment": None,
        "warranty": None,
        "extra_info": None,
    }
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []

    response = client.get("/api/products/1")
    assert response.status_code == 404


@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
def test_get_product_verified_company_returns_200(
    mock_get_by_id, mock_images, mock_attrs, mock_siblings, client
):
    """Публичный эндпоинт должен возвращать 200 для товара от верифицированной компании"""
    from datetime import UTC, datetime
    mock_get_by_id.return_value = {
        "id": 1,
        "name": "Test Product",
        "is_published": True,
        "company_is_verified": True,
        "group_id": 10,
        "company_id": 5,
        "category_id": 3,
        "company_about": None,
        "sku": "SKU001",
        "price": 1000,
        "description": "",
        "is_custom": False,
        "search_attributes": {},
        "discount_percent": 0,
        "old_price": None,
        "unit": "шт",
        "quantity": None,
        "brand": None,
        "about_product": None,
        "equipment": None,
        "warranty": None,
        "extra_info": None,
        "created_at": datetime(2024, 1, 1, tzinfo=UTC),
        "company_user_deleted_at": None,
    }
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []

    response = client.get("/api/products/1")
    assert response.status_code == 200


@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
def test_get_product_deleted_company_account_returns_404(
    mock_get_by_id, mock_images, mock_attrs, mock_siblings, client
):
    """Товар удалённого аккаунта не открывается и по прямой ссылке.

    Флаги самого товара при удалении аккаунта не трогаются (чтобы
    восстановление в грейсе вернуло прежнее состояние), поэтому публичность
    смотрит на владельца.
    """
    from datetime import UTC, datetime
    mock_get_by_id.return_value = {
        "id": 1,
        "name": "Test Product",
        "is_published": True,
        "company_is_verified": True,
        "group_id": 10,
        "company_id": 5,
        "category_id": 3,
        "company_about": None,
        "sku": "SKU001",
        "price": 1000,
        "description": "",
        "is_custom": False,
        "search_attributes": {},
        "discount_percent": 0,
        "old_price": None,
        "unit": "шт",
        "quantity": None,
        "brand": None,
        "about_product": None,
        "equipment": None,
        "warranty": None,
        "extra_info": None,
        "created_at": datetime(2024, 1, 1, tzinfo=UTC),
        "company_user_deleted_at": datetime(2024, 5, 1, tzinfo=UTC),
    }
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []

    response = client.get("/api/products/1")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_upload_product_image_uses_streaming_client_and_atomic_insert():
    product_repo = MagicMock()
    product_repo.pool = MagicMock()
    product_repo.get_images = AsyncMock(return_value=[])
    product_repo.create_image_with_limit = AsyncMock(return_value={
        "id": 77,
        "product_id": 10,
        "image_url": "/products/product_10.jpg",
        "thumbnail_url": "/products/product_10_thumb.webp",
        "alt_text": None,
        "sort_order": 0,
        "created_at": None,
    })
    service = ProductService(product_repo, MagicMock(), MagicMock(), MagicMock(), MagicMock())

    with (
        patch("app.services.products.mediabucket_upload_stream", AsyncMock(return_value={
            "public_url": "https://cdn.example.com/products/product_10.jpg",
            "variants": {"thumbnail": "https://cdn.example.com/products/product_10_thumb.webp"},
        })) as mock_upload,
        patch("app.services.products.ts_sync.fetch_and_upsert_product", new_callable=AsyncMock),
    ):
        result = await service.upload_image_file(
            10,
            AsyncBytesFile(),
            {"id": 1, "user_type": UserType.ADMIN},
        )

    assert result["id"] == 77
    mock_upload.assert_awaited_once()
    assert mock_upload.call_args.kwargs["file"].__class__ is AsyncBytesFile
    product_repo.create_image_with_limit.assert_awaited_once_with(
        product_id=10,
        image_url="https://cdn.example.com/products/product_10.jpg",
        thumbnail_url="https://cdn.example.com/products/product_10_thumb.webp",
        max_images=8,
    )


@pytest.mark.asyncio
async def test_upload_product_image_rejects_when_limit_already_reached():
    product_repo = MagicMock()
    product_repo.pool = MagicMock()
    product_repo.get_images = AsyncMock(return_value=[{"sort_order": i} for i in range(8)])
    product_repo.create_image_with_limit = AsyncMock()
    service = ProductService(product_repo, MagicMock(), MagicMock(), MagicMock(), MagicMock())

    with patch("app.services.products.mediabucket_upload_stream", AsyncMock()) as mock_upload:
        with pytest.raises(HTTPException) as exc_info:
            await service.upload_image_file(
                10,
                AsyncBytesFile(),
                {"id": 1, "user_type": UserType.ADMIN},
            )

    assert exc_info.value.status_code == 400
    mock_upload.assert_not_awaited()
    product_repo.create_image_with_limit.assert_not_awaited()


_UPLOADED = {
    "public_url": "https://cdn.example.com/products/product_10.jpg",
    "variants": {"thumbnail": "https://cdn.example.com/products/product_10_thumb.webp"},
}


@pytest.mark.asyncio
async def test_upload_product_image_releases_file_when_db_insert_fails(bucket, released):
    """Ключ адресуется содержимым: «только что загруженный» файл мог уже лежать
    в бакете и стоять в карточке другого поставщика."""
    product_repo = MagicMock()
    product_repo.pool = MagicMock()
    product_repo.get_images = AsyncMock(return_value=[])
    product_repo.create_image_with_limit = AsyncMock(side_effect=RuntimeError("db failed"))
    service = ProductService(product_repo, MagicMock(), MagicMock(), MagicMock(), MagicMock())

    with patch("app.services.products.mediabucket_upload_stream", AsyncMock(return_value=_UPLOADED)):
        with pytest.raises(RuntimeError, match="db failed"):
            await service.upload_image_file(
                10,
                AsyncBytesFile(),
                {"id": 1, "user_type": UserType.ADMIN},
            )

    assert released == [[_UPLOADED["public_url"], _UPLOADED["variants"]["thumbnail"]]]
    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
async def test_upload_product_image_over_limit_releases_file(bucket, released):
    """Лимит сработал уже после загрузки (гонка двух запросов) — файл остаётся."""
    product_repo = MagicMock()
    product_repo.pool = MagicMock()
    product_repo.get_images = AsyncMock(return_value=[])
    product_repo.create_image_with_limit = AsyncMock(return_value=None)
    service = ProductService(product_repo, MagicMock(), MagicMock(), MagicMock(), MagicMock())

    with patch("app.services.products.mediabucket_upload_stream", AsyncMock(return_value=_UPLOADED)):
        with pytest.raises(HTTPException) as exc_info:
            await service.upload_image_file(
                10,
                AsyncBytesFile(),
                {"id": 1, "user_type": UserType.ADMIN},
            )

    assert exc_info.value.status_code == 400
    assert released == [[_UPLOADED["public_url"], _UPLOADED["variants"]["thumbnail"]]]
    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_product_image_removes_row_and_releases_file(bucket, released):
    """То же фото производителя стоит у другого поставщика и у вариантов товара:
    на проде 11,5 тысяч таких файлов. Удаление из одной карточки само файл не
    стирает — отдаёт на освобождение, а то проверит, ничей ли он."""
    product_repo = MagicMock()
    product_repo.pool = MagicMock()
    product_repo.get_image_by_id = AsyncMock(return_value={
        "id": 50, "product_id": 10, "image_url": _UPLOADED["public_url"],
        "thumbnail_url": _UPLOADED["variants"]["thumbnail"],
    })
    product_repo.delete_image = AsyncMock()
    service = ProductService(product_repo, MagicMock(), MagicMock(), MagicMock(), MagicMock())
    service._schedule_product_sync = MagicMock()

    with patch("app.services.products.record_user_activity", AsyncMock()):
        await service.delete_image(50, {"id": 1, "user_type": UserType.ADMIN})

    product_repo.delete_image.assert_awaited_once_with(50)
    assert released == [[_UPLOADED["public_url"], _UPLOADED["variants"]["thumbnail"]]]
    bucket.delete_object.assert_not_awaited()


@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
def test_get_product_unpublished_returns_404(
    mock_get_by_id, mock_images, mock_attrs, mock_siblings, client
):
    """Публичный эндпоинт должен возвращать 404 для неопубликованного товара"""
    mock_get_by_id.return_value = {
        "id": 1,
        "name": "Test Product",
        "is_published": False,
        "company_is_verified": True,
        "group_id": 10,
        "company_id": 5,
        "category_id": 3,
        "company_about": None,
        "sku": "SKU001",
        "price": 1000,
        "description": "",
        "is_custom": False,
        "search_attributes": {},
        "discount_percent": 0,
        "old_price": None,
        "unit": "шт",
        "quantity": None,
        "brand": None,
        "about_product": None,
        "equipment": None,
        "warranty": None,
        "extra_info": None,
        "created_at": "2024-01-01T00:00:00",
    }
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []

    response = client.get("/api/products/1")
    assert response.status_code == 404


# ==================== Create Product Tests ====================

@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.create", new_callable=AsyncMock)
@patch("app.repositories.product_groups.ProductGroupRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
def test_create_product_success(
    mock_get_company, mock_get_pg, mock_create, mock_get_by_id, mock_images, mock_attrs, mock_siblings, client
):
    """Test creating product for own product group"""
    app.dependency_overrides[security.get_current_user] = mock_company_user

    mock_get_pg.return_value = {"id": 50, "company_id": 2}
    mock_get_company.return_value = {"id": 2, "user_id": 2}
    mock_create.return_value = 101
    mock_get_by_id.return_value = {
        "id": 101, "group_id": 50, "name": "Product Name", "sku": "SKU-1", "price": 100,
        "description": None, "is_published": False, "is_custom": False,
        "unit": "шт", "quantity": None, "discount_percent": None, "old_price": None,
        "created_at": "2024-01-01T00:00:00", "category_id": 5, "company_id": 2,
    }
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []

    payload = {"product_group_id": 50, "sku": "SKU-1", "name": "Product Name", "price": 100.0}
    response = client.post("/api/products/", json=payload)

    assert response.status_code == 201
    assert response.json()["id"] == 101
    assert response.json()["name"] == "Product Name"


@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.create", new_callable=AsyncMock)
def test_admin_create_product_success(
    mock_create, mock_get_by_id, mock_images, mock_attrs, mock_siblings, client
):
    async def mock_admin_user():
        return {"id": 1, "username": "admin", "user_type": UserType.ADMIN}

    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user

    mock_create.return_value = 101
    mock_get_by_id.return_value = {
        "id": 101,
        "group_id": 50,
        "name": "Admin Product",
        "sku": "SKU-ADMIN",
        "price": 100,
        "description": None,
        "is_published": False,
        "is_custom": False,
        "unit": "С€С‚",
        "quantity": None,
        "discount_percent": None,
        "old_price": None,
        "created_at": "2024-01-01T00:00:00",
        "category_id": 5,
        "company_id": 2,
        "brand": None,
        "about_product": None,
        "equipment": None,
        "warranty": None,
        "extra_info": None,
    }
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []

    payload = {
        "product_group_id": 50,
        "sku": "SKU-ADMIN",
        "name": "Admin Product",
        "price": 100.0,
    }
    response = client.post("/api/admin/products", json=payload)

    assert response.status_code == 201
    assert response.json()["id"] == 101
    assert response.json()["name"] == "Admin Product"
    mock_create.assert_awaited_once()


@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.create", new_callable=AsyncMock)
@patch("app.repositories.product_groups.ProductGroupRepository.create_product_group", new_callable=AsyncMock)
@patch("app.repositories.categories.CategoryRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
def test_admin_create_product_auto_creates_group(
    mock_get_company,
    mock_get_category,
    mock_create_group,
    mock_create,
    mock_get_by_id,
    mock_images,
    mock_attrs,
    mock_siblings,
    client,
):
    async def mock_admin_user():
        return {"id": 1, "username": "admin", "user_type": UserType.ADMIN}

    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user

    mock_get_company.return_value = {"id": 2, "user_id": 22}
    mock_get_category.return_value = {"id": 5}
    mock_create_group.return_value = {"id": 55, "company_id": 2, "category_id": 5}
    mock_create.return_value = 101
    mock_get_by_id.return_value = {
        "id": 101,
        "group_id": 55,
        "name": "Admin Product",
        "sku": "SKU-ADMIN",
        "price": 100,
        "description": None,
        "is_published": False,
        "is_custom": False,
        "unit": "pcs",
        "quantity": None,
        "discount_percent": None,
        "old_price": None,
        "created_at": "2024-01-01T00:00:00",
        "category_id": 5,
        "company_id": 2,
        "brand": None,
        "about_product": None,
        "equipment": None,
        "warranty": None,
        "extra_info": None,
    }
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []

    response = client.post(
        "/api/admin/products",
        json={"company_id": 2, "category_id": 5, "name": "Admin Product", "price": 100.0},
    )

    assert response.status_code == 201
    assert response.json()["product_group_id"] == 55
    group_payload = mock_create_group.call_args.args[0]
    assert group_payload.company_id == 2
    assert group_payload.category_id == 5
    product_payload = mock_create.call_args.args[0]
    assert product_payload.product_group_id == 55


def test_admin_create_product_requires_company_for_auto_group(client):
    async def mock_admin_user():
        return {"id": 1, "username": "admin", "user_type": UserType.ADMIN}

    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user

    response = client.post(
        "/api/admin/products",
        json={"category_id": 5, "name": "Admin Product", "price": 100.0},
    )

    assert response.status_code == 400
    assert "company_id" in response.json()["detail"]


def test_admin_create_product_requires_authentication(client):
    payload = {"product_group_id": 50, "name": "Admin Product", "price": 100.0}
    response = client.post("/api/admin/products", json=payload)

    assert response.status_code == 401


def test_admin_create_product_rejects_non_admin(client):
    async def mock_company_user_optional():
        return {"id": 2, "username": "company", "user_type": UserType.COMPANY}

    app.dependency_overrides[security.get_current_user_optional] = mock_company_user_optional

    payload = {"product_group_id": 50, "name": "Admin Product", "price": 100.0}
    response = client.post("/api/admin/products", json=payload)

    assert response.status_code == 403


@patch("app.repositories.products.ProductRepository.create", new_callable=AsyncMock)
@patch("app.repositories.product_groups.ProductGroupRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
def test_create_product_forbidden(mock_get_company, mock_get_pg, mock_create, client):
    """Test creating product for another company's group is forbidden"""
    app.dependency_overrides[security.get_current_user] = mock_company_user

    mock_get_pg.return_value = {"id": 50, "company_id": 99}
    mock_get_company.return_value = {"id": 99, "user_id": 99}

    payload = {"product_group_id": 50, "sku": "SKU-1", "name": "Product Name", "price": 100.0}
    response = client.post("/api/products/", json=payload)

    assert response.status_code == 403
    assert "владеете" in response.json()["detail"]


@pytest.mark.asyncio
async def test_repository_list_products_scalar_attribute():
    """Unit test: repository handles scalar attribute value by converting to list"""
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=0)
    pool.fetch = AsyncMock(return_value=[])
    pool.acquire = MagicMock()
    pool.acquire.return_value.__aenter__.return_value = pool
    pool.acquire.return_value.__aexit__.return_value = None

    repo = ProductRepository(pool)

    # Call with scalar value "Красный"
    await repo.list_products(
        city_id=1,
        attributes={"Цвет": "Красный"}
    )

    # Check that scalar "Красный" was converted to list ["Красный"] and attr name passed separately
    call_args = pool.fetch.call_args
    assert call_args is not None
    args, _ = call_args

    params = args[1:]

    # После рефакторинга на EXISTS: attr_name и attr_values передаются отдельными параметрами
    assert "Цвет" in params, f"Expected 'Цвет' in params, got {params}"
    assert ["Красный"] in params, f"Expected ['Красный'] in params, got {params}"


# ==================== Draft Enforcement Tests ====================

@patch("app.repositories.products.ProductRepository.create", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.product_groups.ProductGroupRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
def test_create_product_always_draft(
    mock_company, mock_pg, mock_images, mock_attrs, mock_siblings, mock_get_by_id, mock_create, client
):
    """Товар создаётся как черновик, даже если передан is_published=true."""
    app.dependency_overrides[security.get_current_user] = make_company_user_override(2)

    mock_pg.return_value = {"id": 50, "company_id": 2}
    mock_company.return_value = {"id": 2, "user_id": 2}
    mock_create.return_value = 101
    mock_get_by_id.return_value = {
        "id": 101, "group_id": 50, "name": "Test", "sku": None, "price": 100,
        "description": None, "is_published": False, "is_custom": False,
        "unit": "шт", "quantity": None, "discount_percent": None, "old_price": None,
        "created_at": "2024-01-01T00:00:00", "category_id": 5, "company_id": 2,
    }
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []

    # Явно передаём is_published=True — должно игнорироваться
    payload = {"product_group_id": 50, "name": "Test", "price": 100.0, "is_published": True}
    response = client.post("/api/products/", json=payload)

    assert response.status_code == 201
    # Убедиться, что репозиторий получил is_published=False
    call_args = mock_create.call_args[0][0]
    assert call_args.is_published is False


# ==================== Publish Validation Tests ====================

_DRAFT_PRODUCT_RECORD = {
    "id": 1, "group_id": 10, "name": "Test", "sku": None, "price": 100,
    "description": None, "is_published": False, "is_custom": False,
    "unit": "шт", "quantity": None, "discount_percent": None, "old_price": None,
    "created_at": "2024-01-01T00:00:00", "category_id": 5, "company_id": 2,
}


@patch("app.repositories.products.ProductRepository.update", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_publish_readiness", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_owner_user_id", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
def test_publish_without_photos_auto_drafts(
    mock_get_by_id, mock_owner, mock_readiness, mock_images, mock_attrs, mock_siblings, mock_update, client
):
    """Публикация без фото: сервис тихо переводит в черновик, возвращает 200 с is_published=False."""
    app.dependency_overrides[security.get_current_user] = make_company_user_override(2)

    mock_owner.return_value = 2
    mock_get_by_id.return_value = _DRAFT_PRODUCT_RECORD
    mock_readiness.return_value = {"image_count": 0, "missing_axis_attrs": [], "price": 100}
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []
    mock_update.return_value = 1

    response = client.patch("/api/products/1", json={"is_published": True})

    assert response.status_code == 200
    assert response.json()["is_published"] is False


@patch("app.repositories.products.ProductRepository.update", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_publish_readiness", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_owner_user_id", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
def test_publish_with_missing_variation_axis_auto_drafts(
    mock_get_by_id, mock_owner, mock_readiness, mock_images, mock_attrs, mock_siblings, mock_update, client
):
    """Публикация без заполнения осей вариации: auto-draft, 200 с is_published=False."""
    app.dependency_overrides[security.get_current_user] = make_company_user_override(2)

    mock_owner.return_value = 2
    mock_get_by_id.return_value = _DRAFT_PRODUCT_RECORD
    mock_readiness.return_value = {"image_count": 2, "missing_axis_attrs": ["Цвет", "Размер"], "price": 100}
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []
    mock_update.return_value = 1

    response = client.patch("/api/products/1", json={"is_published": True})

    assert response.status_code == 200
    assert response.json()["is_published"] is False


@patch("app.repositories.products.ProductRepository.update", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_publish_readiness", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_owner_user_id", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
def test_publish_both_errors_auto_drafts(
    mock_get_by_id, mock_owner, mock_readiness, mock_images, mock_attrs, mock_siblings, mock_update, client
):
    """Нет фото И не заполнены оси: auto-draft, 200 с is_published=False."""
    app.dependency_overrides[security.get_current_user] = make_company_user_override(2)

    mock_owner.return_value = 2
    mock_get_by_id.return_value = _DRAFT_PRODUCT_RECORD
    mock_readiness.return_value = {"image_count": 0, "missing_axis_attrs": ["Цвет"], "price": 100}
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []
    mock_update.return_value = 1

    response = client.patch("/api/products/1", json={"is_published": True})

    assert response.status_code == 200
    assert response.json()["is_published"] is False


@patch("app.repositories.products.ProductRepository.update", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_publish_readiness", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_owner_user_id", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
def test_publish_with_photos_and_all_axes_succeeds(
    mock_get_by_id, mock_owner, mock_readiness, mock_images, mock_attrs, mock_siblings, mock_update, client
):
    """Публикация проходит, если есть фото и все оси заполнены."""
    app.dependency_overrides[security.get_current_user] = make_company_user_override(2)

    product_record = {
        "id": 1, "group_id": 10, "name": "Test", "sku": None, "price": 100,
        "description": None, "is_published": True, "is_custom": False,
        "unit": "шт", "quantity": None, "discount_percent": None, "old_price": None,
        "created_at": "2024-01-01T00:00:00", "category_id": 5, "company_id": 1,
    }
    mock_get_by_id.return_value = product_record
    mock_owner.return_value = 2
    mock_readiness.return_value = {"image_count": 1, "missing_axis_attrs": [], "price": 100}
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []
    mock_update.return_value = 1

    response = client.patch("/api/products/1", json={"is_published": True})

    assert response.status_code == 200


@patch("app.repositories.products.ProductRepository.get_publish_readiness", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_owner_user_id", new_callable=AsyncMock)
def test_unpublish_skips_validation(mock_owner, mock_readiness, client):
    """При снятии с публикации (is_published=False) — валидация не вызывается."""
    app.dependency_overrides[security.get_current_user] = make_company_user_override(2)

    mock_owner.return_value = 2
    # mock_readiness намеренно не настраиваем — он не должен вызываться

    # Нужно мокнуть update и get_by_id чтобы не падало дальше
    with patch("app.repositories.products.ProductRepository.update", new_callable=AsyncMock) as mock_update, \
         patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock) as mock_get_by_id, \
         patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock) as mock_images, \
         patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock) as mock_attrs, \
         patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock) as mock_siblings:

        mock_update.return_value = 1
        mock_get_by_id.return_value = {
            "id": 1, "group_id": 10, "name": "Test", "sku": None, "price": 100,
            "description": None, "is_published": False, "is_custom": False,
            "unit": "шт", "quantity": None, "discount_percent": None, "old_price": None,
            "created_at": "2024-01-01T00:00:00", "category_id": 5, "company_id": 1,
        }
        mock_images.return_value = []
        mock_attrs.return_value = []
        mock_siblings.return_value = []

        response = client.patch("/api/products/1", json={"is_published": False})

    assert response.status_code == 200
    mock_readiness.assert_not_called()


# ==================== Brand Field Tests ====================

@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.create", new_callable=AsyncMock)
@patch("app.repositories.product_groups.ProductGroupRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
def test_create_product_with_brand(
    mock_get_company, mock_get_pg, mock_create, mock_get_by_id, mock_images, mock_attrs, mock_siblings, client
):
    """Создание товара с brand — ответ содержит это поле."""
    app.dependency_overrides[security.get_current_user] = make_company_user_override(2)

    mock_get_pg.return_value = {"id": 50, "company_id": 2}
    mock_get_company.return_value = {"id": 2, "user_id": 2}
    mock_create.return_value = 102
    mock_get_by_id.return_value = {
        "id": 102, "group_id": 50, "name": "Product With Brand", "sku": "SKU-2", "price": 200,
        "description": None, "is_published": False, "is_custom": False,
        "unit": "шт", "quantity": None, "discount_percent": None, "old_price": None,
        "created_at": "2024-01-01T00:00:00", "category_id": 5, "company_id": 2,
        "brand": "IKEA",
    }
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []

    payload = {
        "product_group_id": 50,
        "sku": "SKU-2",
        "name": "Product With Brand",
        "price": 200.0,
        "brand": "IKEA",
    }
    response = client.post("/api/products/", json=payload)

    assert response.status_code == 201
    data = response.json()
    assert data["id"] == 102
    assert data["brand"] == "IKEA"


@patch("app.repositories.products.ProductRepository.update", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_owner_user_id", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
def test_update_product_brand(
    mock_get_by_id, mock_owner, mock_images, mock_attrs, mock_siblings, mock_update, client
):
    """PATCH с brand='Samsung' обновляет поле brand товара."""
    app.dependency_overrides[security.get_current_user] = make_company_user_override(2)

    mock_owner.return_value = 2
    updated_record = {
        "id": 1, "group_id": 10, "name": "Test", "sku": None, "price": 100,
        "description": None, "is_published": False, "is_custom": False,
        "unit": "шт", "quantity": None, "discount_percent": None, "old_price": None,
        "created_at": "2024-01-01T00:00:00", "category_id": 5, "company_id": 2,
        "brand": "Samsung",
    }
    mock_get_by_id.return_value = updated_record
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []
    mock_update.return_value = 1

    response = client.patch("/api/products/1", json={"brand": "Samsung"})

    assert response.status_code == 200
    data = response.json()
    assert data["brand"] == "Samsung"


# ==================== Edge Cases and Regression Tests ====================

@patch("app.repositories.products.ProductRepository.update", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_publish_readiness", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_owner_user_id", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
def test_publish_with_none_in_missing_attrs_handles_correctly(
    mock_get_by_id, mock_owner, mock_readiness, mock_images, mock_attrs, mock_siblings, mock_update, client
):
    """None в missing_axis_attrs фильтруются, товар переводится в черновик."""
    app.dependency_overrides[security.get_current_user] = make_company_user_override(2)

    mock_owner.return_value = 2
    mock_get_by_id.return_value = _DRAFT_PRODUCT_RECORD
    mock_readiness.return_value = {"image_count": 1, "missing_axis_attrs": [None, "Цвет", None], "price": 100}
    mock_images.return_value = []
    mock_attrs.return_value = []
    mock_siblings.return_value = []
    mock_update.return_value = 1

    response = client.patch("/api/products/1", json={"is_published": True})

    assert response.status_code == 200
    assert response.json()["is_published"] is False


@patch("app.repositories.products.ProductRepository.get_publish_readiness", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_owner_user_id", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
def test_publish_with_empty_missing_attrs_succeeds(mock_get_by_id, mock_owner, mock_readiness, client):
    """Публикация проходит при пустом списке missing_axis_attrs."""
    app.dependency_overrides[security.get_current_user] = make_company_user_override(2)

    product_record = {
        "id": 1, "group_id": 10, "name": "Test", "sku": None, "price": 100,
        "description": None, "is_published": True, "is_custom": False,
        "unit": "шт", "quantity": None, "discount_percent": None, "old_price": None,
        "created_at": "2024-01-01T00:00:00", "category_id": 5, "company_id": 1,
    }
    mock_get_by_id.return_value = product_record
    mock_owner.return_value = 2
    # Товар без осей вариации должен успешно публиковаться
    mock_readiness.return_value = {"image_count": 1, "missing_axis_attrs": [], "price": 100}

    with patch("app.repositories.products.ProductRepository.update", new_callable=AsyncMock) as mock_update, \
         patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock) as mock_images, \
         patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock) as mock_attrs, \
         patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock) as mock_siblings:

        mock_update.return_value = 1
        mock_images.return_value = []
        mock_attrs.return_value = []
        mock_siblings.return_value = []

        response = client.patch("/api/products/1", json={"is_published": True})

    assert response.status_code == 200


# ==================== Товар без категории ====================

@patch("app.repositories.products.ProductRepository.get_siblings", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_attributes", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_images", new_callable=AsyncMock)
@patch("app.repositories.products.ProductRepository.get_by_id", new_callable=AsyncMock)
def test_get_product_without_category_returns_404(
    mock_get_by_id, mock_images, mock_attrs, mock_siblings, client
):
    """Товар несопоставленной папки опубликован, но на витрине его нет — и по ссылке тоже."""
    mock_get_by_id.return_value = {
        "id": 1,
        "name": "Test Product",
        "is_published": True,
        "company_is_verified": True,
        "group_id": 10,
        "company_id": 5,
        "category_id": None,
    }

    response = client.get("/api/products/1")

    assert response.status_code == 404
    mock_images.assert_not_awaited()


@pytest.mark.asyncio
async def test_ungroup_product_without_category_is_400_not_500():
    """Новая группа без категории не создаётся — отказ, пока папка не сопоставлена."""
    product_repo = MagicMock()
    product_repo.get_by_id = AsyncMock(return_value={"id": 1, "group_id": 10})
    group_repo = MagicMock()
    group_repo.get_by_id = AsyncMock(return_value={"id": 10, "category_id": None, "company_id": 5})
    group_repo.create_product_group = AsyncMock()
    service = ProductService(product_repo, group_repo, MagicMock(), MagicMock(), MagicMock())

    with pytest.raises(HTTPException) as exc:
        await service.ungroup_product(1, {"id": 1, "user_type": UserType.ADMIN})

    assert exc.value.status_code == 400
    assert exc.value.detail == "Сначала выберите категорию"
    group_repo.create_product_group.assert_not_awaited()
