import os
import sys
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ["JWT_SECRET_KEY"] = "test_jwt_secret_key_for_testing_only_32chars"
os.environ["ADMIN_TOKEN"] = "test_admin_token_for_testing"

from app.database import get_db_pool
from app.main import app
from app.models import UserType
from app.redis import get_redis
from app.utils import security

mock_pool = AsyncMock()
mock_redis = AsyncMock()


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


@patch("app.services.categories.CategoryService.merge_category", new_callable=AsyncMock)
def test_merge_endpoint_calls_service_with_admin_actor(mock_merge, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_merge.return_value = {
        "merge_id": 55, "product_group_ids": [1, 2], "room_ids": [], "copied_room_ids": [],
    }

    response = client.post("/api/admin/categories/3/merge", json={"target_id": 7})

    assert response.status_code == 200
    body = response.json()
    assert body["merge_id"] == 55
    mock_merge.assert_awaited_once()
    kwargs = mock_merge.await_args.kwargs
    assert kwargs["source_id"] == 3
    assert kwargs["target_id"] == 7
    assert kwargs["actor"] == "admin:1"


def test_merge_endpoint_forbidden_for_non_admin(client):
    app.dependency_overrides[security.get_current_user_optional] = mock_company_user_optional
    response = client.post("/api/admin/categories/3/merge", json={"target_id": 7})
    assert response.status_code == 403


@patch("app.services.categories.CategoryService.merge_category", new_callable=AsyncMock)
def test_merge_endpoint_maps_validation_error_to_400(mock_merge, client):
    from app.exceptions import CategoryCyclicReference

    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_merge.side_effect = CategoryCyclicReference("Нельзя объединить категорию саму с собой")

    response = client.post("/api/admin/categories/3/merge", json={"target_id": 3})
    assert response.status_code == 400


@patch("app.services.categories.CategoryService.revert_merge", new_callable=AsyncMock)
def test_revert_endpoint_calls_service(mock_revert, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_revert.return_value = {
        "restored_to": 3, "source_id": 3, "product_group_ids": [1], "room_ids": [],
    }

    response = client.post("/api/admin/categories/merges/55/revert", json={})

    assert response.status_code == 200
    assert response.json()["restored_to"] == 3
    mock_revert.assert_awaited_once()
    assert mock_revert.await_args.args[0] == 55
    assert mock_revert.await_args.args[1] == "admin:1"


@patch("app.services.categories.CategoryService.revert_merge", new_callable=AsyncMock)
def test_revert_endpoint_passes_retarget(mock_revert, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_revert.return_value = {
        "restored_to": 9, "source_id": 3, "product_group_ids": [1], "room_ids": [],
    }

    response = client.post("/api/admin/categories/merges/55/revert", json={"target_id": 9})

    assert response.status_code == 200
    assert mock_revert.await_args.kwargs["retarget_id"] == 9


@patch("app.services.categories.CategoryService.list_merges", new_callable=AsyncMock)
def test_list_merges_endpoint(mock_list, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_list.return_value = [{"id": 1, "source_id": 3, "target_id": 7, "status": "active"}]

    response = client.get("/api/admin/categories/merges")

    assert response.status_code == 200
    assert response.json()[0]["id"] == 1
    mock_list.assert_awaited_once_with(status="active", pending_import_mappings=False)


@patch("app.services.categories.CategoryService.list_merges", new_callable=AsyncMock)
def test_list_merges_endpoint_pending_import_mappings(mock_list, client):
    """Свой срез для откатов, чьи папки не вернулись.

    Экран показывает активные объединения, а эти по определению откачены: без
    отдельного среза единственным следом неудачи оставался бы тост.
    """
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_list.return_value = []

    response = client.get("/api/admin/categories/merges?pending_import_mappings=true")

    assert response.status_code == 200
    mock_list.assert_awaited_once_with(status="active", pending_import_mappings=True)


@patch("app.services.categories.CategoryService.approve_category", new_callable=AsyncMock)
def test_approve_endpoint_admin_session(mock_approve, client):
    """Сессия админа: в verified_by_user_id — его id, журнал подписан admin:N."""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_approve.return_value = {"id": 424, "name": "Панно", "is_verified": True}

    response = client.post("/api/admin/categories/424/approve", json={"parent_id": 24})

    assert response.status_code == 200
    args, kwargs = mock_approve.await_args
    assert args[:2] == (424, 1)
    assert kwargs["parent_id"] == 24
    assert kwargs["actor"] == "admin:1"


@patch("app.services.categories.CategoryService.approve_category", new_callable=AsyncMock)
def test_approve_endpoint_service_token_writes_no_user(mock_approve, client):
    """Сервисный токен: id 0 не уходит в verified_by_user_id (FK на mydb.users давал 500)."""
    from app.config import settings

    app.dependency_overrides[security.get_current_user_optional] = lambda: None
    mock_approve.return_value = {"id": 424, "name": "Панно", "is_verified": True}

    with patch.object(settings, "SERVICE_TOKEN", "svc-token"):
        response = client.post(
            "/api/admin/categories/424/approve",
            json={"parent_id": 24},
            headers={"X-Service-Token": "svc-token"},
        )

    assert response.status_code == 200
    args, kwargs = mock_approve.await_args
    assert args[:2] == (424, None)
    assert kwargs["actor"] == "service"


@pytest.mark.asyncio
async def test_approve_service_passes_actor_to_repo():
    """Подпись журнала доходит до репозитория, а не пересобирается там из id."""
    from app.services.categories import CategoryService

    repo = AsyncMock()
    repo.approve.return_value = None  # категории нет — кэш и ресинк не трогаются
    service = CategoryService(repo, mock_redis)

    assert await service.approve_category(424, None, mock_pool, parent_id=24, actor="service") is None
    repo.approve.assert_awaited_once_with(424, None, parent_id=24, actor="service")


@patch("app.services.categories.CategoryService.list_audit", new_callable=AsyncMock)
def test_list_audit_endpoint(mock_audit, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_audit.return_value = [
        {"id": 1, "action": "merge", "category_id": 3, "category_name": "Краски",
         "actor": "ai", "details": {"target_id": 7}, "created_at": None},
    ]

    response = client.get("/api/admin/categories/audit?actor=ai")

    assert response.status_code == 200
    data = response.json()
    assert data[0]["action"] == "merge"
    assert data[0]["actor"] == "ai"
    mock_audit.assert_awaited_once_with(actor="ai", category_id=None, limit=100)


@patch("app.services.categories.CategoryService.merge_category", new_callable=AsyncMock)
def test_merge_endpoint_maps_merge_conflict_to_409(mock_merge, client):
    """Встречное объединение — конфликт состояния, а не ошибка запроса.

    Два админа, сливающие A→B и B→A одновременно, получают дедлок в базе.
    Пятисотка на этом месте говорила бы о поломке, тогда как повтор проходит.
    """
    from app.exceptions import CategoryMergeConflict

    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_merge.side_effect = CategoryMergeConflict("Повторите операцию.")

    response = client.post("/api/admin/categories/3/merge", json={"target_id": 7})
    assert response.status_code == 409
    assert "Повторите" in response.json()["detail"]


@patch("app.services.categories.CategoryService.revert_merge", new_callable=AsyncMock)
def test_revert_endpoint_keeps_service_fields_off_the_wire(mock_revert, client):
    """Откуда забирали группы и какие папки двигали — дело сервиса, не экрана."""
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_revert.return_value = {
        "restored_to": 3, "source_id": 3, "product_group_ids": [1], "room_ids": [2],
        "moved_from": 7, "import_mapping_ids": [11], "has_import_mapping_ids": True,
    }

    body = client.post("/api/admin/categories/merges/55/revert", json={}).json()

    assert body["restored_to"] == 3
    assert "moved_from" not in body
    assert "import_mapping_ids" not in body
    assert "has_import_mapping_ids" not in body


@patch("app.services.categories.CategoryService.retry_import_mappings", new_callable=AsyncMock)
def test_retry_import_mappings_endpoint(mock_retry, client):
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_retry.return_value = "restored"

    response = client.post("/api/admin/categories/merges/55/import-mappings/retry")

    assert response.status_code == 200
    assert response.json()["import_mappings"] == "restored"
    mock_retry.assert_awaited_once_with(55)


@patch("app.services.categories.CategoryService.retry_import_mappings", new_callable=AsyncMock)
def test_retry_import_mappings_endpoint_maps_a_silent_importer_to_503(mock_retry, client):
    """Кнопку нажал человек: он обязан узнать, что импортёр снова не ответил."""
    from app.exceptions import ImporterUnavailable

    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_retry.side_effect = ImporterUnavailable("Импортёр не ответил.")

    response = client.post("/api/admin/categories/merges/55/import-mappings/retry")

    assert response.status_code == 503
    assert "Импортёр" in response.json()["detail"]


@patch("app.services.categories.CategoryService.retry_import_mappings", new_callable=AsyncMock)
def test_retry_import_mappings_endpoint_maps_missing_merge_to_404(mock_retry, client):
    from app.exceptions import CategoryNotFound

    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user_optional
    mock_retry.side_effect = CategoryNotFound("нет такого")

    response = client.post("/api/admin/categories/merges/55/import-mappings/retry")

    assert response.status_code == 404


def test_retry_import_mappings_endpoint_forbidden_for_non_admin(client):
    app.dependency_overrides[security.get_current_user_optional] = mock_company_user_optional
    response = client.post("/api/admin/categories/merges/55/import-mappings/retry")
    assert response.status_code == 403
