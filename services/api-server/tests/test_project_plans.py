"""
Тесты для эндпоинтов управления планировками проектов.

Эндпоинты:
  GET    /api/projects/me/{project_id}/plans
  POST   /api/projects/me/{project_id}/plans/upload
  PUT    /api/projects/me/{project_id}/plans/order
  DELETE /api/projects/me/{project_id}/plans/{plan_id}
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.database import get_db_pool
from app.main import app
from app.redis import get_redis

# --- Mock infrastructure ---

mock_pool = MagicMock()
mock_pool.close = AsyncMock()
mock_pool.execute = AsyncMock()

mock_redis = AsyncMock()
mock_redis.get = AsyncMock(return_value=None)
mock_redis.set = AsyncMock()
mock_redis.delete = AsyncMock()
mock_redis.smembers = AsyncMock(return_value=set())
mock_redis.srem = AsyncMock()
mock_redis.sadd = AsyncMock()
mock_redis.close = AsyncMock()
mock_redis.pipeline = AsyncMock(return_value=None)

SPECIALIST_USER = {"id": 10, "role": "specialist", "email": "spec@example.com"}

SAMPLE_SPECIALIST = {"id": 5, "user_id": 10}

SAMPLE_PROJECT_RAW = {
    "id": 5,
    "name": "Тестовый проект",
    "description": None,
    "type": "architectural_solution",
    "is_active": True,
    "is_published": False,
    "is_idea": False,
    "specialist_id": 5,
    "created_at": "2024-03-01T10:00:00+00:00",
    "updated_at": "2024-03-01T10:00:00+00:00",
}

SAMPLE_PLAN = {
    "id": 10,
    "project_id": 5,
    "file_url": "/project-plans/plan_5_1234567890.pdf",
    "thumbnail_url": None,
    "file_name": "floor_plan.pdf",
    "content_type": "application/pdf",
    "sort_order": 0,
}

SAMPLE_IMAGE_PLAN = {
    "id": 11,
    "project_id": 5,
    "file_url": "/project-plans/plan_5_1234567891.jpg",
    "thumbnail_url": "/project-plans/plan_5_1234567891_thumb.jpg",
    "file_name": "floor_plan.jpg",
    "content_type": "image/jpeg",
    "sort_order": 1,
}

MB_UPLOAD_PDF_RESULT = {
    "public_url": "https://cdn.example.com/project-plans/plan_5_1234567890.pdf",
    "variants": {},
}

MB_UPLOAD_IMAGE_RESULT = {
    "public_url": "https://cdn.example.com/project-plans/plan_5_1234567891.jpg",
    "variants": {
        "thumbnail": "https://cdn.example.com/project-plans/plan_5_1234567891_thumb.jpg"
    },
}


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    with patch("app.main.connect_db", AsyncMock(return_value=mock_pool)):
        with patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)):
            with TestClient(app) as c:
                yield c
    app.dependency_overrides.clear()


# =============================================================================
# GET /api/projects/me/{project_id}/plans
# =============================================================================

def test_list_plans_returns_empty_list(client):
    """GET /me/5/plans для пустого проекта возвращает 200 и []"""
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    with (
        patch(
            "app.repositories.projects.ProjectRepository.get_specialist_by_user_id",
            new_callable=AsyncMock,
        ) as mock_spec,
        patch(
            "app.repositories.projects.ProjectRepository.get_by_id_raw",
            new_callable=AsyncMock,
        ) as mock_proj,
        patch(
            "app.repositories.projects.ProjectRepository.get_plans",
            new_callable=AsyncMock,
        ) as mock_plans,
    ):
        mock_spec.return_value = SAMPLE_SPECIALIST
        mock_proj.return_value = SAMPLE_PROJECT_RAW
        mock_plans.return_value = []

        response = client.get("/api/projects/me/5/plans")

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 200
    assert response.json() == []


def test_list_plans_forbidden_if_not_owner(client):
    """GET /me/5/plans для чужого проекта возвращает 403"""
    from app.exceptions import ForbiddenError
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    with patch(
        "app.services.projects.ProjectService.list_plans_my_project",
        new_callable=AsyncMock,
    ) as mock_list:
        mock_list.side_effect = ForbiddenError("Нет прав на редактирование этого проекта")

        response = client.get("/api/projects/me/5/plans")

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 403
    assert "прав" in response.json()["detail"]


def test_list_plans_404_if_project_not_found(client):
    """GET /me/999/plans для несуществующего проекта возвращает 404"""
    from app.services.projects import ProjectNotFound
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    with patch(
        "app.services.projects.ProjectService.list_plans_my_project",
        new_callable=AsyncMock,
    ) as mock_list:
        mock_list.side_effect = ProjectNotFound("Проект с ID 999 не найден")

        response = client.get("/api/projects/me/999/plans")

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 404
    assert "не найден" in response.json()["detail"]


# =============================================================================
# POST /api/projects/me/{project_id}/plans/upload
# =============================================================================

@patch("app.services.projects.mb_upload", new_callable=AsyncMock)
def test_upload_plan_pdf_success(mock_mb_upload, client):
    """Загрузка PDF возвращает 201 и план без thumbnail_url"""
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    created_plan = {
        "id": 10,
        "file_url": "/project-plans/plan_5_1234567890.pdf",
        "thumbnail_url": None,
        "file_name": "floor_plan.pdf",
        "content_type": "application/pdf",
        "sort_order": 0,
    }

    with (
        patch(
            "app.repositories.projects.ProjectRepository.get_specialist_by_user_id",
            new_callable=AsyncMock,
        ) as mock_spec,
        patch(
            "app.repositories.projects.ProjectRepository.get_by_id_raw",
            new_callable=AsyncMock,
        ) as mock_proj,
        patch(
            "app.repositories.projects.ProjectRepository.get_plans",
            new_callable=AsyncMock,
        ) as mock_plans,
        patch(
            "app.repositories.projects.ProjectRepository.add_plan",
            new_callable=AsyncMock,
        ) as mock_add,
    ):
        mock_spec.return_value = SAMPLE_SPECIALIST
        mock_proj.return_value = SAMPLE_PROJECT_RAW
        mock_plans.return_value = []
        mock_mb_upload.return_value = MB_UPLOAD_PDF_RESULT
        mock_add.return_value = created_plan

        response = client.post(
            "/api/projects/me/5/plans/upload",
            files={"file": ("floor_plan.pdf", b"fake-pdf-bytes", "application/pdf")},
        )

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 201
    data = response.json()
    assert data["id"] == 10
    assert data["content_type"] == "application/pdf"
    assert data["thumbnail_url"] is None


@patch("app.services.projects.mb_upload", new_callable=AsyncMock)
def test_upload_plan_image_gets_thumbnail(mock_mb_upload, client):
    """Загрузка JPEG возвращает 201 и план с thumbnail_url"""
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    created_plan = {
        "id": 11,
        "file_url": "/project-plans/plan_5_1234567891.jpg",
        "thumbnail_url": "/project-plans/plan_5_1234567891_thumb.jpg",
        "file_name": "floor_plan.jpg",
        "content_type": "image/jpeg",
        "sort_order": 0,
    }

    with (
        patch(
            "app.repositories.projects.ProjectRepository.get_specialist_by_user_id",
            new_callable=AsyncMock,
        ) as mock_spec,
        patch(
            "app.repositories.projects.ProjectRepository.get_by_id_raw",
            new_callable=AsyncMock,
        ) as mock_proj,
        patch(
            "app.repositories.projects.ProjectRepository.get_plans",
            new_callable=AsyncMock,
        ) as mock_plans,
        patch(
            "app.repositories.projects.ProjectRepository.add_plan",
            new_callable=AsyncMock,
        ) as mock_add,
    ):
        mock_spec.return_value = SAMPLE_SPECIALIST
        mock_proj.return_value = SAMPLE_PROJECT_RAW
        mock_plans.return_value = []
        mock_mb_upload.return_value = MB_UPLOAD_IMAGE_RESULT
        mock_add.return_value = created_plan

        response = client.post(
            "/api/projects/me/5/plans/upload",
            files={"file": ("floor_plan.jpg", b"fake-image-bytes", "image/jpeg")},
        )

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 201
    data = response.json()
    assert data["id"] == 11
    assert data["content_type"] == "image/jpeg"
    assert data["thumbnail_url"] is not None


def test_upload_plan_rejects_unsupported_type(client):
    """Загрузка файла неподдерживаемого типа (DWG) возвращает 400"""
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    with (
        patch(
            "app.repositories.projects.ProjectRepository.get_specialist_by_user_id",
            new_callable=AsyncMock,
        ) as mock_spec,
        patch(
            "app.repositories.projects.ProjectRepository.get_by_id_raw",
            new_callable=AsyncMock,
        ) as mock_proj,
    ):
        mock_spec.return_value = SAMPLE_SPECIALIST
        mock_proj.return_value = SAMPLE_PROJECT_RAW

        response = client.post(
            "/api/projects/me/5/plans/upload",
            files={"file": ("drawing.dwg", b"fake-dwg-bytes", "application/dwg")},
        )

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 400
    assert "Недопустимый тип файла" in response.json()["detail"]


# =============================================================================
# DELETE /api/projects/me/{project_id}/plans/{plan_id}
# =============================================================================

def test_delete_plan_success(bucket, released, client):
    """Удаление планировки убирает строку, а файл отдаёт на освобождение: тот же
    чертёж может стоять в другом проекте (ключ адресуется содержимым)."""
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    with (
        patch(
            "app.repositories.projects.ProjectRepository.get_specialist_by_user_id",
            new_callable=AsyncMock,
        ) as mock_spec,
        patch(
            "app.repositories.projects.ProjectRepository.get_by_id_raw",
            new_callable=AsyncMock,
        ) as mock_proj,
        patch(
            "app.repositories.projects.ProjectRepository.get_plan_by_id",
            new_callable=AsyncMock,
        ) as mock_get_plan,
        patch(
            "app.repositories.projects.ProjectRepository.delete_plan",
            new_callable=AsyncMock,
        ) as mock_del,
    ):
        mock_spec.return_value = SAMPLE_SPECIALIST
        mock_proj.return_value = SAMPLE_PROJECT_RAW
        mock_get_plan.return_value = SAMPLE_PLAN
        mock_del.return_value = True

        response = client.delete("/api/projects/me/5/plans/10")

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 204
    mock_del.assert_awaited_once_with(10)
    assert released == [[SAMPLE_PLAN["file_url"]]]  # у PDF превью нет
    bucket.delete_object.assert_not_awaited()


def test_delete_plan_404_if_wrong_project(client):
    """Удаление планировки из чужого проекта возвращает 404"""
    from app.exceptions import ValidationError as AppValidationError
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    with patch(
        "app.services.projects.ProjectService.delete_plan_from_my_project",
        new_callable=AsyncMock,
    ) as mock_delete:
        mock_delete.side_effect = AppValidationError(
            "Планировка с ID 10 не найдена в проекте 5"
        )

        response = client.delete("/api/projects/me/5/plans/10")

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 404
    assert "не найдена" in response.json()["detail"]


# =============================================================================
# PUT /api/projects/me/{project_id}/plans/order
# =============================================================================

def test_reorder_plans_success(client):
    """Переупорядочивание планировок возвращает 200 и обновлённый список"""
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    reordered_plans = [
        {
            "id": 11,
            "file_url": "/project-plans/plan_5_1234567891.jpg",
            "thumbnail_url": "/project-plans/plan_5_1234567891_thumb.jpg",
            "file_name": "floor_plan.jpg",
            "content_type": "image/jpeg",
            "sort_order": 0,
        },
        {
            "id": 10,
            "file_url": "/project-plans/plan_5_1234567890.pdf",
            "thumbnail_url": None,
            "file_name": "floor_plan.pdf",
            "content_type": "application/pdf",
            "sort_order": 1,
        },
    ]

    with patch(
        "app.services.projects.ProjectService.reorder_plans_my_project",
        new_callable=AsyncMock,
    ) as mock_reorder:
        mock_reorder.return_value = reordered_plans

        response = client.put(
            "/api/projects/me/5/plans/order",
            json={"plans": [{"id": 11, "sort_order": 0}, {"id": 10, "sort_order": 1}]},
        )

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    assert data[0]["id"] == 11
    assert data[0]["sort_order"] == 0
    assert data[1]["id"] == 10
    assert data[1]["sort_order"] == 1
