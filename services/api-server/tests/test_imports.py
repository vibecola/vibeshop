"""
Тесты для imports router.

Проверяют:
- Авторизацию (company, admin, specialist, анонимные)
- POST /api/import/validate (с мокированием httpx)
- POST /api/import/apply (202 ответ, job_id в теле)
- GET /api/import/status/{job_id} (доступ к своим jobs, 403 для чужих)
"""
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# Переменные окружения устанавливаются в conftest.py

# Добавляем родительскую директорию в путь
parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

# Мокируем connect_db ДО импорта приложения
mock_pool = MagicMock()
mock_pool.close = AsyncMock()

mock_connection = AsyncMock()
mock_connection.execute.return_value = "1"
mock_acquire = MagicMock()
mock_acquire.__aenter__ = AsyncMock(return_value=mock_connection)
mock_acquire.__aexit__ = AsyncMock(return_value=None)
mock_pool.acquire.return_value = mock_acquire

async def mock_connect_db():
    return mock_pool

# Применяем мок перед импортом app
with patch("app.database.connect_db", mock_connect_db):
    from app.database import get_db_pool
    from app.main import app
    from app.routers.imports import get_company_service
    from app.utils.security import get_current_user

# --- ФИКСТУРЫ ---

mock_redis = MagicMock()
mock_redis.get = AsyncMock(return_value=None)
mock_redis.set = AsyncMock()
mock_redis.delete = AsyncMock()

mock_company_service = MagicMock()
mock_company_service.get_company_by_user_id = AsyncMock(
    return_value={"id": 1, "name": "Test Company"}
)
mock_company_service.get_company_id_by_user_id = AsyncMock(return_value=1)

@pytest.fixture
def client():
    """Создаем тестовый клиент с замоканной БД."""
    app.dependency_overrides[get_db_pool] = lambda request=None: mock_pool
    app.dependency_overrides[get_company_service] = lambda: mock_company_service

    # Патчим Redis
    from app.redis import get_redis
    app.dependency_overrides[get_redis] = lambda request=None: mock_redis

    with patch("app.main.connect_db", mock_connect_db):
        with TestClient(app) as c:
            yield c

    app.dependency_overrides.clear()


# --- ТЕСТОВЫЕ ПОЛЬЗОВАТЕЛИ ---

def _mock_company_user():
    """Пользователь с типом company и company_id = 1"""
    return {
        "id": 10,
        "username": "company_user",
        "user_type": "company",
        "company_id": 1,
    }


def _mock_admin_user():
    """Пользователь с типом admin"""
    return {
        "id": 20,
        "username": "admin_user",
        "user_type": "admin",
    }


def _mock_specialist_user():
    """Пользователь с типом specialist"""
    return {
        "id": 30,
        "username": "specialist_user",
        "user_type": "specialist",
    }


# --- ТЕСТЫ АВТОРИЗАЦИИ: POST /api/import/validate ---

@patch("app.routers.imports.httpx.AsyncClient")
def test_validate_company_success(mock_httpx_client_class, client):
    """Company может валидировать файл, company_id берётся из сессии"""
    app.dependency_overrides[get_current_user] = _mock_company_user

    # Мокируем httpx ответ от syncdb
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"status": "valid", "job_id": "job-123"}

    mock_client = MagicMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    # Подготавливаем файл
    file_content = b"test,data\n1,2"

    response = client.post(
        "/api/import/validate",
        data={"importer_slug": "csv_generic"},
        files={"file": ("test.csv", file_content, "text/csv")},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "valid"
    assert data["job_id"] == "job-123"

    # Проверяем, что был вызван httpx с правильными параметрами
    mock_client.post.assert_called_once()
    call_kwargs = mock_client.post.call_args[1]
    assert call_kwargs["data"]["company_id"] == "1"  # Из сессии, не из формы
    assert call_kwargs["headers"]["X-Admin-Token"] == os.getenv("ADMIN_TOKEN")
    assert call_kwargs["data"]["importer_slug"] == "csv_generic"


@patch("app.routers.imports.httpx.AsyncClient")
def test_validate_admin_with_company_id(mock_httpx_client_class, client):
    """Admin должен передать company_id в форме"""
    app.dependency_overrides[get_current_user] = _mock_admin_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"status": "valid", "job_id": "job-456"}

    mock_client = MagicMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    file_content = b"test,data\n1,2"

    response = client.post(
        "/api/import/validate",
        data={"importer_slug": "csv_generic", "company_id": "5"},
        files={"file": ("test.csv", file_content, "text/csv")},
    )

    assert response.status_code == 200

    # Проверяем, что company_id из формы был использован
    call_kwargs = mock_client.post.call_args[1]
    assert call_kwargs["data"]["company_id"] == "5"
    assert call_kwargs["data"]["importer_slug"] == "csv_generic"


@patch("app.routers.imports.httpx.AsyncClient")
def test_validate_txt_file_support(mock_httpx_client_class, client):
    """Company может валидировать txt файл"""
    app.dependency_overrides[get_current_user] = _mock_company_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"status": "valid", "job_id": "job-txt-123"}

    mock_client = MagicMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    file_content = b"product1\nproduct2\nproduct3"

    response = client.post(
        "/api/import/validate",
        data={"importer_slug": "txt_generic"},
        files={"file": ("products.txt", file_content, "text/plain")},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "valid"
    assert data["job_id"] == "job-txt-123"

    # Проверяем, что файл был передан с правильным content-type
    call_kwargs = mock_client.post.call_args[1]
    assert call_kwargs["data"]["company_id"] == "1"
    assert call_kwargs["data"]["importer_slug"] == "txt_generic"
    # Проверяем, что файл в multipart содержит правильное имя и content-type
    files_data = call_kwargs["files"]
    assert files_data["file"][0] == "products.txt"
    assert files_data["file"][2] == "text/plain"


def test_validate_admin_without_company_id(client):
    """Admin без company_id получает 422"""
    app.dependency_overrides[get_current_user] = _mock_admin_user

    file_content = b"test,data\n1,2"

    response = client.post(
        "/api/import/validate",
        data={"importer_slug": "csv_generic"},
        files={"file": ("test.csv", file_content, "text/csv")},
    )

    assert response.status_code == 403


@patch("app.routers.imports.httpx.AsyncClient")
def test_validate_company_with_company_id_forbidden(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    response = client.post(
        "/api/import/validate",
        data={"importer_slug": "csv_generic", "company_id": "5"},
        files={"file": ("test.csv", b"test,data\n1,2", "text/csv")},
    )

    assert response.status_code == 403
    mock_httpx_client_class.return_value.post.assert_not_called()


def test_validate_specialist_forbidden(client):
    """Specialist не может использовать import"""
    app.dependency_overrides[get_current_user] = _mock_specialist_user

    file_content = b"test,data\n1,2"

    response = client.post(
        "/api/import/validate",
        data={"importer_slug": "csv_generic"},
        files={"file": ("test.csv", file_content, "text/csv")},
    )

    assert response.status_code == 403
    assert "Недостаточно прав" in response.json()["detail"]


def test_validate_unauthorized(client):
    """Анонимный пользователь получает 401"""
    response = client.post(
        "/api/import/validate",
        data={"importer_slug": "csv_generic"},
        files={"file": ("test.csv", b"test", "text/csv")},
    )

    assert response.status_code == 401


@patch("app.routers.imports.httpx.AsyncClient")
def test_cancel_images_company_own_job(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    status_resp = MagicMock()
    status_resp.status_code = 200
    status_resp.json.return_value = {"job_id": "job-123", "company_id": 1}

    cancel_resp = MagicMock()
    cancel_resp.status_code = 200
    cancel_resp.json.return_value = {
        "job_id": "job-123",
        "status": "images_cancelled",
        "cancelled": 5,
        "deleted_stream_entries": 5,
        "image_tasks": {
            "total": 10,
            "uploaded": 3,
            "remaining": 0,
            "pending": 0,
            "running": 0,
            "failed": 2,
            "cancelled": 5,
        },
    }

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=status_resp)
    mock_client.post = AsyncMock(return_value=cancel_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.post("/api/import/jobs/job-123/cancel-images")

    assert response.status_code == 200
    assert response.json()["status"] == "images_cancelled"
    mock_client.post.assert_awaited_once()


@patch("app.routers.imports.httpx.AsyncClient")
def test_cancel_images_company_foreign_job_forbidden(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    status_resp = MagicMock()
    status_resp.status_code = 200
    status_resp.json.return_value = {"job_id": "job-456", "company_id": 99}

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=status_resp)
    mock_client.post = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.post("/api/import/jobs/job-456/cancel-images")

    assert response.status_code == 403
    mock_client.post.assert_not_awaited()


@patch("app.routers.imports.httpx.AsyncClient")
def test_rerun_company_own_job(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    status_resp = MagicMock()
    status_resp.status_code = 200
    status_resp.json.return_value = {"job_id": "job-123", "company_id": 1}

    rerun_resp = MagicMock()
    rerun_resp.status_code = 202
    rerun_resp.json.return_value = {
        "job_id": "job-999",
        "phase": "validate",
        "status": "queued",
    }

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=status_resp)
    mock_client.post = AsyncMock(return_value=rerun_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.post("/api/import/jobs/job-123/rerun")

    assert response.status_code == 202
    assert response.json()["job_id"] == "job-999"
    mock_client.post.assert_awaited_once()
    # Проксируем именно на rerun-эндпоинт importer'а.
    assert mock_client.post.call_args[0][0].endswith("/import/jobs/job-123/rerun")


@patch("app.routers.imports.httpx.AsyncClient")
def test_rerun_company_foreign_job_forbidden(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    status_resp = MagicMock()
    status_resp.status_code = 200
    status_resp.json.return_value = {"job_id": "job-456", "company_id": 99}

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=status_resp)
    mock_client.post = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.post("/api/import/jobs/job-456/rerun")

    assert response.status_code == 403
    mock_client.post.assert_not_awaited()


@patch("app.routers.imports.httpx.AsyncClient")
def test_list_active_uploads_company_scoped(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = [{"job_id": "job-123", "company_id": 1}]

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.get(
        "/api/import/uploads/active?company_id=99&limit=25&offset=5"
    )

    assert response.status_code == 200
    assert response.json()[0]["job_id"] == "job-123"
    call_kwargs = mock_client.get.call_args[1]
    assert call_kwargs["params"] == {"limit": 25, "offset": 5, "company_id": 1}


@patch("app.routers.imports.httpx.AsyncClient")
def test_list_active_uploads_company_uses_lightweight_company_id_lookup(
    mock_httpx_client_class, client
):
    user = _mock_company_user()
    user.pop("company_id")
    app.dependency_overrides[get_current_user] = lambda: user
    mock_company_service.get_company_by_user_id.reset_mock()
    mock_company_service.get_company_id_by_user_id.reset_mock()

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = [{"job_id": "job-123", "company_id": 1}]

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.get("/api/import/uploads/active?limit=25&offset=5")

    assert response.status_code == 200
    mock_company_service.get_company_id_by_user_id.assert_awaited_once_with(10)
    mock_company_service.get_company_by_user_id.assert_not_awaited()
    call_kwargs = mock_client.get.call_args[1]
    assert call_kwargs["params"] == {"limit": 25, "offset": 5, "company_id": 1}


@patch("app.routers.imports.httpx.AsyncClient")
def test_list_completed_uploads_admin_filter(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_admin_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = [{"job_id": "job-456", "company_id": 5}]

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.get("/api/import/uploads/completed?company_id=5")

    assert response.status_code == 200
    call_kwargs = mock_client.get.call_args[1]
    assert call_kwargs["params"] == {"limit": 100, "offset": 0, "company_id": 5}


@patch("app.routers.imports.httpx.AsyncClient")
def test_list_company_importers_admin_uses_path_company_id(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_admin_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"company_id": 42, "importers": ["xlsx", "lighttech"]}

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.get("/api/import/companies/42/importers")

    assert response.status_code == 200
    assert response.json() == {"company_id": 42, "importers": ["xlsx", "lighttech"]}
    call_args = mock_client.get.call_args[0]
    assert call_args[0].endswith("/import/companies/42/importers")


@patch("app.routers.imports.httpx.AsyncClient")
def test_list_my_company_importers_company_uses_own_company_id(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"company_id": 1, "importers": ["xlsx"]}

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.get("/api/import/companies/importers")

    assert response.status_code == 200
    assert response.json() == {"company_id": 1, "importers": ["xlsx"]}
    call_args = mock_client.get.call_args[0]
    assert call_args[0].endswith("/import/companies/1/importers")


def test_list_company_importers_company_forbidden_on_admin_path(client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    response = client.get("/api/import/companies/42/importers")

    assert response.status_code == 403


def test_list_my_company_importers_specialist_forbidden(client):
    app.dependency_overrides[get_current_user] = _mock_specialist_user

    response = client.get("/api/import/companies/importers")

    assert response.status_code == 403


@patch("app.routers.imports.httpx.AsyncClient")
def test_set_company_custom_importer_admin(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_admin_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"company_id": 42, "importers": ["xlsx", "lighttech"]}

    mock_client = MagicMock()
    mock_client.put = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.put(
        "/api/import/admin/companies/42/custom-importer",
        json={"importer_slug": "lighttech"},
    )

    assert response.status_code == 200
    assert response.json()["importers"] == ["xlsx", "lighttech"]
    call_args = mock_client.put.call_args[0]
    call_kwargs = mock_client.put.call_args[1]
    assert call_args[0].endswith("/import/admin/companies/42/custom-importer")
    assert call_kwargs["json"] == {"importer_slug": "lighttech"}
    assert call_kwargs["headers"]["X-Admin-Token"] == os.getenv("ADMIN_TOKEN")


def test_set_company_custom_importer_company_forbidden(client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    response = client.put(
        "/api/import/admin/companies/42/custom-importer",
        json={"importer_slug": "lighttech"},
    )

    assert response.status_code == 403


@patch("app.routers.imports.httpx.AsyncClient")
def test_delete_company_custom_importer_admin(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_admin_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"company_id": 42, "importers": ["xlsx"]}

    mock_client = MagicMock()
    mock_client.delete = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.delete("/api/import/admin/companies/42/custom-importer")

    assert response.status_code == 200
    assert response.json() == {"company_id": 42, "importers": ["xlsx"]}
    call_args = mock_client.delete.call_args[0]
    assert call_args[0].endswith("/import/admin/companies/42/custom-importer")


@patch("app.routers.imports.httpx.AsyncClient")
def test_grant_company_importer_access_admin(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_admin_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "company_id": 42,
        "importers": ["xlsx", "apphome_commerceml"],
    }
    mock_client = MagicMock()
    mock_client.put = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.put(
        "/api/import/admin/companies/42/importers/apphome_commerceml/access"
    )

    assert response.status_code == 200
    call_args = mock_client.put.call_args[0]
    assert call_args[0].endswith(
        "/import/admin/companies/42/importers/apphome_commerceml/access"
    )


@patch("app.routers.imports.httpx.AsyncClient")
def test_archive_upload_company_own_job(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    status_resp = MagicMock()
    status_resp.status_code = 200
    status_resp.json.return_value = {"job_id": "job-123", "company_id": 1}

    archive_resp = MagicMock()
    archive_resp.status_code = 200
    archive_resp.json.return_value = {"job_id": "job-123", "archived_at": "now"}

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=status_resp)
    mock_client.post = AsyncMock(return_value=archive_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.post("/api/import/uploads/job-123/archive")

    assert response.status_code == 200
    assert response.json()["job_id"] == "job-123"
    mock_client.post.assert_awaited_once()


@patch("app.routers.imports.httpx.AsyncClient")
def test_delete_job_company_own_job(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    status_resp = MagicMock()
    status_resp.status_code = 200
    status_resp.json.return_value = {"job_id": "job-123", "company_id": 1}

    delete_resp = MagicMock()
    delete_resp.status_code = 200
    delete_resp.json.return_value = {
        "job_id": "job-123",
        "deleted_from_db": True,
        "deleted_stream_entries": 1,
        "deleted_file": True,
    }

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=status_resp)
    mock_client.delete = AsyncMock(return_value=delete_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.delete("/api/import/jobs/job-123")

    assert response.status_code == 200
    assert response.json()["deleted_from_db"] is True
    mock_client.delete.assert_awaited_once()


# --- ТЕСТЫ АВТОРИЗАЦИИ: POST /api/import/apply ---

@patch("app.routers.imports.httpx.AsyncClient")
def test_apply_company_success(mock_httpx_client_class, client):
    """Company может применять импорт, company_id из сессии"""
    app.dependency_overrides[get_current_user] = _mock_company_user

    mock_resp = MagicMock()
    mock_resp.status_code = 202
    mock_resp.json.return_value = {"job_id": "job-123", "status": "pending"}

    status_resp = MagicMock()
    status_resp.status_code = 200
    status_resp.json.return_value = {"job_id": "job-123", "company_id": 1}

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=status_resp)
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.post(
        "/api/import/apply",
        json={"job_id": "job-123"},
    )

    assert response.status_code == 202
    data = response.json()
    assert data["job_id"] == "job-123"
    assert data["status"] == "pending"

    # Проверяем, что company_id из сессии был отправлен в syncdb
    call_kwargs = mock_client.post.call_args[1]
    assert call_kwargs["data"]["job_id"] == "job-123"
    assert call_kwargs["data"]["delete_missing"] == "true"


@patch("app.routers.imports.httpx.AsyncClient")
def test_apply_company_ignores_body_company_id(mock_httpx_client_class, client):
    """Company не может передать чужой company_id через body"""
    app.dependency_overrides[get_current_user] = _mock_company_user

    mock_resp = MagicMock()
    mock_resp.status_code = 202

    status_resp = MagicMock()
    status_resp.status_code = 200
    status_resp.json.return_value = {"job_id": "job-123", "company_id": 1}

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=status_resp)
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.post(
        "/api/import/apply",
        json={"job_id": "job-123", "company_id": 99},  # Пытается передать чужой ID
    )

    assert response.status_code == 202

    # Проверяем, что используется company_id из сессии (1), а не из body (99)
    call_kwargs = mock_client.post.call_args[1]
    assert "company_id" not in call_kwargs["data"]
    assert call_kwargs["data"]["delete_missing"] == "true"


@patch("app.routers.imports.httpx.AsyncClient")
def test_apply_admin_with_company_id(mock_httpx_client_class, client):
    """Admin может применять импорт для любой компании"""
    app.dependency_overrides[get_current_user] = _mock_admin_user

    mock_resp = MagicMock()
    mock_resp.status_code = 202

    status_resp = MagicMock()
    status_resp.status_code = 200
    status_resp.json.return_value = {"job_id": "job-456", "company_id": 5}

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=status_resp)
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.post(
        "/api/import/apply",
        json={"job_id": "job-456", "company_id": 5},
    )

    assert response.status_code == 202

    call_kwargs = mock_client.post.call_args[1]
    assert call_kwargs["data"]["job_id"] == "job-456"
    assert call_kwargs["data"]["delete_missing"] == "true"


def test_apply_admin_without_company_id(client):
    """Admin без company_id получает 422"""
    app.dependency_overrides[get_current_user] = _mock_admin_user

    response = client.post(
        "/api/import/apply",
        json={"job_id": "job-456"},
    )

    assert response.status_code == 422


def test_apply_specialist_forbidden(client):
    """Specialist не может использовать import"""
    app.dependency_overrides[get_current_user] = _mock_specialist_user

    response = client.post(
        "/api/import/apply",
        json={"job_id": "job-123"},
    )

    assert response.status_code == 403


def test_apply_unauthorized(client):
    """Анонимный пользователь получает 401"""
    response = client.post(
        "/api/import/apply",
        json={"job_id": "job-123"},
    )

    assert response.status_code == 401


# --- ТЕСТЫ АВТОРИЗАЦИИ: GET /api/import/status/{job_id} ---

@patch("app.routers.imports.httpx.AsyncClient")
def test_status_company_own_job(mock_httpx_client_class, client):
    """Company видит статус своего job"""
    app.dependency_overrides[get_current_user] = _mock_company_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "job_id": "job-123",
        "status": "running",
        "progress": 50,
        "phase": "importing_products",
        "stats": None,
        "error": None,
        "company_id": 1,  # Совпадает с company_id пользователя
    }

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.get("/api/import/status/job-123")

    assert response.status_code == 200
    data = response.json()
    assert data["job_id"] == "job-123"
    assert data["status"] == "running"
    assert data["progress"] == 50
    assert data["phase"] == "importing_products"


@patch("app.routers.imports.httpx.AsyncClient")
def test_status_company_foreign_job_forbidden(mock_httpx_client_class, client):
    """Company не видит чужой job (403)"""
    app.dependency_overrides[get_current_user] = _mock_company_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "job_id": "job-456",
        "status": "done",
        "company_id": 99,  # Чужая компания
    }

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.get("/api/import/status/job-456")

    assert response.status_code == 403
    assert "доступа" in response.json()["detail"]


@patch("app.routers.imports.httpx.AsyncClient")
def test_status_admin_any_job(mock_httpx_client_class, client):
    """Admin видит статус любого job"""
    app.dependency_overrides[get_current_user] = _mock_admin_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "job_id": "job-999",
        "status": "failed",
        "progress": 30,
        "phase": "downloading_images",
        "error": "Network timeout",
        "company_id": 999,
    }

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.get("/api/import/status/job-999")

    assert response.status_code == 200
    data = response.json()
    assert data["company_id"] == 999


@patch("app.routers.imports.httpx.AsyncClient")
def test_status_job_not_found(mock_httpx_client_class, client):
    """Job не найден — 404"""
    app.dependency_overrides[get_current_user] = _mock_admin_user

    mock_resp = MagicMock()
    mock_resp.status_code = 404

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.get("/api/import/status/nonexistent-job")

    assert response.status_code == 404


def test_status_specialist_forbidden(client):
    """Specialist не может получить статус"""
    app.dependency_overrides[get_current_user] = _mock_specialist_user

    response = client.get("/api/import/status/job-123")

    assert response.status_code == 403


def test_status_unauthorized(client):
    """Анонимный пользователь получает 401"""
    response = client.get("/api/import/status/job-123")

    assert response.status_code == 401


# --- ТЕСТЫ: ОШИБКИ СОЕДИНЕНИЯ С SYNCDB ---

@patch("app.routers.imports.httpx.AsyncClient")
def test_validate_syncdb_connection_error(mock_httpx_client_class, client):
    """Ошибка соединения с syncdb при validate"""
    import httpx as httpx_module

    app.dependency_overrides[get_current_user] = _mock_company_user

    mock_client = MagicMock()
    mock_client.post = AsyncMock(
        side_effect=httpx_module.RequestError("Connection refused")
    )
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    file_content = b"test,data\n1,2"

    response = client.post(
        "/api/import/validate",
        data={"importer_slug": "csv_generic"},
        files={"file": ("test.csv", file_content, "text/csv")},
    )

    assert response.status_code == 502


@patch("app.routers.imports.httpx.AsyncClient")
def test_validate_custom_importer_server_error_reports_importer(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    mock_resp = MagicMock()
    mock_resp.status_code = 500
    mock_resp.text = "LightTechParserError: invalid file shape"

    mock_client = MagicMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.post(
        "/api/import/validate",
        data={"importer_slug": "lighttech"},
        files={"file": ("catalog.xlsx", b"test", "application/octet-stream")},
    )

    assert response.status_code == 502
    assert response.json()["detail"] == (
        "Ошибка импортера 'lighttech'. "
        "Сервис импорта не смог обработать файл этим импортером."
    )


@patch("app.routers.imports.httpx.AsyncClient")
def test_apply_syncdb_connection_error(mock_httpx_client_class, client):
    """Ошибка соединения с syncdb при apply"""
    import httpx as httpx_module

    app.dependency_overrides[get_current_user] = _mock_company_user

    mock_client = MagicMock()
    mock_client.get = AsyncMock(
        side_effect=httpx_module.RequestError("Connection refused")
    )
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.post(
        "/api/import/apply",
        json={"job_id": "job-123"},
    )

    assert response.status_code == 502


# --- ТЕСТЫ: ИСТОЧНИКИ ФИДОВ (автовыгрузка по URL) ---

@patch("app.routers.imports.httpx.AsyncClient")
def test_list_feeds_company_scoped(mock_httpx_client_class, client):
    """Company видит фиды только своей компании, cid берётся из сессии."""
    app.dependency_overrides[get_current_user] = _mock_company_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "company_id": 1,
        "feeds": [{"id": "feed-1", "company_id": 1, "url": "https://x/feed.yml"}],
    }

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.get("/api/import/companies/feeds")

    assert response.status_code == 200
    assert response.json()["feeds"][0]["id"] == "feed-1"
    call_args = mock_client.get.call_args[0]
    assert call_args[0].endswith("/import/companies/1/feeds")


def test_list_feeds_specialist_forbidden(client):
    app.dependency_overrides[get_current_user] = _mock_specialist_user
    response = client.get("/api/import/companies/feeds")
    assert response.status_code == 403


def test_list_feeds_admin_forbidden(client):
    """Фиды — company-only: даже admin получает 403."""
    app.dependency_overrides[get_current_user] = _mock_admin_user
    response = client.get("/api/import/companies/feeds")
    assert response.status_code == 403


@patch("app.routers.imports.httpx.AsyncClient")
def test_create_feed_company(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    mock_resp = MagicMock()
    mock_resp.status_code = 201
    mock_resp.json.return_value = {"id": "feed-9", "company_id": 1, "enabled": True}

    mock_client = MagicMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.post(
        "/api/import/companies/feeds",
        json={"url": "https://x/feed.yml", "interval_hours": 6, "delete_missing": False},
    )

    assert response.status_code == 201
    assert response.json()["id"] == "feed-9"
    call_args = mock_client.post.call_args[0]
    call_kwargs = mock_client.post.call_args[1]
    assert call_args[0].endswith("/import/companies/1/feeds")
    assert call_kwargs["json"]["url"] == "https://x/feed.yml"
    assert call_kwargs["json"]["interval_hours"] == 6
    assert call_kwargs["json"]["delete_missing"] is False
    assert call_kwargs["json"]["enabled"] is True


@patch("app.routers.imports.httpx.AsyncClient")
def test_sync_feed_company_own(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    list_resp = MagicMock()
    list_resp.status_code = 200
    list_resp.json.return_value = {"company_id": 1, "feeds": [{"id": "feed-1"}]}

    sync_resp = MagicMock()
    sync_resp.status_code = 200
    sync_resp.json.return_value = {"id": "feed-1", "last_sync_status": "running"}

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=list_resp)
    mock_client.post = AsyncMock(return_value=sync_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.post("/api/import/feeds/feed-1/sync")

    assert response.status_code == 200
    assert response.json()["last_sync_status"] == "running"
    mock_client.post.assert_awaited_once()


@patch("app.routers.imports.httpx.AsyncClient")
def test_sync_feed_foreign_forbidden(mock_httpx_client_class, client):
    """Фид не принадлежит компании пользователя — 404, sync не вызывается."""
    app.dependency_overrides[get_current_user] = _mock_company_user

    list_resp = MagicMock()
    list_resp.status_code = 200
    list_resp.json.return_value = {"company_id": 1, "feeds": [{"id": "feed-1"}]}

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=list_resp)
    mock_client.post = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.post("/api/import/feeds/feed-999/sync")

    assert response.status_code == 404
    mock_client.post.assert_not_awaited()


@patch("app.routers.imports.httpx.AsyncClient")
def test_delete_feed_company_own(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    list_resp = MagicMock()
    list_resp.status_code = 200
    list_resp.json.return_value = {"company_id": 1, "feeds": [{"id": "feed-1"}]}

    del_resp = MagicMock()
    del_resp.status_code = 204

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=list_resp)
    mock_client.delete = AsyncMock(return_value=del_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client

    response = client.delete("/api/import/feeds/feed-1")

    assert response.status_code == 204
    mock_client.delete.assert_awaited_once()


# --- ТЕСТЫ: GET /api/import/admin/importers/companies ---


def _importers_client(rows, briefs=None, brief_error=None):
    """Мок syncdb с ответом списка компаний и репозиторий подписей."""
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {"companies": rows}

    http_client = MagicMock()
    http_client.get = AsyncMock(return_value=resp)
    http_client.__aenter__ = AsyncMock(return_value=http_client)
    http_client.__aexit__ = AsyncMock(return_value=None)

    repo = MagicMock()
    if brief_error is not None:
        repo.get_brief_by_ids = AsyncMock(side_effect=brief_error)
    else:
        repo.get_brief_by_ids = AsyncMock(return_value=briefs or [])
    return http_client, repo


@patch("app.routers.imports.httpx.AsyncClient")
def test_companies_with_importers_attaches_names(mock_httpx_client_class, client):
    """Названия приклеиваются здесь: catalog-importer схему mydb не видит."""
    from app.routers.imports import get_company_repository

    app.dependency_overrides[get_current_user] = _mock_admin_user

    http_client, repo = _importers_client(
        [
            {"company_id": 7, "custom_importer_slug": "mtmltd", "access_slugs": []},
            {"company_id": 9, "custom_importer_slug": None, "access_slugs": ["tilda"]},
        ],
        briefs=[
            {"id": 7, "name": "МТМ", "logo": "logo.png", "logo_thumbnail": None},
        ],
    )
    mock_httpx_client_class.return_value = http_client
    app.dependency_overrides[get_company_repository] = lambda: repo

    response = client.get("/api/import/admin/importers/companies")

    assert response.status_code == 200
    rows = response.json()["companies"]
    assert rows[0]["company"]["name"] == "МТМ"
    # Компанию удалили, настройка импорта осталась: строку не прячем и имя не
    # выдумываем — по ней и видно, что настройку пора убрать.
    assert rows[1]["company"] is None
    repo.get_brief_by_ids.assert_awaited_once_with([7, 9])

    del app.dependency_overrides[get_company_repository]


@patch("app.routers.imports.httpx.AsyncClient")
def test_companies_with_importers_survives_brief_failure(
    mock_httpx_client_class,
    client,
):
    """Сбой запроса подписей отдаёт список без имён, а не 500."""
    from app.routers.imports import get_company_repository

    app.dependency_overrides[get_current_user] = _mock_admin_user

    http_client, repo = _importers_client(
        [{"company_id": 7, "custom_importer_slug": "mtmltd", "access_slugs": []}],
        brief_error=RuntimeError("db down"),
    )
    mock_httpx_client_class.return_value = http_client
    app.dependency_overrides[get_company_repository] = lambda: repo

    response = client.get("/api/import/admin/importers/companies")

    assert response.status_code == 200
    rows = response.json()["companies"]
    assert rows[0]["custom_importer_slug"] == "mtmltd"
    assert "company" not in rows[0]

    del app.dependency_overrides[get_company_repository]


@patch("app.routers.imports.httpx.AsyncClient")
def test_companies_with_importers_denies_company(mock_httpx_client_class, client):
    """Раздел админский: список чужих настроек компании не отдаём."""
    app.dependency_overrides[get_current_user] = _mock_company_user

    http_client, _ = _importers_client([])
    mock_httpx_client_class.return_value = http_client

    response = client.get("/api/import/admin/importers/companies")

    assert response.status_code == 403
    http_client.get.assert_not_awaited()


@patch("app.routers.imports.httpx.AsyncClient")
def test_importers_registry_denies_company(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    http_client, _ = _importers_client([])
    mock_httpx_client_class.return_value = http_client

    response = client.get("/api/import/importers")

    assert response.status_code == 403
    http_client.get.assert_not_awaited()


# --- ТЕСТЫ: ПРАВИЛА ИСТОЧНИКА (NEC-547) ---

def _mock_syncdb(mock_httpx_client_class, *, method: str, status_code: int, body: dict):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = body

    mock_client = MagicMock()
    setattr(mock_client, method, AsyncMock(return_value=resp))
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client
    return mock_client


@patch("app.routers.imports.httpx.AsyncClient")
def test_admin_reads_rule_suggestions(mock_httpx_client_class, client):
    """Подсказку читает админ: правило ставит он, а не компания."""
    app.dependency_overrides[get_current_user] = _mock_admin_user
    mock_client = _mock_syncdb(
        mock_httpx_client_class,
        method="get",
        status_code=200,
        body={
            "feed_source_id": "f-1",
            "current_rules": {},
            "reason": None,
            "suggestions": [
                {
                    "rules": {"price_from_descr": {"pattern": "from_amount"}},
                    "total": 223,
                    "with_price_now": 79,
                    "with_price_after": 202,
                    "adds": 123,
                    "still_without_price": 21,
                    "samples": [],
                }
            ],
        },
    )

    response = client.get("/api/import/admin/feeds/f-1/rule-suggestions")

    assert response.status_code == 200
    assert response.json()["suggestions"][0]["adds"] == 123
    assert mock_client.get.call_args[0][0].endswith("/import/feeds/f-1/rule-suggestions")


def test_rule_suggestions_are_admin_only(client):
    app.dependency_overrides[get_current_user] = _mock_company_user
    response = client.get("/api/import/admin/feeds/f-1/rule-suggestions")
    assert response.status_code == 403


@patch("app.routers.imports.httpx.AsyncClient")
def test_admin_saves_a_rule_on_a_feed(mock_httpx_client_class, client):
    app.dependency_overrides[get_current_user] = _mock_admin_user
    rules = {"price_from_descr": {"pattern": "from_amount"}}
    mock_client = _mock_syncdb(
        mock_httpx_client_class,
        method="patch",
        status_code=200,
        body={"id": "f-1", "rules": rules},
    )

    response = client.patch("/api/import/admin/feeds/f-1/rules", json={"rules": rules})

    assert response.status_code == 200
    assert mock_client.patch.call_args[0][0].endswith("/import/feeds/f-1")
    assert mock_client.patch.call_args.kwargs["json"] == {"rules": rules}


def test_saving_a_rule_is_admin_only(client):
    """Компания правило не трогает: она видит результат, а не настройку."""
    app.dependency_overrides[get_current_user] = _mock_company_user
    response = client.patch("/api/import/admin/feeds/f-1/rules", json={"rules": {}})
    assert response.status_code == 403


# --- ТЕСТЫ: ПРОБА ССЫЛКИ (NEC-545) ---
#
# Единственная ручка раздела без последствий: экран зовёт её ДО создания
# источника, а значит имеет право звать сколько угодно раз. Сегодня узнать то
# же самое можно только создав источник и дождавшись прогона — так и появились
# девять фидов на один магазин у компании 41.


def _probe_client(mock_httpx_client_class, payload, status_code=200):
    mock_resp = MagicMock()
    mock_resp.status_code = status_code
    mock_resp.json.return_value = payload

    mock_client = MagicMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    mock_httpx_client_class.return_value = mock_client
    return mock_client


@patch("app.routers.imports.httpx.AsyncClient")
def test_probe_feed_company_scoped(mock_httpx_client_class, client):
    """Компанию берём из сессии: в теле её нет и быть не должно."""
    app.dependency_overrides[get_current_user] = _mock_company_user
    mock_client = _probe_client(
        mock_httpx_client_class,
        {"url": "https://x/feed.yml", "reason": None, "products": 202},
    )

    response = client.post(
        "/api/import/companies/feeds/probe", json={"url": "https://x/feed.yml"}
    )

    assert response.status_code == 200
    assert response.json()["products"] == 202
    assert mock_client.post.call_args[0][0].endswith("/import/companies/1/feeds/probe")


def test_probe_feed_specialist_forbidden(client):
    app.dependency_overrides[get_current_user] = _mock_specialist_user
    response = client.post(
        "/api/import/companies/feeds/probe", json={"url": "https://x/feed.yml"}
    )
    assert response.status_code == 403


@patch("app.routers.imports.httpx.AsyncClient")
def test_probe_feed_admin_names_the_company(mock_httpx_client_class, client):
    """У админского адреса компания в пути: сессии компании у админа нет."""
    app.dependency_overrides[get_current_user] = _mock_admin_user
    mock_client = _probe_client(
        mock_httpx_client_class, {"url": "https://x/feed.yml", "reason": None}
    )

    response = client.post(
        "/api/import/admin/companies/77/feeds/probe",
        json={"url": "https://x/feed.yml"},
    )

    assert response.status_code == 200
    assert mock_client.post.call_args[0][0].endswith("/import/companies/77/feeds/probe")


def test_probe_feed_admin_route_is_admin_only(client):
    app.dependency_overrides[get_current_user] = _mock_company_user
    response = client.post(
        "/api/import/admin/companies/77/feeds/probe",
        json={"url": "https://x/feed.yml"},
    )
    assert response.status_code == 403
