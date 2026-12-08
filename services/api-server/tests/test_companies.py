import os
from unittest.mock import ANY, AsyncMock, MagicMock, patch

import pytest
from fastapi import status

# Устанавливаем переменные окружения ДО импорта приложения
os.environ["JWT_SECRET_KEY"] = "test_secret"
os.environ["ADMIN_TOKEN"] = "test_admin_token"

from app.database import get_db_pool
from app.main import app
from app.models import UserType
from app.services.companies import CompanyService
from app.utils.security import get_current_user, get_current_user_optional


# Фикстура для переопределения аутентификации
@pytest.fixture
def mock_get_current_user():
    return AsyncMock()

@pytest.fixture
def client(mock_get_current_user):
    from fastapi.testclient import TestClient

    # Правильный override для асинхронных зависимостей
    async def override_get_current_user():
        return mock_get_current_user.return_value

    async def override_get_db_pool():
        return AsyncMock()

    app.dependency_overrides[get_current_user] = override_get_current_user
    app.dependency_overrides[get_current_user_optional] = override_get_current_user
    app.dependency_overrides[get_db_pool] = override_get_db_pool

    # Мокаем все Typesense fire-and-forget задачи, чтобы не ходили в реальный Typesense.
    # asyncio.create_task тоже заменяем no-op'ом, чтобы не создавались реальные задачи,
    # которые блокируют shutdown event loop в TestClient.
    mock_ts = MagicMock()
    mock_ts.fetch_and_upsert_company = MagicMock(return_value=None)
    mock_ts.fetch_and_upsert_product = MagicMock(return_value=None)
    mock_ts.fetch_and_upsert_specialist = MagicMock(return_value=None)
    mock_ts.fetch_and_upsert_project = MagicMock(return_value=None)
    mock_ts.delete_company = MagicMock(return_value=None)
    mock_ts.delete_product = MagicMock(return_value=None)
    mock_ts.delete_specialist = MagicMock(return_value=None)
    mock_ts.delete_project = MagicMock(return_value=None)
    mock_ts.resync_company_products = MagicMock(return_value=None)

    with patch("app.services.companies.ts_sync", mock_ts), \
         patch("app.services.companies.asyncio.create_task", lambda coro: None):
        yield TestClient(app)

    # Очистка
    app.dependency_overrides = {}


FULL_COMPANY_MOCK = {
    "id": 1, "name": "Inactive", "description": None, "logo": None, "logo_thumbnail": None,
    "is_active": False, "is_nationwide": False, "is_published": True, "is_verified": False,
    "user_id": 10, "work_days": None, "work_hours_from": None, "work_hours_to": None,
}


# Тест видимости неактивной компании
@patch("app.repositories.companies.CompanyRepository.get_services", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_phones", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_branches", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_contacts", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_cities", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
def test_get_inactive_company_visibility(
    mock_get_company, mock_cities, mock_contacts, mock_branches, mock_phones, mock_services, client
):
    mock_cities.return_value = []
    mock_contacts.return_value = []
    mock_branches.return_value = []
    mock_phones.return_value = []
    mock_services.return_value = []

    # 1. Тест как владелец (должен видеть)
    mock_get_company.return_value = FULL_COMPANY_MOCK

    # Мокаем get_current_user_optional для владельца
    async def mock_owner_optional():
        return {"id": 10, "user_type": UserType.COMPANY}

    app.dependency_overrides[get_current_user_optional] = mock_owner_optional

    response = client.get("/api/companies/1")
    assert response.status_code == 200
    assert response.json()["name"] == "Inactive"

    # 2. Тест как чужак (не должен видеть - 404, так как репозиторий не вернет)
    mock_get_company.return_value = None  # Репозиторий вернет None если не активна и не владелец

    async def mock_other_optional():
        return {"id": 99, "user_type": UserType.COMPANY}

    app.dependency_overrides[get_current_user_optional] = mock_other_optional

    response = client.get("/api/companies/1")
    assert response.status_code == 404

    del app.dependency_overrides[get_current_user_optional]

UPDATE_COMPANY_MOCK = {
    "id": 1, "name": "New Name", "description": None, "logo": None, "logo_thumbnail": None,
    "is_active": True, "is_nationwide": False, "is_published": True, "is_verified": False,
    "user_id": 1, "work_days": None, "work_hours_from": None, "work_hours_to": None,
}


@patch("app.repositories.companies.CompanyRepository.get_services", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_phones", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_branches", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_contacts", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_cities", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.update", new_callable=AsyncMock)
def test_update_company_success(
    mock_update,
    mock_get_by_id,
    mock_cities,
    mock_contacts,
    mock_branches,
    mock_phones,
    mock_services,
    client,
    mock_get_current_user,
):
    mock_get_current_user.return_value = {"id": 1, "user_type": UserType.COMPANY}
    mock_update.return_value = None
    mock_get_by_id.return_value = UPDATE_COMPANY_MOCK
    mock_cities.return_value = []
    mock_contacts.return_value = []
    mock_branches.return_value = []
    mock_phones.return_value = []
    mock_services.return_value = []

    response = client.patch(
        "/api/companies/1",
        json={"name": "New Name", "contact_info": "Phone: 123"}
    )

    assert response.status_code == status.HTTP_200_OK
    mock_update.assert_called_once_with(
        ANY, 1, 1, False, exclude={"order_email_notifications"}
    )


@pytest.mark.parametrize("field", ["is_verified", "is_active"])
@patch("app.repositories.companies.CompanyRepository.update", new_callable=AsyncMock)
def test_update_company_rejects_admin_flags_from_company_user(
    mock_update,
    field,
    client,
    mock_get_current_user,
):
    """Флаги доверия компания себе не ставит: 403 до похода в базу.

    Раньше сервис обнулял поле через model_copy, exclude_unset увозил его в
    UPDATE как NULL, и отказ приходил из базы пятисоткой.
    """
    mock_get_current_user.return_value = {"id": 1, "user_type": UserType.COMPANY}

    response = client.patch("/api/companies/1", json={field: True})

    assert response.status_code == status.HTTP_403_FORBIDDEN
    mock_update.assert_not_called()


def test_company_update_model_has_no_admin_flags():
    """Пользовательская схема не знает админских полей вовсе."""
    from app.models import CompanyAdminUpdate, CompanyUpdate

    assert "is_verified" not in CompanyUpdate.model_fields
    assert "is_active" not in CompanyUpdate.model_fields
    assert "is_verified" in CompanyAdminUpdate.model_fields
    assert "is_active" in CompanyAdminUpdate.model_fields


@patch("app.repositories.companies.CompanyRepository.get_services", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_phones", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_branches", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_contacts", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_cities", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.update", new_callable=AsyncMock)
def test_update_company_admin(
    mock_update,
    mock_get_by_id,
    mock_cities,
    mock_contacts,
    mock_branches,
    mock_phones,
    mock_services,
    client,
    mock_get_current_user,
):
    """Тест обновления компании админом (is_admin=True)"""
    mock_get_current_user.return_value = {"id": 99, "user_type": UserType.ADMIN}
    mock_update.return_value = None
    mock_get_by_id.return_value = {**UPDATE_COMPANY_MOCK, "user_id": 99}
    mock_cities.return_value = []
    mock_contacts.return_value = []
    mock_branches.return_value = []
    mock_phones.return_value = []
    mock_services.return_value = []

    response = client.patch(
        "/api/companies/1",
        json={"name": "New Name"}
    )

    assert response.status_code == status.HTTP_200_OK
    mock_update.assert_called_once_with(
        ANY, 1, 99, True, exclude={"order_email_notifications"}
    )

# Тест удаления компании (успех)
@pytest.mark.asyncio
async def test_set_verified_resyncs_company_products():
    pool = object()
    repo = MagicMock()
    repo.pool = pool
    repo.update = AsyncMock(return_value=None)
    repo.get_by_id = AsyncMock(return_value={**UPDATE_COMPANY_MOCK, "is_verified": True})
    repo.get_cities = AsyncMock(return_value=[])
    repo.get_contacts = AsyncMock(return_value=[])
    repo.get_branches = AsyncMock(return_value=[])
    repo.get_phones = AsyncMock(return_value=[])
    repo.get_services = AsyncMock(return_value=[])
    service = CompanyService(repo)

    def close_scheduled_task(coro):
        coro.close()
        return None

    with patch(
        "app.services.companies.asyncio.create_task",
        side_effect=close_scheduled_task,
    ) as mock_create_task, patch(
        "app.services.companies.ts_sync.schedule",
        side_effect=close_scheduled_task,
    ) as mock_schedule, patch(
        "app.services.companies.ts_sync.fetch_and_upsert_company",
        new_callable=AsyncMock,
    ) as mock_company_sync, patch(
        "app.services.companies.ts_sync.resync_company_products",
        new_callable=AsyncMock,
    ) as mock_products_resync:
        result = await service.set_verified(1, is_verified=True)

    repo.update.assert_called_once()
    mock_company_sync.assert_called_once_with(pool, 1)
    mock_products_resync.assert_called_once_with(pool, 1)
    assert mock_create_task.call_count == 1
    assert mock_schedule.call_count == 1
    assert result["is_verified"] is True


@pytest.mark.asyncio
async def test_set_priority_updates_company_priority_rank_not_full_resync():
    """set_priority меняет только один int-атрибут в товарах — не должен дёргать
    resync_company_products (удаление+переливка), только точечный update_company_priority_rank."""
    pool = object()
    repo = MagicMock()
    repo.pool = pool
    repo.set_priority_ranks = AsyncMock(return_value=[(1, 2), (2, None)])
    service = CompanyService(repo)

    def close_scheduled_task(coro, name=None):
        coro.close()
        return None

    with patch(
        "app.services.companies.asyncio.create_task",
        side_effect=close_scheduled_task,
    ) as mock_create_task, patch(
        "app.services.companies.ts_sync.schedule",
        side_effect=close_scheduled_task,
    ) as mock_schedule, patch(
        "app.services.companies.ts_sync.fetch_and_upsert_company",
        new_callable=AsyncMock,
    ) as mock_company_sync, patch(
        "app.services.companies.ts_sync.update_company_priority_rank",
        new_callable=AsyncMock,
    ) as mock_update_rank, patch(
        "app.services.companies.ts_sync.resync_company_products",
        new_callable=AsyncMock,
    ) as mock_full_resync:
        await service.set_priority([1])

    repo.set_priority_ranks.assert_awaited_once_with([1])
    assert mock_create_task.call_count == 2
    assert mock_schedule.call_count == 2
    mock_company_sync.assert_any_call(pool, 1)
    mock_company_sync.assert_any_call(pool, 2)
    mock_update_rank.assert_any_call(pool, 1, 2)
    mock_update_rank.assert_any_call(pool, 2, None)
    mock_full_resync.assert_not_called()
    scheduled_names = {call.kwargs.get("name") for call in mock_schedule.call_args_list}
    assert scheduled_names == {
        "update_company_priority_rank:1",
        "update_company_priority_rank:2",
    }


@patch("app.repositories.companies.CompanyRepository.delete", new_callable=AsyncMock)
def test_delete_company_success(mock_delete, client, mock_get_current_user):
    mock_get_current_user.return_value = {"id": 1, "user_type": UserType.COMPANY}
    mock_delete.return_value = 1

    response = client.delete("/api/companies/1")

    assert response.status_code == status.HTTP_204_NO_CONTENT
    mock_delete.assert_called_once()

# Тест загрузки логотипа (успех)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
@patch("app.repositories.companies.CompanyRepository.update", new_callable=AsyncMock)
@patch("app.services.companies.upload_image", new_callable=AsyncMock)
def test_upload_logo_success(
    mock_upload,
    mock_update,
    mock_get_company,
    bucket,
    client,
    mock_get_current_user,
):
    user_id = 1
    mock_get_current_user.return_value = {"id": user_id, "user_type": UserType.COMPANY}
    mock_get_company.return_value = {"id": 1, "user_id": user_id, "logo": "old_logo_url"}
    
    mock_upload.return_value = {
        "public_url": "new_logo_url",
        "variants": {"thumbnail": "new_logo_url_thumb"}
    }
    
    # Имитация файла
    files = {'file': ('test.png', b'test content', 'image/png')}
    
    response = client.post("/api/companies/1/logo", files=files)
    
    assert response.status_code == status.HTTP_200_OK
    assert response.json()["logo_url"] == "new_logo_url"
    assert response.json()["logo_thumbnail"] == "new_logo_url_thumb"
    
    # Старый логотип в бакете остаётся: тот же файл может стоять у другой компании
    bucket.delete_object.assert_not_awaited()
    mock_update.assert_called_once()

# Тест создания компании (админ)
@patch("app.repositories.companies.CompanyRepository.create", new_callable=AsyncMock)
def test_create_company_admin(mock_create, client, mock_get_current_user):
    mock_get_current_user.return_value = {"id": 99, "user_type": UserType.ADMIN}
    mock_create.return_value = 10
    
    response = client.post(
        "/api/companies",
        json={"name": "Admin Company"}
    )
    
    # Admins cannot create companies directly anymore
    assert response.status_code == status.HTTP_403_FORBIDDEN

# Тест прав доступа (чужая компания)
@patch("app.repositories.companies.CompanyRepository.get_by_id", new_callable=AsyncMock)
def test_upload_logo_forbidden(mock_get_company, client, mock_get_current_user):
    owner_id = 2
    user_id = 1
    mock_get_current_user.return_value = {"id": user_id, "user_type": UserType.COMPANY}
    mock_get_company.return_value = {"id": 1, "user_id": owner_id} # Владелец другой
    
    files = {'file': ('test.png', b'test', 'image/png')}
    
    response = client.post("/api/companies/1/logo", files=files)
    
    assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.asyncio
async def test_repo_update_empty_body_checks_ownership():
    """Пустой PATCH не должен отдавать чужую карточку в обход прав на запись."""
    from app.models import CompanyUpdate
    from app.repositories.companies import CompanyForbidden, CompanyRepository

    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=None)  # компания не принадлежит пользователю
    repo = CompanyRepository(pool)

    with pytest.raises(CompanyForbidden):
        await repo.update(CompanyUpdate(), company_id=22, user_id=44, is_admin=False)

    pool.fetchval.assert_awaited_once()


@pytest.mark.asyncio
async def test_repo_update_empty_body_passes_for_owner():
    from app.models import CompanyUpdate
    from app.repositories.companies import CompanyRepository

    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=1)
    repo = CompanyRepository(pool)

    assert await repo.update(CompanyUpdate(), company_id=44, user_id=44, is_admin=False) == 44
