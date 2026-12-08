import os
from pathlib import Path
from unittest.mock import AsyncMock, patch

# Set env vars
os.environ['JWT_SECRET_KEY'] = 'test_jwt_secret_key_for_testing_only_32chars'

import pytest

from app.database import get_db_pool
from app.main import app
from app.models import UserType
from app.repositories.companies import CompanyRepository
from app.utils.security import get_current_user_optional


# --- Fixtures ---
@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    
    # Override DB pool to avoid real connection checks in dependencies
    app.dependency_overrides[get_db_pool] = lambda: AsyncMock()
    
    # Patch connect_db to avoid real DB connection in lifespan
    with patch("app.main.connect_db", new_callable=AsyncMock) as mock_connect:
        mock_connect.return_value = AsyncMock() # Return a mock pool
        app.state.pool = mock_connect.return_value
        
        with TestClient(app) as c:
            yield c
    
    app.dependency_overrides = {}

# --- Tests ---

COMPANY_MOCK = {
    "id": 1, "name": "Company", "description": None, "logo": None, "logo_thumbnail": None,
    "is_active": True, "is_nationwide": False, "is_published": True, "is_verified": False,
    "user_id": 1, "work_days": None, "work_hours_from": None, "work_hours_to": None,
}


@patch("app.repositories.companies.CompanyRepository.get_services", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_phones", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_branches", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_contacts", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_cities", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
def test_admin_passes_flag_to_crud(
    mock_get, mock_cities, mock_contacts, mock_branches, mock_phones, mock_services, client
):
    """Admin request should pass is_admin=True to repository"""
    mock_get.return_value = COMPANY_MOCK
    mock_cities.return_value = []
    mock_contacts.return_value = []
    mock_branches.return_value = []
    mock_phones.return_value = []
    mock_services.return_value = []

    async def mock_admin_user():
        return {"id": 1, "user_type": UserType.ADMIN}

    app.dependency_overrides[get_current_user_optional] = mock_admin_user

    response = client.get("/api/companies/1")

    assert response.status_code == 200
    # Verify is_admin=True was passed
    mock_get.assert_called_with(1, 1, True)


@patch("app.repositories.companies.CompanyRepository.get_services", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_phones", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_branches", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_contacts", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_cities", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
def test_user_passes_flag_false(
    mock_get, mock_cities, mock_contacts, mock_branches, mock_phones, mock_services, client
):
    """Regular user request should pass is_admin=False"""
    mock_get.return_value = COMPANY_MOCK
    mock_cities.return_value = []
    mock_contacts.return_value = []
    mock_branches.return_value = []
    mock_phones.return_value = []
    mock_services.return_value = []

    async def mock_regular_user():
        return {"id": 2, "user_type": UserType.COMPANY}

    app.dependency_overrides[get_current_user_optional] = mock_regular_user

    client.get("/api/companies/1")

    # Verify is_admin=False
    mock_get.assert_called_with(1, 2, False)


@patch("app.repositories.companies.CompanyRepository.get_services", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_phones", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_branches", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_contacts", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_cities", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
def test_public_passes_none_and_false(
    mock_get, mock_cities, mock_contacts, mock_branches, mock_phones, mock_services, client
):
    """Public request should pass user_id=None, is_admin=False"""
    mock_get.return_value = COMPANY_MOCK
    mock_cities.return_value = []
    mock_contacts.return_value = []
    mock_branches.return_value = []
    mock_phones.return_value = []
    mock_services.return_value = []

    # Force None for current_user
    app.dependency_overrides[get_current_user_optional] = lambda: None

    client.get("/api/companies/1")

    # Verify user_id=None, is_admin=False
    mock_get.assert_called_with(1, None, False)

@patch("app.repositories.companies.CompanyRepository.get_all", new_callable=AsyncMock)
def test_admin_list_passes_flag(mock_get_all, client):
    """Admin list request should pass is_admin=True"""
    mock_get_all.return_value = []
    
    async def mock_admin_user():
        return {"id": 1, "user_type": UserType.ADMIN}
        
    app.dependency_overrides[get_current_user_optional] = mock_admin_user
    
    client.get("/api/companies")
    
    mock_get_all.assert_called_with(1, True, 20, 0)


class RecordingPool:
    def __init__(self):
        self.query = ""
        self.args = ()

    async def fetch(self, query, *args):
        self.query = query
        self.args = args
        return []

    async def fetchrow(self, query, *args):
        self.query = query
        self.args = args
        return None


@pytest.mark.asyncio
async def test_public_list_visibility_uses_verified_and_published_only():
    pool = RecordingPool()
    repo = CompanyRepository(pool)

    await repo.get_all(user_id=None, is_admin=False, limit=20, offset=0)

    query = " ".join(pool.query.lower().split())
    assert "c.is_published = true" in query
    assert "c.is_verified = true" in query
    assert "c.is_active =" not in query
    assert pool.args == (None, False, 20, 0)


@pytest.mark.asyncio
async def test_public_detail_visibility_uses_verified_and_published_only():
    pool = RecordingPool()
    repo = CompanyRepository(pool)

    await repo.get_by_id(company_id=1, user_id=None, is_admin=False)

    query = " ".join(pool.query.lower().split())
    assert "c.is_published = true" in query
    assert "c.is_verified = true" in query
    assert "c.is_active =" not in query
    assert pool.args == (1, None, False)


def test_public_visibility_sql_excludes_deleted_accounts():
    """Карточка компании удалённого аккаунта закрыта для публики.

    soft_delete_user не трогает is_published/is_verified компании — иначе
    восстановление в грейсе не вернуло бы прежнее состояние, — поэтому
    публичность считает ещё и владельца. Владельцу и админу карточка остаётся
    видна: первому нужен экран восстановления, второму — модерация.
    """
    public_sql = CompanyRepository._PUBLIC_SQL
    assert "c.is_published = true AND c.is_verified = true" in public_sql
    assert "u.deleted_at IS NOT NULL" in public_sql

    source = Path(__file__).resolve().parent.parent / "app" / "repositories" / "companies.py"
    text = source.read_text(encoding="utf-8")
    # Оба публичных чтения считают видимость одним и тем же выражением.
    assert text.count("OR ({self._PUBLIC_SQL})") == 2
