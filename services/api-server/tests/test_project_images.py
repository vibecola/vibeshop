"""
Тесты для эндпоинтов загрузки, удаления и переупорядочивания фотографий проектов.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.database import get_db_pool
from app.main import app
from app.redis import get_redis
from app.services.projects import ProjectService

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

SPECIALIST_USER = {"id": 10, "role": "specialist", "user_type": "specialist", "email": "spec@example.com"}
ADMIN_USER = {"id": 1, "role": "admin", "user_type": "admin", "email": "admin@example.com"}

SAMPLE_SPECIALIST = {"id": 5, "user_id": 10}

SAMPLE_PROJECT_RAW = {
    "id": 1,
    "name": "Тестовый проект",
    "description": None,
    "type": "design_project",
    "is_active": True,
    "is_published": False,
    "specialist_id": 5,
    "created_at": "2024-03-01T10:00:00+00:00",
    "updated_at": "2024-03-01T10:00:00+00:00",
}

SAMPLE_IMAGE = {
    "id": 42,
    "project_id": 1,
    "image_url": "/projects/project_1_1234567890.jpg",
    "thumbnail_url": "/projects/project_1_1234567890_thumb.jpg",
    "sort_order": 0,
}

MB_UPLOAD_RESULT = {
    "public_url": "https://cdn.example.com/projects/project_1_1234567890.jpg",
    "variants": {
        "thumbnail": "https://cdn.example.com/projects/project_1_1234567890_thumb.jpg"
    },
}


class AsyncBytesFile:
    filename = "photo.jpg"
    content_type = "image/jpeg"

    async def read(self, size: int = -1) -> bytes:
        return b""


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
# POST /api/projects/me/{project_id}/images/upload
# =============================================================================

@patch("app.services.projects.fetch_and_upsert_project", new_callable=AsyncMock)
@patch("app.services.projects.mb_upload", new_callable=AsyncMock)
@patch("app.services.projects.ProjectService.upload_image_to_my_project", new_callable=AsyncMock)
def test_upload_image_success(mock_upload, mock_mb_upload, mock_ts, client):
    """Успешная загрузка фото возвращает 201 и id изображения"""
    from app.utils import security as sec

    mock_upload.return_value = {
        "id": 42,
        "image_url": "/projects/project_1_1234567890.jpg",
        "thumbnail_url": "/projects/project_1_1234567890_thumb.jpg",
        "sort_order": 0,
    }

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    response = client.post(
        "/api/projects/me/1/images/upload",
        files={"file": ("photo.jpg", b"fake-image-bytes", "image/jpeg")},
    )

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 201
    data = response.json()
    assert data["id"] == 42
    assert "image_url" in data


@patch("app.services.projects.fetch_and_upsert_project", new_callable=AsyncMock)
@patch("app.services.projects.mb_upload", new_callable=AsyncMock)
def test_upload_image_invalid_content_type(mock_mb_upload, mock_ts, client):
    """PDF файл возвращает 400 с сообщением о недопустимом типе"""
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    with (
        patch("app.repositories.projects.ProjectRepository.get_specialist_by_user_id", new_callable=AsyncMock) as mock_spec,
        patch("app.repositories.projects.ProjectRepository.get_by_id_raw", new_callable=AsyncMock) as mock_proj,
    ):
        mock_spec.return_value = SAMPLE_SPECIALIST
        mock_proj.return_value = SAMPLE_PROJECT_RAW

        response = client.post(
            "/api/projects/me/1/images/upload",
            files={"file": ("document.pdf", b"fake-pdf-bytes", "application/pdf")},
        )

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 400
    assert "Недопустимый тип файла" in response.json()["detail"]


@patch("app.services.projects.fetch_and_upsert_project", new_callable=AsyncMock)
@patch("app.services.projects.mb_upload", new_callable=AsyncMock)
def test_upload_image_project_not_found(mock_mb_upload, mock_ts, client):
    """Загрузка фото к несуществующему проекту возвращает 404"""
    from app.services.projects import ProjectNotFound
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    with patch("app.services.projects.ProjectService.upload_image_to_my_project", new_callable=AsyncMock) as mock_upload:
        mock_upload.side_effect = ProjectNotFound("Проект с ID 999 не найден")

        response = client.post(
            "/api/projects/me/999/images/upload",
            files={"file": ("photo.jpg", b"fake-image-bytes", "image/jpeg")},
        )

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 404
    assert "не найден" in response.json()["detail"]


@patch("app.services.projects.fetch_and_upsert_project", new_callable=AsyncMock)
@patch("app.services.projects.mb_upload", new_callable=AsyncMock)
def test_upload_image_forbidden(mock_mb_upload, mock_ts, client):
    """Загрузка фото к чужому проекту возвращает 403"""
    from app.exceptions import ForbiddenError
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    with patch("app.services.projects.ProjectService.upload_image_to_my_project", new_callable=AsyncMock) as mock_upload:
        mock_upload.side_effect = ForbiddenError("Нет прав на редактирование этого проекта")

        response = client.post(
            "/api/projects/me/2/images/upload",
            files={"file": ("photo.jpg", b"fake-image-bytes", "image/jpeg")},
        )

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 403
    assert "прав" in response.json()["detail"]


@pytest.mark.asyncio
async def test_upload_image_uses_streaming_client_and_atomic_insert():
    repo = MagicMock()
    repo.pool = MagicMock()
    repo._get_images = AsyncMock(return_value=[])
    repo.mark_manual_edit = AsyncMock()
    repo.add_image_with_limit = AsyncMock(return_value={
        "id": 43,
        "image_url": "/static/mediabucket/projects/project_1.jpg",
        "thumbnail_url": "/static/mediabucket/projects/project_1_thumb.webp",
        "sort_order": 0,
    })
    service = ProjectService(repo)
    service._resolve_specialist = AsyncMock(return_value=SAMPLE_SPECIALIST)
    service._get_project_for_write = AsyncMock(return_value=SAMPLE_PROJECT_RAW)
    service._check_ownership = AsyncMock()

    with (
        patch("app.services.projects.mb_upload_stream", AsyncMock(return_value=MB_UPLOAD_RESULT)) as mock_upload,
        patch("app.services.projects.fetch_and_upsert_project", new_callable=AsyncMock),
        patch("app.services.projects.fetch_and_upsert_specialist", new_callable=AsyncMock),
    ):
        result = await service.upload_image_to_my_project(10, 1, AsyncBytesFile())

    assert result["id"] == 43
    mock_upload.assert_awaited_once()
    assert mock_upload.call_args.kwargs["file"].__class__ is AsyncBytesFile
    assert mock_upload.call_args.kwargs["thumbnail_size"] == 1440
    repo.add_image_with_limit.assert_awaited_once_with(
        project_id=1,
        image_url="https://cdn.example.com/projects/project_1_1234567890.jpg",
        thumbnail_url="https://cdn.example.com/projects/project_1_1234567890_thumb.jpg",
        max_images=20,
    )


@pytest.mark.asyncio
async def test_admin_upload_image_uses_1440_thumbnail_for_curated_interior():
    repo = MagicMock()
    repo.get_by_id_raw = AsyncMock(return_value={**SAMPLE_PROJECT_RAW, "is_idea": True})
    repo._get_images = AsyncMock(return_value=[])
    repo.add_image = AsyncMock(return_value={**SAMPLE_IMAGE, "id": 44})
    service = ProjectService(repo)
    service._schedule_typesense_project_sync = MagicMock()

    with patch(
        "app.services.projects.mb_upload",
        AsyncMock(return_value=MB_UPLOAD_RESULT),
    ) as mock_upload:
        result = await service.admin_upload_image(1, AsyncBytesFile())

    assert result["id"] == 44
    assert mock_upload.call_args.kwargs["thumbnail_size"] == 1440


@pytest.mark.asyncio
async def test_upload_image_over_limit_releases_file(bucket, released):
    """Лимит сработал — файл не стирается на месте: тот же ключ мог только что
    привязать другой проект через `upload_image_file`. Он уходит на
    освобождение, которое проверит ссылки."""
    repo = MagicMock()
    repo.pool = MagicMock()
    repo._get_images = AsyncMock(return_value=[])
    repo.add_image_with_limit = AsyncMock(return_value=None)
    service = ProjectService(repo)
    service._resolve_specialist = AsyncMock(return_value=SAMPLE_SPECIALIST)
    service._get_project_for_write = AsyncMock(return_value=SAMPLE_PROJECT_RAW)
    service._check_ownership = AsyncMock()

    with patch("app.services.projects.mb_upload_stream", AsyncMock(return_value=MB_UPLOAD_RESULT)):
        with pytest.raises(Exception) as exc:
            await service.upload_image_to_my_project(10, 1, AsyncBytesFile())

    assert exc.value.status_code == 400
    assert released == [[MB_UPLOAD_RESULT["public_url"], MB_UPLOAD_RESULT["variants"]["thumbnail"]]]
    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_delete_image_releases_file(bucket, released):
    """Именно так пропали три фото проекта 283: админ убрал дубли, а код стёр
    общий с оставшимися экземплярами файл в том же запросе."""
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_id_raw = AsyncMock(return_value=SAMPLE_PROJECT_RAW)
    repo.get_image_by_id = AsyncMock(return_value=SAMPLE_IMAGE)
    repo.delete_image = AsyncMock(return_value=True)
    service = ProjectService(repo)
    service._record_admin_write = AsyncMock()
    service._schedule_typesense_project_sync = MagicMock()

    await service.admin_delete_image(1, 42)

    repo.delete_image.assert_awaited_once_with(42)
    assert released == [[SAMPLE_IMAGE["image_url"], SAMPLE_IMAGE["thumbnail_url"]]]
    bucket.delete_object.assert_not_awaited()


# =============================================================================
# DELETE /api/projects/me/{project_id}/images/{image_id}
# =============================================================================

@patch("app.services.projects.fetch_and_upsert_specialist", new_callable=AsyncMock)
@patch("app.services.projects.fetch_and_upsert_project", new_callable=AsyncMock)
def test_delete_image_releases_file(mock_ts, mock_ts_specialist, bucket, released, client):
    """Удаление фото убирает строку, а файл на месте не стирает: тот же ключ мог
    быть только что загружен в эту же форму заново или стоять в другом проекте."""
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    with (
        patch("app.repositories.projects.ProjectRepository.get_specialist_by_user_id", new_callable=AsyncMock) as mock_spec,
        patch("app.repositories.projects.ProjectRepository.get_by_id_raw", new_callable=AsyncMock) as mock_proj,
        patch("app.repositories.projects.ProjectRepository.get_image_by_id", new_callable=AsyncMock) as mock_img,
        patch("app.repositories.projects.ProjectRepository.delete_image", new_callable=AsyncMock) as mock_del,
    ):
        mock_spec.return_value = SAMPLE_SPECIALIST
        mock_proj.return_value = SAMPLE_PROJECT_RAW
        mock_img.return_value = SAMPLE_IMAGE
        mock_del.return_value = True

        response = client.delete("/api/projects/me/1/images/42")

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 204
    mock_del.assert_awaited_once_with(42)
    assert released == [[SAMPLE_IMAGE["image_url"], SAMPLE_IMAGE["thumbnail_url"]]]
    bucket.delete_object.assert_not_awaited()


# =============================================================================
# Фото до сохранения: POST /me/images/upload + POST /me/{id}/images
# =============================================================================

S3_BASE = "https://storage.example.com/bucket"
OWN_IMAGE = {
    "image_url": f"{S3_BASE}/projects/abc.jpg",
    "thumbnail_url": f"{S3_BASE}/projects/abc_thumb1440.webp",
}


@pytest.fixture
def s3_base():
    with (
        patch("app.utils.uploaded_images.settings") as s,
        patch("app.clients.s3.settings") as s3s,
    ):
        for mocked in (s, s3s):
            mocked.S3_PUBLIC_BASE = S3_BASE
            mocked.S3_BUCKET = "bucket"
        yield


def _attach_service(added):
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.mark_manual_edit = AsyncMock()
    repo.add_images_with_limit = AsyncMock(return_value=added)
    service = ProjectService(repo)
    service._resolve_specialist = AsyncMock(return_value=SAMPLE_SPECIALIST)
    service._get_project_for_write = AsyncMock(return_value=SAMPLE_PROJECT_RAW)
    service._check_ownership = AsyncMock()
    service._schedule_typesense_project_sync = MagicMock()
    return service, repo


@pytest.mark.asyncio
async def test_upload_image_file_writes_nothing_to_db():
    repo = MagicMock()
    service = ProjectService(repo)
    service._resolve_specialist = AsyncMock(return_value=SAMPLE_SPECIALIST)

    with patch(
        "app.services.projects.mb_upload_stream", AsyncMock(return_value=MB_UPLOAD_RESULT)
    ) as mock_upload:
        result = await service.upload_image_file(10, AsyncBytesFile())

    assert result == {
        "image_url": MB_UPLOAD_RESULT["public_url"],
        "thumbnail_url": MB_UPLOAD_RESULT["variants"]["thumbnail"],
    }
    assert mock_upload.call_args.kwargs["bucket"] == "projects"
    assert mock_upload.call_args.kwargs["thumbnail_size"] == 1440
    assert repo.method_calls == []


@pytest.mark.asyncio
async def test_upload_image_file_rejects_pdf():
    service = ProjectService(MagicMock())
    service._resolve_specialist = AsyncMock(return_value=SAMPLE_SPECIALIST)
    pdf = AsyncBytesFile()
    pdf.content_type = "application/pdf"

    with pytest.raises(Exception) as exc:
        await service.upload_image_file(10, pdf)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_attach_images_adds_in_order(s3_base):
    added = [{"id": 7, **OWN_IMAGE, "sort_order": 3}]
    service, repo = _attach_service(added)

    with patch("app.services.projects.record_user_activity", AsyncMock()) as mock_activity:
        result = await service.attach_images_to_my_project(10, 1, [OWN_IMAGE])

    assert result == added
    repo.add_images_with_limit.assert_awaited_once_with(1, [OWN_IMAGE], 20)
    service._check_ownership.assert_awaited_once_with(SAMPLE_PROJECT_RAW, 5)
    # Одно событие журнала на сохранение, со списком id, а не по строке на фото.
    assert mock_activity.await_count == 1
    assert mock_activity.await_args.kwargs["metadata"] == {"image_ids": [7]}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "images, detail",
    [
        ([{"image_url": "https://evil.example/x.jpg", "thumbnail_url": "https://evil.example/x.jpg"}],
         "адрес не наш"),
        ([{"image_url": f"{S3_BASE}/company-services/abc.jpg",
           "thumbnail_url": f"{S3_BASE}/company-services/abc_thumb1440.webp"}],
         "адрес не наш"),
        ([{"image_url": f"{S3_BASE}/projects/abc.jpg",
           "thumbnail_url": f"{S3_BASE}/projects/other_thumb1440.webp"}],
         "Превью"),
        ([OWN_IMAGE, OWN_IMAGE], "дважды"),
    ],
)
async def test_attach_images_rejects_foreign_urls(s3_base, images, detail):
    service, repo = _attach_service([])

    with pytest.raises(Exception) as exc:
        await service.attach_images_to_my_project(10, 1, images)

    assert exc.value.status_code == 422
    assert detail in exc.value.detail
    repo.add_images_with_limit.assert_not_awaited()


@pytest.mark.asyncio
async def test_attach_images_over_limit_is_400(s3_base):
    service, _ = _attach_service(None)

    with pytest.raises(Exception) as exc:
        await service.attach_images_to_my_project(10, 1, [OWN_IMAGE])

    assert exc.value.status_code == 400
    assert "20" in exc.value.detail


@pytest.mark.asyncio
async def test_attach_images_refuses_address_without_file(s3_base):
    """Между загрузкой и сохранением файл мог быть освобождён чужим удалением
    того же фото. Привязать адрес без файла — получить битую картинку молча."""
    service, repo = _attach_service([])

    with patch("app.services.projects.missing_files", AsyncMock(return_value=[OWN_IMAGE["image_url"]])):
        with pytest.raises(Exception) as exc:
            await service.attach_images_to_my_project(10, 1, [OWN_IMAGE])

    assert exc.value.status_code == 422
    assert "загрузить заново" in exc.value.detail
    repo.add_images_with_limit.assert_not_awaited()


@patch("app.services.projects.ProjectService.upload_image_file", new_callable=AsyncMock)
def test_upload_image_file_endpoint(mock_upload, client):
    from app.utils import security as sec
    mock_upload.return_value = OWN_IMAGE
    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER
    resp = client.post(
        "/api/projects/me/images/upload",
        files={"file": ("photo.jpg", b"fake-image-bytes", "image/jpeg")},
    )
    app.dependency_overrides.pop(sec.get_current_user, None)
    assert resp.status_code == 201
    assert resp.json() == OWN_IMAGE


@patch("app.services.projects.ProjectService.attach_images_to_my_project", new_callable=AsyncMock)
def test_attach_images_endpoint(mock_attach, client):
    from app.utils import security as sec
    mock_attach.return_value = [{"id": 7, **OWN_IMAGE, "sort_order": 0}]
    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER
    resp = client.post("/api/projects/me/1/images", json={"images": [OWN_IMAGE]})
    app.dependency_overrides.pop(sec.get_current_user, None)
    assert resp.status_code == 201
    assert resp.json()[0]["id"] == 7
    mock_attach.assert_awaited_once_with(user_id=10, project_id=1, images=[OWN_IMAGE])


# =============================================================================
# Админка: фото до сохранения — POST /admin/projects/images/upload + /{id}/images/attach
# =============================================================================

def _admin_attach_service(added, project=SAMPLE_PROJECT_RAW):
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.mark_manual_edit = AsyncMock()
    repo.get_by_id_raw = AsyncMock(return_value=project)
    repo.add_images_with_limit = AsyncMock(return_value=added)
    service = ProjectService(repo)
    service._record_admin_write = AsyncMock()
    service._schedule_typesense_project_sync = MagicMock()
    return service, repo


@pytest.mark.asyncio
async def test_admin_upload_image_file_writes_nothing_to_db():
    repo = MagicMock()
    service = ProjectService(repo)

    with patch(
        "app.services.projects.mb_upload_stream", AsyncMock(return_value=MB_UPLOAD_RESULT)
    ) as mock_upload:
        result = await service.admin_upload_image_file(AsyncBytesFile())

    assert result == {
        "image_url": MB_UPLOAD_RESULT["public_url"],
        "thumbnail_url": MB_UPLOAD_RESULT["variants"]["thumbnail"],
    }
    assert mock_upload.call_args.kwargs["bucket"] == "projects"
    assert mock_upload.call_args.kwargs["thumbnail_size"] == 1440
    assert repo.method_calls == []


@pytest.mark.asyncio
async def test_admin_attach_images_journals_once_and_resyncs(s3_base):
    added = [{"id": 7, **OWN_IMAGE, "sort_order": 3}]
    service, repo = _admin_attach_service(added)

    with patch("app.services.projects.missing_files", AsyncMock(return_value=[])):
        result = await service.admin_attach_images(1, [OWN_IMAGE])

    assert result == added
    repo.add_images_with_limit.assert_awaited_once_with(1, [OWN_IMAGE], 20)
    service._record_admin_write.assert_awaited_once()
    assert service._record_admin_write.await_args.args[3] == {"image_ids": [7]}
    service._schedule_typesense_project_sync.assert_called_once_with(1, [5])
    # Отметка «правил сам специалист» — не про админа.
    repo.mark_manual_edit.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_attach_images_checks_addresses(s3_base):
    service, repo = _admin_attach_service([])
    foreign = {"image_url": "https://evil.example/x.jpg", "thumbnail_url": "https://evil.example/x.jpg"}

    with pytest.raises(Exception) as exc:
        await service.admin_attach_images(1, [foreign])

    assert exc.value.status_code == 422
    repo.add_images_with_limit.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_attach_images_unknown_project():
    from app.services.projects import ProjectNotFound

    service, repo = _admin_attach_service([], project=None)
    with pytest.raises(ProjectNotFound):
        await service.admin_attach_images(999, [OWN_IMAGE])
    repo.add_images_with_limit.assert_not_awaited()


@pytest.fixture
def as_admin():
    from app.utils.admin_auth import require_admin

    app.dependency_overrides[require_admin] = lambda: ADMIN_USER
    yield
    app.dependency_overrides.pop(require_admin, None)


@patch("app.services.projects.ProjectService.admin_upload_image_file", new_callable=AsyncMock)
def test_admin_upload_image_file_endpoint(mock_upload, client, as_admin):
    mock_upload.return_value = OWN_IMAGE
    resp = client.post(
        "/api/admin/projects/images/upload",
        files={"file": ("photo.jpg", b"fake-image-bytes", "image/jpeg")},
    )
    assert resp.status_code == 201
    assert resp.json() == OWN_IMAGE


@patch("app.services.projects.ProjectService.admin_attach_images", new_callable=AsyncMock)
def test_admin_attach_images_endpoint(mock_attach, client, as_admin):
    mock_attach.return_value = [{"id": 7, **OWN_IMAGE, "sort_order": 0}]
    resp = client.post("/api/admin/projects/1/images/attach", json={"images": [OWN_IMAGE]})
    assert resp.status_code == 201
    assert resp.json()[0]["id"] == 7
    mock_attach.assert_awaited_once_with(1, [OWN_IMAGE])


def test_admin_upload_image_file_endpoint_needs_admin(client):
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER
    resp = client.post(
        "/api/admin/projects/images/upload",
        files={"file": ("photo.jpg", b"fake-image-bytes", "image/jpeg")},
    )
    app.dependency_overrides.pop(sec.get_current_user, None)
    assert resp.status_code in (401, 403)


# =============================================================================
# Планировки до сохранения: POST /me/plans/upload + POST /me/{id}/plans
# =============================================================================

OWN_PLAN_IMAGE = {
    "file_url": f"{S3_BASE}/project-plans/abc.jpg",
    "thumbnail_url": f"{S3_BASE}/project-plans/abc_thumb512.webp",
    "file_name": "план.jpg",
    "content_type": "image/jpeg",
}
OWN_PLAN_PDF = {
    "file_url": f"{S3_BASE}/project-plans/def.pdf",
    "thumbnail_url": None,
    "file_name": "чертёж.pdf",
    "content_type": "application/pdf",
}


def _plan_service(added):
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.mark_manual_edit = AsyncMock()
    repo.add_plans_with_limit = AsyncMock(return_value=added)
    service = ProjectService(repo)
    service._resolve_specialist = AsyncMock(return_value=SAMPLE_SPECIALIST)
    service._get_project_for_write = AsyncMock(return_value=SAMPLE_PROJECT_RAW)
    service._check_ownership = AsyncMock()
    return service, repo


@pytest.mark.asyncio
async def test_upload_plan_file_image_writes_nothing_to_db():
    repo = MagicMock()
    service = ProjectService(repo)
    service._resolve_specialist = AsyncMock(return_value=SAMPLE_SPECIALIST)

    with patch(
        "app.services.projects.mb_upload_stream", AsyncMock(return_value=MB_UPLOAD_RESULT)
    ) as mock_upload:
        result = await service.upload_plan_file(10, AsyncBytesFile())

    assert result == {
        "file_url": MB_UPLOAD_RESULT["public_url"],
        "thumbnail_url": MB_UPLOAD_RESULT["variants"]["thumbnail"],
        "file_name": "photo.jpg",
        "content_type": "image/jpeg",
    }
    kwargs = mock_upload.call_args.kwargs
    assert kwargs["bucket"] == "project-plans"
    assert kwargs["generate_thumbnail"] is True
    assert kwargs["max_size"] == 50 * 1024 * 1024
    assert repo.method_calls == []


@pytest.mark.asyncio
async def test_upload_plan_file_pdf_has_no_thumbnail():
    service = ProjectService(MagicMock())
    service._resolve_specialist = AsyncMock(return_value=SAMPLE_SPECIALIST)
    pdf = AsyncBytesFile()
    pdf.filename = "чертёж.pdf"
    pdf.content_type = "application/pdf"
    pdf_result = {"public_url": f"{S3_BASE}/project-plans/def.pdf", "variants": {}}

    with patch(
        "app.services.projects.mb_upload_stream", AsyncMock(return_value=pdf_result)
    ) as mock_upload:
        result = await service.upload_plan_file(10, pdf)

    assert result["thumbnail_url"] is None
    assert result["content_type"] == "application/pdf"
    assert result["file_name"] == "чертёж.pdf"
    assert mock_upload.call_args.kwargs["generate_thumbnail"] is False


@pytest.mark.asyncio
async def test_upload_plan_file_rejects_other_types():
    service = ProjectService(MagicMock())
    service._resolve_specialist = AsyncMock(return_value=SAMPLE_SPECIALIST)
    doc = AsyncBytesFile()
    doc.content_type = "text/html"

    with pytest.raises(Exception) as exc:
        await service.upload_plan_file(10, doc)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_attach_plans_adds_in_order_and_recomputes_quality(s3_base):
    added = [
        {"id": 8, **OWN_PLAN_IMAGE, "sort_order": 0},
        {"id": 9, **OWN_PLAN_PDF, "sort_order": 1},
    ]
    service, repo = _plan_service(added)

    with (
        patch("app.services.projects.missing_files", AsyncMock(return_value=[])),
        patch("app.services.projects.recompute_project_quality", MagicMock()) as mock_quality,
        patch("app.services.projects.schedule") as mock_schedule,
    ):
        result = await service.attach_plans_to_my_project(10, 1, [OWN_PLAN_IMAGE, OWN_PLAN_PDF])

    assert result == added
    repo.add_plans_with_limit.assert_awaited_once_with(1, [OWN_PLAN_IMAGE, OWN_PLAN_PDF], 20)
    service._check_ownership.assert_awaited_once_with(SAMPLE_PROJECT_RAW, 5)
    repo.mark_manual_edit.assert_awaited_once_with(1)
    mock_quality.assert_called_once_with(repo.pool, 1)
    mock_schedule.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "plans, detail",
    [
        ([{**OWN_PLAN_IMAGE, "file_url": "https://evil.example/x.jpg"}], "адрес не наш"),
        ([{**OWN_PLAN_IMAGE, "file_url": f"{S3_BASE}/projects/abc.jpg",
           "thumbnail_url": f"{S3_BASE}/projects/abc_thumb512.webp"}], "адрес не наш"),
        ([{**OWN_PLAN_IMAGE, "thumbnail_url": f"{S3_BASE}/project-plans/other_thumb512.webp"}],
         "Превью"),
        ([{**OWN_PLAN_IMAGE, "thumbnail_url": None}], "Превью"),
        ([{**OWN_PLAN_PDF, "content_type": "image/jpeg"}], "Тип файла"),
        ([{**OWN_PLAN_IMAGE, "content_type": "application/pdf"}], "Тип файла"),
        ([{**OWN_PLAN_PDF, "thumbnail_url": f"{S3_BASE}/project-plans/def_thumb512.webp"}],
         "превью"),
        ([OWN_PLAN_PDF, OWN_PLAN_PDF], "дважды"),
    ],
)
async def test_attach_plans_rejects_foreign_urls(s3_base, plans, detail):
    service, repo = _plan_service([])

    with pytest.raises(Exception) as exc:
        await service.attach_plans_to_my_project(10, 1, plans)

    assert exc.value.status_code == 422
    assert detail in exc.value.detail
    repo.add_plans_with_limit.assert_not_awaited()


@pytest.mark.asyncio
async def test_attach_plans_over_limit_is_400(s3_base):
    service, repo = _plan_service(None)

    with patch("app.services.projects.missing_files", AsyncMock(return_value=[])):
        with pytest.raises(Exception) as exc:
            await service.attach_plans_to_my_project(10, 1, [OWN_PLAN_PDF])

    assert exc.value.status_code == 400
    assert "20" in exc.value.detail
    repo.mark_manual_edit.assert_not_awaited()


@pytest.mark.asyncio
async def test_attach_plans_refuses_address_without_file(s3_base):
    service, repo = _plan_service([])

    with patch("app.services.projects.missing_files", AsyncMock(return_value=[OWN_PLAN_PDF["file_url"]])):
        with pytest.raises(Exception) as exc:
            await service.attach_plans_to_my_project(10, 1, [OWN_PLAN_PDF])

    assert exc.value.status_code == 422
    assert "загрузить заново" in exc.value.detail
    repo.add_plans_with_limit.assert_not_awaited()


@patch("app.services.projects.ProjectService.upload_plan_file", new_callable=AsyncMock)
def test_upload_plan_file_endpoint(mock_upload, client):
    from app.utils import security as sec
    mock_upload.return_value = OWN_PLAN_PDF
    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER
    resp = client.post(
        "/api/projects/me/plans/upload",
        files={"file": ("plan.pdf", b"%PDF-1.4", "application/pdf")},
    )
    app.dependency_overrides.pop(sec.get_current_user, None)
    assert resp.status_code == 201
    assert resp.json() == OWN_PLAN_PDF


@patch("app.services.projects.ProjectService.attach_plans_to_my_project", new_callable=AsyncMock)
def test_attach_plans_endpoint(mock_attach, client):
    from app.utils import security as sec
    mock_attach.return_value = [{"id": 9, **OWN_PLAN_PDF, "sort_order": 0}]
    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER
    resp = client.post("/api/projects/me/1/plans", json={"plans": [OWN_PLAN_PDF]})
    app.dependency_overrides.pop(sec.get_current_user, None)
    assert resp.status_code == 201
    assert resp.json()[0]["id"] == 9
    mock_attach.assert_awaited_once_with(user_id=10, project_id=1, plans=[OWN_PLAN_PDF])


def test_attach_plans_endpoint_rejects_unknown_content_type(client):
    from app.utils import security as sec
    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER
    resp = client.post(
        "/api/projects/me/1/plans",
        json={"plans": [{**OWN_PLAN_PDF, "content_type": "text/html"}]},
    )
    app.dependency_overrides.pop(sec.get_current_user, None)
    assert resp.status_code == 422


# =============================================================================
# PUT /api/projects/me/{project_id}/images/order
# =============================================================================

@patch("app.services.projects.fetch_and_upsert_project", new_callable=AsyncMock)
def test_reorder_images_success(mock_ts, client):
    """Переупорядочивание возвращает 200 со списком изображений в новом порядке"""
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER

    reordered_images = [
        {"id": 2, "image_url": "/img2.jpg", "thumbnail_url": "/img2_thumb.jpg", "sort_order": 0},
        {"id": 1, "image_url": "/img1.jpg", "thumbnail_url": "/img1_thumb.jpg", "sort_order": 1},
    ]

    with patch("app.services.projects.ProjectService.reorder_images_my_project", new_callable=AsyncMock) as mock_reorder:
        mock_reorder.return_value = reordered_images

        response = client.put(
            "/api/projects/me/1/images/order",
            json={"images": [{"id": 2, "sort_order": 0}, {"id": 1, "sort_order": 1}]},
        )

    app.dependency_overrides.pop(sec.get_current_user, None)

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    assert data[0]["id"] == 2
    assert data[0]["sort_order"] == 0
    assert data[1]["id"] == 1
    assert data[1]["sort_order"] == 1


# =============================================================================
# Image rotation — request model
# =============================================================================

def test_rotate_request_model_rejects_bad_degrees():
    from pydantic import ValidationError as PydErr
    from app.models.projects import ProjectImageRotate

    assert ProjectImageRotate(degrees=90).degrees == 90
    for bad in (0, 45, 360, -90):
        with pytest.raises(PydErr):
            ProjectImageRotate(degrees=bad)


# =============================================================================
# Image rotation — service layer (in-place via MediaBucket Rotate)
# =============================================================================

@pytest.mark.asyncio
async def test_rotate_image_in_my_project_calls_mb_rotate():
    """Поворот идёт одной командой в MediaBucket; запись в БД не меняется."""
    repo = MagicMock()
    repo.mark_manual_edit = AsyncMock()
    repo.get_image_by_id = AsyncMock(return_value={
        "id": 42, "project_id": 1,
        "image_url": "/static/mediabucket/projects/old.jpg",
        "thumbnail_url": "/static/mediabucket/projects/old_thumb.webp",
        "sort_order": 2,
    })
    service = ProjectService(repo)
    service._resolve_specialist = AsyncMock(return_value=SAMPLE_SPECIALIST)
    service._get_project_for_write = AsyncMock(return_value=SAMPLE_PROJECT_RAW)
    service._check_ownership = AsyncMock()

    with (
        patch("app.services.projects.mb_rotate", AsyncMock(return_value=True)) as mock_rot,
        patch("app.services.projects.fetch_and_upsert_project", new_callable=AsyncMock),
        patch("app.services.projects.fetch_and_upsert_specialist", new_callable=AsyncMock),
    ):
        result = await service.rotate_image_in_my_project(10, 1, 42, 90)

    assert result["id"] == 42
    assert result["sort_order"] == 2          # URL и порядок не тронуты
    assert result["image_url"] == "/static/mediabucket/projects/old.jpg"  # тот же URL
    mock_rot.assert_awaited_once_with("/static/mediabucket/projects/old.jpg", 90)


@pytest.mark.asyncio
async def test_rotate_image_wrong_project_raises():
    from app.exceptions import ValidationError
    repo = MagicMock()
    repo.get_image_by_id = AsyncMock(return_value={"id": 42, "project_id": 999})
    service = ProjectService(repo)
    service._resolve_specialist = AsyncMock(return_value=SAMPLE_SPECIALIST)
    service._get_project_for_write = AsyncMock(return_value=SAMPLE_PROJECT_RAW)
    service._check_ownership = AsyncMock()

    with pytest.raises(ValidationError):
        await service.rotate_image_in_my_project(10, 1, 42, 90)


@pytest.mark.asyncio
async def test_rotate_image_raises_when_mb_rotate_fails():
    from app.exceptions import ValidationError
    repo = MagicMock()
    repo.get_image_by_id = AsyncMock(return_value={
        "id": 42, "project_id": 1,
        "image_url": "/static/mediabucket/projects/old.jpg",
        "thumbnail_url": "/static/mediabucket/projects/old_thumb.webp",
        "sort_order": 2,
    })
    service = ProjectService(repo)
    service._resolve_specialist = AsyncMock(return_value=SAMPLE_SPECIALIST)
    service._get_project_for_write = AsyncMock(return_value=SAMPLE_PROJECT_RAW)
    service._check_ownership = AsyncMock()

    with patch("app.services.projects.mb_rotate", AsyncMock(return_value=False)):
        with pytest.raises(ValidationError):
            await service.rotate_image_in_my_project(10, 1, 42, 90)


@pytest.mark.asyncio
async def test_admin_rotate_image_calls_mb_rotate():
    repo = MagicMock()
    repo.get_by_id_raw = AsyncMock(return_value=SAMPLE_PROJECT_RAW)
    repo.get_image_by_id = AsyncMock(return_value={
        "id": 42, "project_id": 1,
        "image_url": "/static/mediabucket/projects/old.jpg",
        "thumbnail_url": "/static/mediabucket/projects/old_thumb.webp",
        "sort_order": 0,
    })
    service = ProjectService(repo)

    with (
        patch("app.services.projects.mb_rotate", AsyncMock(return_value=True)) as mock_rot,
        patch("app.services.projects.fetch_and_upsert_project", new_callable=AsyncMock),
        patch("app.services.projects.fetch_and_upsert_specialist", new_callable=AsyncMock),
    ):
        result = await service.admin_rotate_image(1, 42, 270)

    assert result["id"] == 42
    mock_rot.assert_awaited_once_with("/static/mediabucket/projects/old.jpg", 270)


# =============================================================================
# Image rotation — router endpoints
# =============================================================================

@patch("app.services.projects.ProjectService.rotate_image_in_my_project", new_callable=AsyncMock)
def test_rotate_endpoint_me_success(mock_rotate, client):
    from app.utils import security as sec
    mock_rotate.return_value = {
        "id": 42, "image_url": "/projects/new.jpg",
        "thumbnail_url": "/projects/new_thumb.jpg", "sort_order": 0,
    }
    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER
    resp = client.post("/api/projects/me/1/images/42/rotate", json={"degrees": 90})
    app.dependency_overrides.pop(sec.get_current_user, None)
    assert resp.status_code == 200
    assert resp.json()["id"] == 42
    mock_rotate.assert_awaited_once_with(SPECIALIST_USER["id"], 1, 42, 90)


def test_rotate_endpoint_me_rejects_bad_degrees(client):
    from app.utils import security as sec
    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER
    resp = client.post("/api/projects/me/1/images/42/rotate", json={"degrees": 45})
    app.dependency_overrides.pop(sec.get_current_user, None)
    assert resp.status_code == 422


@patch("app.services.projects.ProjectService.admin_rotate_image", new_callable=AsyncMock)
def test_rotate_endpoint_admin_success(mock_rotate, client):
    from app.utils import security as sec
    mock_rotate.return_value = {
        "id": 42, "image_url": "/projects/new.jpg",
        "thumbnail_url": "/projects/new_thumb.jpg", "sort_order": 0,
    }
    app.dependency_overrides[sec.get_current_user] = lambda: ADMIN_USER
    resp = client.post("/api/projects/1/images/42/rotate", json={"degrees": 270})
    app.dependency_overrides.pop(sec.get_current_user, None)
    assert resp.status_code == 200
    mock_rotate.assert_awaited_once_with(1, 42, 270)


def test_rotate_endpoint_admin_forbidden_for_non_admin(client):
    from app.utils import security as sec
    app.dependency_overrides[sec.get_current_user] = lambda: SPECIALIST_USER
    resp = client.post("/api/projects/1/images/42/rotate", json={"degrees": 90})
    app.dependency_overrides.pop(sec.get_current_user, None)
    assert resp.status_code == 403
