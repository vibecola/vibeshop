"""
Тесты admin-эндпоинтов пресетов поиска (/api/admin/typesense/presets...).

Роутер подключён с префиксом /admin, но app монтирует его под /api,
поэтому полные пути — /api/admin/typesense/presets...

Аутентификация в тестах мокается через override get_current_user_optional
(admin-словарь), сервис — через override get_search_preset_service.
"""
from __future__ import annotations

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.exceptions import TypesensePushError
from app.models.search_presets import PresetSyncResponse, SearchPresetRow
from app.services.search_presets import SearchPresetService

# ══════════════════════════════════════════════════════════════════════════════
# Фикстура: TestClient с подменёнными сервисом и admin-пользователем
# ══════════════════════════════════════════════════════════════════════════════

@pytest.fixture()
def admin_client():
    """
    TestClient с подменённым SearchPresetService и get_current_user_optional.
    Возвращает (client, mock_service).
    """
    from fastapi.testclient import TestClient

    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis
    from app.routers.admin import get_search_preset_service
    from app.utils.security import get_current_user_optional

    mock_pool = MagicMock()
    mock_pool.close = AsyncMock()

    mock_redis = AsyncMock()
    mock_redis.aclose = AsyncMock()

    mock_service = AsyncMock(spec=SearchPresetService)

    async def mock_admin_user(request=None):
        return {"id": 1, "username": "admin", "user_type": "admin"}

    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[get_search_preset_service] = lambda: mock_service
    app.dependency_overrides[get_current_user_optional] = mock_admin_user

    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)), \
         patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)):
        with TestClient(app) as c:
            yield c, mock_service

    app.dependency_overrides.clear()


# ─── PUT ────────────────────────────────────────────────────────────────────

def test_put_preset_ok(admin_client):
    """PUT с валидным value → 200, upsert вызван один раз."""
    client, mock_service = admin_client
    mock_service.upsert.return_value = {
        "name": "p1",
        "value": {"collection": "products", "query_by": "name", "query_by_weights": "8"},
    }

    response = client.put(
        "/api/admin/typesense/presets/p1",
        json={"value": {"collection": "products", "query_by": "name", "query_by_weights": "8"}},
    )

    assert response.status_code == 200
    mock_service.upsert.assert_awaited_once()


def test_put_invalid_value_422(admin_client):
    """PUT с рассинхроном arity (1 поле / 2 веса) → 422, сервис не вызывается."""
    client, mock_service = admin_client

    response = client.put(
        "/api/admin/typesense/presets/p1",
        json={"value": {"collection": "products", "query_by": "name", "query_by_weights": "8,5"}},
    )

    assert response.status_code == 422
    mock_service.upsert.assert_not_awaited()


def test_put_push_failure_502(admin_client):
    """Если пуш в Typesense упал (TypesensePushError) → 502."""
    client, mock_service = admin_client
    mock_service.upsert.side_effect = TypesensePushError("не доехало")

    response = client.put(
        "/api/admin/typesense/presets/p1",
        json={"value": {"collection": "products", "query_by": "name", "query_by_weights": "8"}},
    )

    assert response.status_code == 502


# ─── GET list ─────────────────────────────────────────────────────────────

def test_get_list_default_both(admin_client):
    """GET без source → list_presets вызван с source='both'."""
    client, mock_service = admin_client
    mock_service.list_presets.return_value = [
        SearchPresetRow(name="p1", value={}, in_db=True)
    ]

    response = client.get("/api/admin/typesense/presets")

    assert response.status_code == 200
    mock_service.list_presets.assert_awaited_once_with(source="both")


def test_get_list_source_typesense_passes_param(admin_client):
    """GET ?source=typesense → list_presets вызван с source='typesense'."""
    client, mock_service = admin_client
    mock_service.list_presets.return_value = []

    response = client.get("/api/admin/typesense/presets?source=typesense")

    assert response.status_code == 200
    mock_service.list_presets.assert_awaited_once_with(source="typesense")


# ─── DELETE ─────────────────────────────────────────────────────────────────

def test_delete_ok(admin_client):
    """DELETE → 200, delete вызван один раз с именем."""
    client, mock_service = admin_client
    mock_service.delete.return_value = None

    response = client.delete("/api/admin/typesense/presets/p1")

    assert response.status_code == 200
    mock_service.delete.assert_awaited_once_with("p1")


# ─── import / resync ────────────────────────────────────────────────────────

def test_import_ok(admin_client):
    """POST /import → 200; import_from_typesense вызван (маршрут не перехвачен /{name})."""
    client, mock_service = admin_client
    mock_service.import_from_typesense.return_value = PresetSyncResponse(results=[])

    response = client.post("/api/admin/typesense/presets/import")

    assert response.status_code == 200
    mock_service.import_from_typesense.assert_awaited_once_with(delete_missing=False)


def test_resync_ok(admin_client):
    """POST /resync → 200."""
    client, mock_service = admin_client
    mock_service.resync.return_value = PresetSyncResponse(results=[])

    response = client.post("/api/admin/typesense/presets/resync")

    assert response.status_code == 200
    mock_service.resync.assert_awaited_once_with(delete_missing=False)


def test_import_passes_delete_missing(admin_client):
    client, mock_service = admin_client
    mock_service.import_from_typesense.return_value = PresetSyncResponse(results=[])

    response = client.post("/api/admin/typesense/presets/import?delete_missing=true")

    assert response.status_code == 200
    mock_service.import_from_typesense.assert_awaited_once_with(delete_missing=True)


def test_resync_passes_delete_missing(admin_client):
    client, mock_service = admin_client
    mock_service.resync.return_value = PresetSyncResponse(results=[])

    response = client.post("/api/admin/typesense/presets/resync?delete_missing=true")

    assert response.status_code == 200
    mock_service.resync.assert_awaited_once_with(delete_missing=True)


# ─── Auth ─────────────────────────────────────────────────────────────────

def test_presets_unauthorized_returns_401():
    """GET без авторизации → 401."""
    from fastapi.testclient import TestClient

    from app.database import get_db_pool
    from app.main import app
    from app.redis import get_redis
    from app.routers.admin import get_search_preset_service

    mock_pool = MagicMock()
    mock_pool.close = AsyncMock()
    mock_redis = AsyncMock()
    mock_service = AsyncMock(spec=SearchPresetService)

    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    app.dependency_overrides[get_search_preset_service] = lambda: mock_service
    # Не переопределяем get_current_user_optional → реальная функция вернёт 401

    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)), \
         patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)):
        with TestClient(app, raise_server_exceptions=False) as c:
            response = c.get("/api/admin/typesense/presets")

    app.dependency_overrides.clear()
    assert response.status_code == 401
