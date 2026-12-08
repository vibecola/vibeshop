"""
Тесты для публичных роутов маппинга категорий (imports router).

Проверяют:
- GET  /api/import/companies/category-mappings — проксирование с resolved company_id
- POST /api/import/companies/category-mappings — валидация target_category_id до проксирования
- DELETE /api/import/companies/category-mappings/{id} — company-скоуп в пути importer'а
- GET  /api/import/category-tree — id + полный путь из своей БД
"""

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

# Мокируем connect_db ДО импорта приложения
mock_pool = MagicMock()
mock_pool.close = AsyncMock()


async def mock_connect_db():
    return mock_pool


with patch("app.database.connect_db", mock_connect_db):
    from app.database import get_db_pool
    from app.main import app
    from app.routers.imports import (
        get_category_repository,
        get_company_service,
        get_import_category_service,
    )
    from app.utils.security import get_current_user, get_current_user_optional


# --- Фикстуры ---

mock_company_service = MagicMock()
mock_company_service.get_company_id_by_user_id = AsyncMock(return_value=1)

mock_category_repo = MagicMock()


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda request=None: mock_pool
    app.dependency_overrides[get_company_service] = lambda: mock_company_service
    app.dependency_overrides[get_category_repository] = lambda: mock_category_repo

    from app.redis import get_redis

    mock_redis = MagicMock()
    mock_redis.get = AsyncMock(return_value=None)
    app.dependency_overrides[get_redis] = lambda request=None: mock_redis

    with patch("app.main.connect_db", mock_connect_db):
        with TestClient(app) as c:
            yield c

    app.dependency_overrides.clear()
    mock_category_repo.reset_mock()


def _mock_company_user():
    return {"id": 10, "user_type": "company", "company_id": 1}


def _mock_specialist_user():
    return {"id": 30, "user_type": "specialist"}


def _syncdb_client(mock_resp):
    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_client.delete = AsyncMock(return_value=mock_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)
    return mock_client


# --- GET list ---


@patch("app.routers.imports.httpx.AsyncClient")
def test_list_mappings_company(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"company_id": 1, "mappings": []}
    mock_client = _syncdb_client(mock_resp)
    mock_httpx.return_value = mock_client

    response = client.get(
        "/api/import/companies/category-mappings",
        params={"unmapped": "true", "limit": 50, "offset": 10},
    )

    assert response.status_code == 200
    assert response.json() == {"company_id": 1, "mappings": []}

    mock_client.get.assert_called_once()
    called_url = mock_client.get.call_args[0][0]
    assert called_url.endswith("/import/companies/1/category-mappings")
    params = mock_client.get.call_args[1]["params"]
    assert params["unmapped"] is True
    assert params["limit"] == 50
    assert params["offset"] == 10


def test_list_mappings_specialist_forbidden(client):
    app.dependency_overrides[get_current_user] = _mock_specialist_user
    response = client.get("/api/import/companies/category-mappings")
    assert response.status_code == 403


@patch("app.routers.imports.httpx.AsyncClient")
def test_upsert_specialist_forbidden(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _mock_specialist_user
    mock_category_repo.get_merge_state = AsyncMock()
    mock_client = _syncdb_client(MagicMock())
    mock_httpx.return_value = mock_client

    response = client.post(
        "/api/import/companies/category-mappings",
        json={"source_path": "Мебель/Диваны", "target_category_id": 42},
    )

    assert response.status_code == 403
    mock_category_repo.get_merge_state.assert_not_called()
    mock_client.post.assert_not_called()


@patch("app.routers.imports.httpx.AsyncClient")
def test_delete_specialist_forbidden(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _mock_specialist_user
    mock_client = _syncdb_client(MagicMock())
    mock_httpx.return_value = mock_client

    response = client.delete("/api/import/companies/category-mappings/7")

    assert response.status_code == 403
    mock_client.delete.assert_not_called()


# --- POST upsert ---


@patch("app.routers.imports.httpx.AsyncClient")
def test_upsert_valid_target_proxies(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _mock_company_user
    mock_category_repo.get_merge_state = AsyncMock(return_value={"merged_into_id": None})

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"id": 5, "target_category_id": 42}
    mock_client = _syncdb_client(mock_resp)
    mock_httpx.return_value = mock_client

    response = client.post(
        "/api/import/companies/category-mappings",
        json={"source_path": "Мебель/Диваны", "target_category_id": 42},
    )

    assert response.status_code == 200
    mock_category_repo.get_merge_state.assert_awaited_once_with(42)
    mock_client.post.assert_called_once()
    called_url = mock_client.post.call_args[0][0]
    assert called_url.endswith("/import/companies/1/category-mappings")
    body = mock_client.post.call_args[1]["json"]
    assert body == {"source_path": "Мебель/Диваны", "target_category_id": 42}


@patch("app.routers.imports.httpx.AsyncClient")
def test_upsert_tombstone_target_rejected(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _mock_company_user
    mock_category_repo.get_merge_state = AsyncMock(return_value={"merged_into_id": 99})
    mock_client = _syncdb_client(MagicMock())
    mock_httpx.return_value = mock_client

    response = client.post(
        "/api/import/companies/category-mappings",
        json={"source_path": "Мебель/Диваны", "target_category_id": 42},
    )

    assert response.status_code == 400
    mock_client.post.assert_not_called()


@patch("app.routers.imports.httpx.AsyncClient")
def test_upsert_nonexistent_target_rejected(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _mock_company_user
    mock_category_repo.get_merge_state = AsyncMock(return_value=None)
    mock_client = _syncdb_client(MagicMock())
    mock_httpx.return_value = mock_client

    response = client.post(
        "/api/import/companies/category-mappings",
        json={"source_path": "Мебель/Диваны", "target_category_id": 777},
    )

    assert response.status_code == 422
    mock_client.post.assert_not_called()


@patch("app.routers.imports.httpx.AsyncClient")
def test_upsert_null_target_skips_validation(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _mock_company_user
    mock_category_repo.get_merge_state = AsyncMock()

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"id": 5, "target_category_id": None}
    mock_client = _syncdb_client(mock_resp)
    mock_httpx.return_value = mock_client

    response = client.post(
        "/api/import/companies/category-mappings",
        json={"source_path": "Мебель/Диваны", "target_category_id": None},
    )

    assert response.status_code == 200
    mock_category_repo.get_merge_state.assert_not_called()
    mock_client.post.assert_called_once()
    body = mock_client.post.call_args[1]["json"]
    assert body["target_category_id"] is None


# --- DELETE ---


@patch("app.routers.imports.httpx.AsyncClient")
def test_delete_mapping_company_scoped(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _mock_company_user

    mock_resp = MagicMock()
    mock_resp.status_code = 204
    mock_client = _syncdb_client(mock_resp)
    mock_httpx.return_value = mock_client

    response = client.delete("/api/import/companies/category-mappings/7")

    assert response.status_code == 204
    mock_client.delete.assert_called_once()
    called_url = mock_client.delete.call_args[0][0]
    assert called_url.endswith("/import/companies/1/category-mappings/7")


# --- Category tree ---


def test_category_tree_builds_full_paths(client):
    app.dependency_overrides[get_current_user] = _mock_company_user
    mock_category_repo.get_all = AsyncMock(
        return_value=[
            {"id": 1, "name": "Мебель", "parent_id": None},
            {"id": 2, "name": "Диваны", "parent_id": 1},
            {"id": 3, "name": "Угловые", "parent_id": 2},
        ]
    )

    response = client.get("/api/import/category-tree")

    assert response.status_code == 200
    data = response.json()
    by_id = {item["id"]: item["path"] for item in data}
    assert by_id[1] == "Мебель"
    assert by_id[2] == "Мебель / Диваны"
    assert by_id[3] == "Мебель / Диваны / Угловые"


def test_category_tree_cycle_guard(client):
    app.dependency_overrides[get_current_user] = _mock_company_user
    # Битые данные: 1→2→1 цикл. Не должно зациклиться.
    mock_category_repo.get_all = AsyncMock(
        return_value=[
            {"id": 1, "name": "A", "parent_id": 2},
            {"id": 2, "name": "B", "parent_id": 1},
        ]
    )

    response = client.get("/api/import/category-tree")

    assert response.status_code == 200
    assert len(response.json()) == 2


# --- Admin: та же очередь, но по company_id из пути ---


def _mock_admin_user():
    return {"id": 99, "user_type": "admin"}


@patch("app.routers.imports.httpx.AsyncClient")
def test_admin_list_mappings_uses_path_company_id(mock_httpx, client):
    """Админ разбирает очередь чужой компании — company_id берётся из пути."""
    app.dependency_overrides[get_current_user_optional] = _mock_admin_user

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"company_id": 7, "mappings": []}
    mock_client = _syncdb_client(mock_resp)
    mock_httpx.return_value = mock_client

    response = client.get(
        "/api/import/admin/companies/7/category-mappings",
        params={"limit": 500},
    )

    assert response.status_code == 200
    called_url = mock_client.get.call_args[0][0]
    assert called_url.endswith("/import/companies/7/category-mappings")
    assert mock_client.get.call_args[1]["params"]["limit"] == 500


def test_admin_list_mappings_company_forbidden(client):
    """Компании админский путь закрыт — свой скоуп у неё отдельный."""
    app.dependency_overrides[get_current_user_optional] = _mock_company_user
    response = client.get("/api/import/admin/companies/7/category-mappings")
    assert response.status_code == 403


@patch("app.routers.imports.httpx.AsyncClient")
def test_admin_upsert_validates_target_before_proxy(mock_httpx, client):
    app.dependency_overrides[get_current_user_optional] = _mock_admin_user
    mock_category_repo.get_merge_state = AsyncMock(return_value={"merged_into_id": None})

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"id": 5, "target_category_id": 42}
    mock_client = _syncdb_client(mock_resp)
    mock_httpx.return_value = mock_client

    response = client.post(
        "/api/import/admin/companies/7/category-mappings",
        json={"source_path": "Мебель/Диваны", "target_category_id": 42},
    )

    assert response.status_code == 200
    mock_category_repo.get_merge_state.assert_awaited_once_with(42)
    called_url = mock_client.post.call_args[0][0]
    assert called_url.endswith("/import/companies/7/category-mappings")


@patch("app.routers.imports.httpx.AsyncClient")
def test_admin_upsert_tombstone_target_rejected(mock_httpx, client):
    app.dependency_overrides[get_current_user_optional] = _mock_admin_user
    mock_category_repo.get_merge_state = AsyncMock(return_value={"merged_into_id": 99})
    mock_client = _syncdb_client(MagicMock())
    mock_httpx.return_value = mock_client

    response = client.post(
        "/api/import/admin/companies/7/category-mappings",
        json={"source_path": "Мебель/Диваны", "target_category_id": 42},
    )

    assert response.status_code == 400
    mock_client.post.assert_not_called()


@patch("app.routers.imports.httpx.AsyncClient")
def test_admin_upsert_null_target_skips_validation(mock_httpx, client):
    """Снятие связи (target=null) — валидировать нечего, но проксировать надо."""
    app.dependency_overrides[get_current_user_optional] = _mock_admin_user
    mock_category_repo.get_merge_state = AsyncMock()

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"id": 5, "target_category_id": None}
    mock_client = _syncdb_client(mock_resp)
    mock_httpx.return_value = mock_client

    response = client.post(
        "/api/import/admin/companies/7/category-mappings",
        json={"source_path": "Мебель/Диваны", "target_category_id": None},
    )

    assert response.status_code == 200
    mock_category_repo.get_merge_state.assert_not_called()
    assert mock_client.post.call_args[1]["json"]["target_category_id"] is None


@patch("app.routers.imports.httpx.AsyncClient")
def test_admin_mappings_accept_service_token(mock_httpx, client):
    """Папки компании разбирают скриптом при раскладке товаров по листьям дерева."""
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"company_id": 7, "mappings": []}
    mock_httpx.return_value = _syncdb_client(mock_resp)

    with patch("app.config.settings.SERVICE_TOKEN", "svc-token-for-tests"):
        response = client.get(
            "/api/import/admin/companies/7/category-mappings",
            headers={"X-Service-Token": "svc-token-for-tests"},
        )

    assert response.status_code == 200


# --- Проксирование присваивает категорию товарам папки (Task 5) ---

mock_assign_service = MagicMock()


def _override_assign():
    mock_assign_service.assign = AsyncMock(return_value=3)
    app.dependency_overrides[get_import_category_service] = lambda: mock_assign_service


@patch("app.routers.imports.httpx.AsyncClient")
def test_mapping_save_assigns_category_to_folder_products(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _mock_company_user
    _override_assign()
    mock_category_repo.get_merge_state = AsyncMock(return_value={"merged_into_id": None})
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"id": 1, "source_path_raw": "Паркет", "source_path_norm": "паркет",
                              "target_category_id": 49, "product_count": 4, "sample_names": [],
                              "last_seen_at": "2026-09-10T00:00:00Z"}
    mock_httpx.return_value = _syncdb_client(resp)

    r = client.post("/api/import/companies/category-mappings",
                    json={"source_path": "Паркет", "target_category_id": 49})

    assert r.status_code == 200
    mock_assign_service.assign.assert_awaited_once_with(1, ["паркет"], 49)


@patch("app.routers.imports.httpx.AsyncClient")
def test_mapping_not_saved_means_products_untouched(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _mock_company_user
    _override_assign()
    resp = MagicMock(status_code=404)
    resp.json.return_value = {"detail": "нет"}
    mock_httpx.return_value = _syncdb_client(resp)

    r = client.post("/api/import/companies/category-mappings",
                    json={"source_path": "Паркет", "target_category_id": None})

    assert r.status_code == 404
    mock_assign_service.assign.assert_not_awaited()


@patch("app.routers.imports.httpx.AsyncClient")
def test_assign_failure_after_save_is_502_with_retry_hint(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _mock_company_user
    _override_assign()
    mock_assign_service.assign = AsyncMock(side_effect=RuntimeError("db"))
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"id": 1, "source_path_norm": "паркет", "target_category_id": None}
    mock_httpx.return_value = _syncdb_client(resp)

    r = client.post("/api/import/companies/category-mappings",
                    json={"source_path": "Паркет", "target_category_id": None})

    assert r.status_code == 502
    assert "Повторите" in r.json()["detail"]


@patch("app.routers.imports.httpx.AsyncClient")
def test_batch_unmap_clears_category_of_all_folders(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _mock_company_user
    _override_assign()
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"company_id": 1, "mappings": [
        {"source_path_norm": "паркет", "target_category_id": None},
        {"source_path_norm": "доска", "target_category_id": None},
    ]}
    mock_httpx.return_value = _syncdb_client(resp)

    r = client.post("/api/import/companies/category-mappings/batch",
                    json={"source_paths": ["Паркет", "Доска"], "target_category_id": None})

    assert r.status_code == 200
    mock_assign_service.assign.assert_awaited_once_with(1, ["паркет", "доска"], None)


@patch("app.routers.imports.httpx.AsyncClient")
def test_delete_mapping_clears_category_of_its_products(mock_httpx, client):
    app.dependency_overrides[get_current_user] = _mock_company_user
    _override_assign()
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"id": 7, "source_path_norm": "паркет", "target_category_id": 49}
    mock_httpx.return_value = _syncdb_client(resp)

    r = client.delete("/api/import/companies/category-mappings/7")

    assert r.status_code == 204
    mock_assign_service.assign.assert_awaited_once_with(1, ["паркет"], None)


@patch("app.routers.imports.httpx.AsyncClient")
def test_saved_rows_without_folder_key_warn_about_contract_break(mock_httpx, client):
    """Строки есть, ключа папки нет — это поломка контракта, а не «нечего делать»."""
    app.dependency_overrides[get_current_user] = _mock_company_user
    _override_assign()
    mock_category_repo.get_merge_state = AsyncMock(return_value={"merged_into_id": None})
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"id": 1, "source_path_raw": "Паркет", "target_category_id": 49}
    mock_httpx.return_value = _syncdb_client(resp)

    # Логгер приложения не распространяет записи вверх (`propagate = False`),
    # поэтому caplog его не видит — проверяем сам вызов.
    with patch("app.routers.imports.logger") as log:
        r = client.post("/api/import/companies/category-mappings",
                        json={"source_path": "Паркет", "target_category_id": 49})

    assert r.status_code == 200
    log.warning.assert_called_once()
    assert "без source_path_norm" in log.warning.call_args.args[0]
    mock_assign_service.assign.assert_awaited_once_with(1, [], 49)


@patch("app.routers.imports.httpx.AsyncClient")
def test_delete_against_old_importer_without_body_is_still_204(mock_httpx, client):
    """Старый catalog-importer отвечает на DELETE пустым 204 — присваивать нечего."""
    app.dependency_overrides[get_current_user] = _mock_company_user
    _override_assign()
    resp = MagicMock(status_code=204)
    resp.json.side_effect = ValueError("no body")
    mock_httpx.return_value = _syncdb_client(resp)

    r = client.delete("/api/import/companies/category-mappings/7")

    assert r.status_code == 204
    mock_assign_service.assign.assert_not_awaited()
