"""Товары, которые компания выбирает для первого показа в ленте каталога."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException, status

from app.database import get_db_pool
from app.main import app
from app.models import UserType
from app.services.companies import CompanyService
from app.utils.security import get_current_user

MIGRATION = "migrations/217_product_feed_featured.sql"


@pytest.fixture
def user():
    return {"id": 5, "user_type": UserType.COMPANY}


@pytest.fixture
def client(user):
    from fastapi.testclient import TestClient

    async def override_user():
        return user

    async def override_pool():
        return MagicMock()

    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[get_db_pool] = override_pool
    yield TestClient(app)
    app.dependency_overrides.clear()


def service_with(**repo_methods):
    repo = MagicMock()
    for name, value in repo_methods.items():
        setattr(repo, name, AsyncMock(return_value=value))
    return CompanyService(repo), repo


def test_migration_adds_a_nullable_time_column():
    from pathlib import Path

    sql = Path(MIGRATION).read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS feed_featured_at timestamptz" in sql


@pytest.mark.asyncio
async def test_set_dedupes_and_saves():
    service, repo = service_with(foreign_product_ids=[], set_feed_featured=[3, 7])
    assert await service.set_feed_featured(1, [7, 3, 7]) == [3, 7]
    repo.set_feed_featured.assert_awaited_once_with(1, [7, 3])


@pytest.mark.asyncio
async def test_more_than_the_limit_is_refused():
    service, repo = service_with(foreign_product_ids=[], set_feed_featured=[])
    with pytest.raises(HTTPException) as e:
        await service.set_feed_featured(1, [1, 2, 3, 4])
    assert e.value.status_code == 422
    repo.set_feed_featured.assert_not_awaited()


@pytest.mark.asyncio
async def test_products_of_another_company_are_refused():
    service, repo = service_with(foreign_product_ids=[9], set_feed_featured=[])
    with pytest.raises(HTTPException) as e:
        await service.set_feed_featured(1, [3, 9])
    assert e.value.status_code == 422 and "9" in e.value.detail
    repo.set_feed_featured.assert_not_awaited()


@pytest.mark.asyncio
async def test_empty_list_clears_the_choice_without_an_ownership_check():
    service, repo = service_with(foreign_product_ids=[], set_feed_featured=[])
    assert await service.set_feed_featured(1, []) == []
    repo.foreign_product_ids.assert_not_awaited()
    repo.set_feed_featured.assert_awaited_once_with(1, [])


@patch("app.repositories.companies.CompanyRepository.set_feed_featured", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.foreign_product_ids", new_callable=AsyncMock)
@patch("app.services.companies.CompanyService.get_company_by_user_id", new_callable=AsyncMock)
def test_company_sets_its_own_choice(mock_company, mock_foreign, mock_set, client):
    mock_company.return_value = {"id": 41}
    mock_foreign.return_value = []
    mock_set.return_value = [8842]
    response = client.put("/api/companies/me/feed-featured", json={"product_ids": [8842]})
    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {"product_ids": [8842]}
    mock_set.assert_awaited_once_with(41, [8842])


@patch("app.repositories.companies.CompanyRepository.get_feed_featured", new_callable=AsyncMock)
@patch("app.services.companies.CompanyService.get_company_by_user_id", new_callable=AsyncMock)
def test_company_reads_its_choice(mock_company, mock_get, client):
    mock_company.return_value = {"id": 41}
    mock_get.return_value = [1, 2]
    response = client.get("/api/companies/me/feed-featured")
    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {"product_ids": [1, 2]}


def test_a_specialist_cannot_choose(client, user):
    user["user_type"] = UserType.SPECIALIST
    response = client.put("/api/companies/me/feed-featured", json={"product_ids": [1]})
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_only_an_admin_sets_another_companys_choice(client):
    response = client.put("/api/companies/41/feed-featured", json={"product_ids": [1]})
    assert response.status_code == status.HTTP_403_FORBIDDEN


@patch("app.repositories.companies.CompanyRepository.set_feed_featured", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.foreign_product_ids", new_callable=AsyncMock)
def test_admin_sets_any_companys_choice(mock_foreign, mock_set, client, user):
    user["user_type"] = UserType.ADMIN
    mock_foreign.return_value = []
    mock_set.return_value = [1]
    response = client.put("/api/companies/41/feed-featured", json={"product_ids": [1]})
    assert response.status_code == status.HTTP_200_OK
    mock_set.assert_awaited_once_with(41, [1])
