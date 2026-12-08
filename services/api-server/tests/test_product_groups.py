import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ["JWT_SECRET_KEY"] = "test_key"
os.environ["ADMIN_TOKEN"] = "test_token"

from app.database import get_db_pool
from app.main import app
from app.models import UserType
from app.models.product_groups import ProductGroupUpdate
from app.services.product_groups import ProductGroupService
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


@patch("app.repositories.product_groups.ProductGroupRepository.create_product_group", new_callable=AsyncMock)
@patch("app.repositories.product_groups.ProductGroupRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.categories.CategoryRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
def test_create_product_group_success(mock_get_company, mock_get_category, mock_get_pg, mock_create, client):
    app.dependency_overrides[security.get_current_user] = mock_company_user

    mock_get_company.return_value = {"id": 2, "name": "Company", "user_id": 2}
    mock_get_category.return_value = {"id": 1, "name": "Категория", "attributes": []}
    mock_create.return_value = {
        "id": 50,
        "name": "Sofa Group",
        "company_id": 2,
        "is_active": True,
        "created_at": "2023-01-01",
        "category_id": 1,
        "description": "desc",
    }

    response = client.post("/api/product-groups/", json={"category_id": 1, "is_active": True})
    assert response.status_code == 201
    assert response.json()["id"] == 50


@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
def test_create_product_group_forbidden_company(mock_get_company, client):
    app.dependency_overrides[security.get_current_user] = mock_company_user
    mock_get_company.return_value = {"id": 99, "name": "Other Co", "user_id": 99}

    response = client.post("/api/product-groups/", json={"category_id": 1, "company_id": 99})
    assert response.status_code == 403
    assert "владеете" in response.json()["detail"].lower()


@patch("app.repositories.product_groups.ProductGroupRepository.update_product_group", new_callable=AsyncMock)
@patch("app.repositories.product_groups.ProductGroupRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
def test_update_product_group_forbidden(mock_get_company, mock_get_pg, mock_update, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_company_user

    mock_get_pg.return_value = {"id": 50, "company_id": 99}
    mock_get_company.return_value = {"id": 99, "user_id": 99}

    response = client.patch("/api/product-groups/50", json={"is_active": False})
    assert response.status_code == 403
    assert "владеете" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_update_product_group_category_change_triggers_typesense_resync():
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_id = AsyncMock(return_value={"id": 50, "company_id": 2, "category_id": 10})
    repo.update_product_group = AsyncMock(return_value={"id": 50, "company_id": 2, "category_id": 11})

    category_repo = MagicMock()
    category_repo.get_merge_state = AsyncMock(return_value={"merged_into_id": None})
    service = ProductGroupService(
        product_group_repo=repo,
        company_repo=MagicMock(),
        category_repo=category_repo,
    )

    with patch("app.services.product_groups.asyncio.create_task") as mock_create_task, patch(
        "app.services.product_groups.ts_sync.resync_product_group_products",
        new_callable=AsyncMock,
    ) as mock_resync:
        result = await service.update_product_group(
            50,
            ProductGroupUpdate(category_id=11),
            current_user={"id": 1, "user_type": UserType.ADMIN},
        )

    assert result["category_id"] == 11
    mock_resync.assert_called_once_with(repo.pool, 50)
    mock_create_task.assert_called_once()


# --- Раскладка по листьям скриптом: сессия или X-Service-Token ---

_SERVICE_TOKEN = "svc-token-for-tests"


def test_update_product_group_without_auth_is_401(client):
    response = client.patch("/api/product-groups/50", json={"category_id": 11})
    assert response.status_code == 401


@patch("app.repositories.product_groups.ProductGroupRepository.update_product_group", new_callable=AsyncMock)
@patch("app.repositories.categories.CategoryRepository.get_merge_state", new_callable=AsyncMock)
@patch("app.repositories.product_groups.ProductGroupRepository.get_by_id", new_callable=AsyncMock)
def test_service_token_cannot_move_group_into_merge_tombstone(mock_get_pg, mock_state, mock_update, client):
    """Сервисный вызов проходит авторизацию, но в надгробие товары не уводит.

    FK надгробие пропускает: категория есть, но её нет ни в дереве, ни в
    выдаче, и товары молча пропали бы с витрины.
    """
    mock_get_pg.return_value = {"id": 50, "company_id": 99, "category_id": 10}
    mock_state.return_value = {"merged_into_id": 81}

    with patch("app.config.settings.SERVICE_TOKEN", _SERVICE_TOKEN):
        response = client.patch(
            "/api/product-groups/50",
            json={"category_id": 14},
            headers={"X-Service-Token": _SERVICE_TOKEN},
        )

    assert response.status_code == 400
    assert "81" in response.json()["detail"]
    mock_update.assert_not_called()


@patch("app.repositories.product_groups.ProductGroupRepository.update_product_group", new_callable=AsyncMock)
@patch("app.repositories.product_groups.ProductGroupRepository.get_by_id", new_callable=AsyncMock)
def test_wrong_service_token_on_group_update_is_403(mock_get_pg, mock_update, client):
    with patch("app.config.settings.SERVICE_TOKEN", _SERVICE_TOKEN):
        response = client.patch(
            "/api/product-groups/50",
            json={"category_id": 11},
            headers={"X-Service-Token": "not-the-token"},
        )
    assert response.status_code == 403
    mock_update.assert_not_called()
