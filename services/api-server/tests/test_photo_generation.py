import json
from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.datastructures import Headers, UploadFile

from app.database import get_db_pool
from app.exceptions import NotFoundError
from app.models import UserType
from app.models.photo_generation import (
    PhotoGenerationAdminSetBalanceRequest,
    PhotoGenerationRequestCreate,
)
from app.redis import get_redis
from app.routers.photo_generation import get_photo_generation_service, router
from app.services.photo_generation import PhotoGenerationService
from app.utils import security

JOB_ID = 100
PHOTO_ID = 200


def _valid_session() -> dict:
    return {
        "id": 10,
        "oauth_account_id": 42,
        "refresh_token_hash": "refresh-hash",
        "device_id": "device-1",
        "platform": "ios",
        "ip_address": None,
        "user_agent": None,
        "expires_at": datetime.now(UTC) + timedelta(days=1),
        "last_used_at": datetime.now(UTC),
        "is_revoked": False,
    }


def _fake_service() -> AsyncMock:
    service = AsyncMock(spec=PhotoGenerationService)
    service.list_styles = AsyncMock(return_value=[
        {"id": 1, "name": "Minimalism", "slug": "minimalism", "sort_order": 10},
        {"id": 2, "name": "Modern", "slug": "modern", "sort_order": 20},
    ])
    service.create_request = AsyncMock(return_value={
        "id": JOB_ID,
        "status": "pending",
        "message": "Фото будет сгенерировано",
    })
    service.run_generation = AsyncMock()
    service.get_job_status = AsyncMock(return_value={
        "status": "completed",
        "result": {
            "image_url": "/photo-generation/results/generated.jpg",
            "thumbnail_url": "/photo-generation/results/generated_thumb.webp",
        },
    })
    service.list_generated_photos = AsyncMock(return_value={
        "items": [{
            "id": PHOTO_ID,
            "generation_job_id": JOB_ID,
            "folder_id": None,
            "image_url": "/photo-generation/results/generated.jpg",
            "thumbnail_url": "/photo-generation/results/generated_thumb.webp",
            "source_url": "https://example.test/source.jpg",
            "created_at": datetime.now(UTC),
        }],
        "total": 1,
        "page": 1,
        "page_size": 20,
    })
    service.get_balance = AsyncMock(return_value={
        "balance": 1000,
        "reserved_balance": 20,
        "available_balance": 980,
        "topup_min_kopecks": 1000,
        "topup_enabled": True,
        "generation_enabled": True,
    })
    service.list_transactions = AsyncMock(return_value={
        "items": [{
            "id": 501,
            "amount": -20,
            "type": "debit",
            "status": "pending",
            "description": "Резерв средств на генерацию фото",
            "meta": {"generation_job_id": JOB_ID},
            "created_at": datetime.now(UTC),
        }],
        "total": 1,
        "page": 1,
        "page_size": 20,
    })
    service.admin_set_balance = AsyncMock(return_value={
        "account_id": 1,
        "previous_balance": 5,
        "balance": 500,
        "reserved_balance": 0,
        "available_balance": 500,
        "delta": 495,
        "transaction_id": 700,
    })
    service.delete_photos = AsyncMock(return_value=1)
    service.create_folder = AsyncMock(return_value={
        "id": 9,
        "name": "Ideas",
        "sort_order": 0,
        "photo_count": 0,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    })
    service.list_folders = AsyncMock(return_value=[{
        "id": 9,
        "name": "Ideas",
        "sort_order": 0,
        "photo_count": 1,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    }])
    service.update_folder = AsyncMock(return_value={
        "id": 9,
        "name": "Updated",
        "sort_order": 0,
        "photo_count": 0,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    })
    service.delete_folder = AsyncMock()
    service.move_photos_to_folder = AsyncMock(return_value=1)
    service.remove_photos_from_folder = AsyncMock(return_value=1)
    service.upload_style_image = AsyncMock(return_value={
        "id": 1,
        "name": "Minimalism",
        "slug": "minimalism",
        "sort_order": 10,
        "image_url": "/photo-generation/styles/style_1.jpg",
        "thumbnail_url": "/photo-generation/styles/style_1_thumb.jpg",
    })
    service.upload_facade_style_image = AsyncMock(return_value={
        "id": 4,
        "name": "Barnhouse",
        "slug": "barnhouse",
        "sort_order": 10,
        "image_url": "/photo-generation/facade-styles/facade_style_4.jpg",
        "thumbnail_url": "/photo-generation/facade-styles/facade_style_4_thumb.jpg",
    })
    service.upload_building_type_image = AsyncMock(return_value={
        "id": 3,
        "name": "House",
        "slug": "house",
        "sort_order": 10,
        "image_url": "/photo-generation/building-types/building_type_3.jpg",
        "thumbnail_url": "/photo-generation/building-types/building_type_3_thumb.jpg",
    })
    service.get_before_after_page = AsyncMock(return_value={
        "photos": [{
            "before": "/photo-generation/before-after/before.jpg",
            "after": "/photo-generation/before-after/after.jpg",
        }],
        "presets": [{
            "id": 2,
            "mode": "architecture",
            "room_id": None,
            "style_id": 18,
            "building_type_id": 4,
            "photo": "/photo-generation/presets/architecture.jpg",
            "thumbnail": "/photo-generation/presets/architecture_thumb.jpg",
        }],
        "projects": [{
            "id": 3,
            "photo": "/photo-generation/project-placeholders/project.jpg",
        }],
    })
    service.list_admin_before_after_photos = AsyncMock(return_value=[{
        "id": 1,
        "before": "/photo-generation/before-after/before.jpg",
        "after": "/photo-generation/before-after/after.jpg",
        "sort_order": 10,
        "is_active": True,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    }])
    service.create_before_after_photo = AsyncMock(return_value={
        "id": 1,
        "before": "/photo-generation/before-after/before.jpg",
        "after": "/photo-generation/before-after/after.jpg",
        "sort_order": 10,
        "is_active": True,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    })
    service.update_before_after_photo = AsyncMock(return_value={
        "id": 1,
        "before": "/photo-generation/before-after/before-new.jpg",
        "after": "/photo-generation/before-after/after.jpg",
        "sort_order": 20,
        "is_active": False,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    })
    service.delete_before_after_photo = AsyncMock()
    service.list_admin_presets = AsyncMock(return_value=[{
        "id": 2,
        "mode": "architecture",
        "room_id": None,
        "style_id": 18,
        "building_type_id": 4,
        "photo": "/photo-generation/presets/architecture.jpg",
        "thumbnail": "/photo-generation/presets/architecture_thumb.jpg",
        "sort_order": 10,
        "is_active": True,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    }])
    service.create_preset = AsyncMock(return_value={
        "id": 2,
        "mode": "architecture",
        "room_id": None,
        "style_id": 18,
        "building_type_id": 4,
        "photo": "/photo-generation/presets/architecture.jpg",
        "thumbnail": "/photo-generation/presets/architecture_thumb.jpg",
        "sort_order": 10,
        "is_active": True,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    })
    service.update_preset = AsyncMock(return_value={
        "id": 2,
        "mode": "architecture",
        "room_id": None,
        "style_id": 18,
        "building_type_id": 4,
        "photo": "/photo-generation/presets/architecture-new.jpg",
        "thumbnail": "/photo-generation/presets/architecture-new_thumb.jpg",
        "sort_order": 20,
        "is_active": False,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    })
    service.delete_preset = AsyncMock()
    service.list_admin_project_placeholders = AsyncMock(return_value=[{
        "id": 3,
        "photo": "/photo-generation/project-placeholders/project.jpg",
        "sort_order": 10,
        "is_active": True,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    }])
    service.create_project_placeholder = AsyncMock(return_value={
        "id": 3,
        "photo": "/photo-generation/project-placeholders/project.jpg",
        "sort_order": 10,
        "is_active": True,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    })
    service.delete_project_placeholder = AsyncMock()
    service.get_price = AsyncMock(return_value={"price": 20})
    service.admin_get_price = AsyncMock(return_value={
        "price": 20,
        "updated_by": None,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    })
    service.admin_set_price = AsyncMock(return_value={
        "price": 35,
        "updated_by": 1,
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
    })
    return service


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router, prefix="/api/mobile")

    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=_valid_session())
    redis = MagicMock()
    redis.get = AsyncMock(return_value=json.dumps({
        "oauth_account_id": 42,
        "refresh_token_hash": "refresh-hash",
    }))
    service = _fake_service()

    app.dependency_overrides[get_db_pool] = lambda: pool
    app.dependency_overrides[get_redis] = lambda: redis
    app.dependency_overrides[get_photo_generation_service] = lambda: service
    app.dependency_overrides[security.get_current_user] = lambda: {
        "id": 1,
        "username": "admin",
        "user_type": UserType.ADMIN,
    }
    app.dependency_overrides[security.get_current_user_optional] = lambda: {
        "id": 1,
        "username": "admin",
        "user_type": UserType.ADMIN,
    }

    yield TestClient(app), service, pool, redis

    app.dependency_overrides.clear()


def test_list_styles_is_public(client):
    c, service, _, _ = client

    response = c.get("/api/mobile/photo-generation/styles")

    assert response.status_code == 200
    assert response.json()[0]["slug"] == "minimalism"
    service.list_styles.assert_awaited_once()


def test_upload_style_image_requires_admin_and_returns_updated_style(client):
    c, service, _, _ = client

    response = c.post(
        "/api/mobile/photo-generation/styles/1/image",
        files={"file": ("style.jpg", b"image-bytes", "image/jpeg")},
    )

    assert response.status_code == 200, response.text
    assert response.json()["thumbnail_url"] == "/photo-generation/styles/style_1_thumb.jpg"
    service.upload_style_image.assert_awaited_once()
    assert service.upload_style_image.await_args.args[0] == 1


def test_upload_facade_style_image_requires_admin_and_returns_updated_style(client):
    c, service, _, _ = client

    response = c.post(
        "/api/mobile/photo-generation/facade-styles/4/image",
        files={"file": ("facade.jpg", b"image-bytes", "image/jpeg")},
    )

    assert response.status_code == 200, response.text
    assert response.json()["thumbnail_url"] == (
        "/photo-generation/facade-styles/facade_style_4_thumb.jpg"
    )
    service.upload_facade_style_image.assert_awaited_once()
    assert service.upload_facade_style_image.await_args.args[0] == 4


def test_upload_building_type_image_requires_admin_and_returns_updated_type(client):
    c, service, _, _ = client

    response = c.post(
        "/api/mobile/photo-generation/building-types/3/image",
        files={"file": ("house.webp", b"image-bytes", "image/webp")},
    )

    assert response.status_code == 200, response.text
    assert response.json()["thumbnail_url"] == (
        "/photo-generation/building-types/building_type_3_thumb.jpg"
    )
    service.upload_building_type_image.assert_awaited_once()
    assert service.upload_building_type_image.await_args.args[0] == 3


def test_get_before_after_page_returns_two_sections(client):
    c, service, _, _ = client

    response = c.get("/api/mobile/photo-generation/before-after")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "photos": [{
            "before": "/photo-generation/before-after/before.jpg",
            "after": "/photo-generation/before-after/after.jpg",
        }],
        "presets": [{
            "id": 2,
            "mode": "architecture",
            "room_id": None,
            "style_id": 18,
            "building_type_id": 4,
            "photo": "/photo-generation/presets/architecture.jpg",
            "thumbnail": "/photo-generation/presets/architecture_thumb.jpg",
        }],
        "projects": [{
            "id": 3,
            "photo": "/photo-generation/project-placeholders/project.jpg",
        }],
    }
    service.get_before_after_page.assert_awaited_once()


def test_admin_before_after_photos_crud_routes(client):
    c, service, _, _ = client

    list_response = c.get("/api/mobile/photo-generation/admin/before-after/photos")
    assert list_response.status_code == 200, list_response.text
    assert list_response.json()[0]["id"] == 1

    create_response = c.post(
        "/api/mobile/photo-generation/admin/before-after/photos",
        data={"sort_order": "10", "is_active": "true"},
        files={
            "before_file": ("before.jpg", b"before-bytes", "image/jpeg"),
            "after_file": ("after.jpg", b"after-bytes", "image/jpeg"),
        },
    )
    assert create_response.status_code == 201, create_response.text
    assert create_response.json()["before"].endswith("/photo-generation/before-after/before.jpg")

    update_response = c.patch(
        "/api/mobile/photo-generation/admin/before-after/photos/1",
        data={"sort_order": "20", "is_active": "false"},
        files={"before_file": ("before-new.jpg", b"before-new", "image/jpeg")},
    )
    assert update_response.status_code == 200, update_response.text
    assert update_response.json()["is_active"] is False

    delete_response = c.delete("/api/mobile/photo-generation/admin/before-after/photos/1")
    assert delete_response.status_code == 204
    service.list_admin_before_after_photos.assert_awaited_once()
    service.create_before_after_photo.assert_awaited_once()
    service.update_before_after_photo.assert_awaited_once()
    service.delete_before_after_photo.assert_awaited_once_with(1)


def test_admin_before_after_presets_crud_routes(client):
    c, service, _, _ = client

    list_response = c.get("/api/mobile/photo-generation/admin/before-after/presets")
    assert list_response.status_code == 200, list_response.text
    assert list_response.json()[0]["id"] == 2

    create_response = c.post(
        "/api/mobile/photo-generation/admin/before-after/presets",
        data={
            "mode": "architecture",
            "style_id": "18",
            "building_type_id": "4",
            "sort_order": "10",
            "is_active": "true",
        },
        files={"file": ("preset.jpg", b"preset-bytes", "image/jpeg")},
    )
    assert create_response.status_code == 201, create_response.text
    assert create_response.json()["building_type_id"] == 4

    update_response = c.patch(
        "/api/mobile/photo-generation/admin/before-after/presets/2",
        data={"sort_order": "20", "is_active": "false"},
        files={"file": ("preset-new.jpg", b"preset-new", "image/jpeg")},
    )
    assert update_response.status_code == 200, update_response.text
    assert update_response.json()["is_active"] is False

    delete_response = c.delete("/api/mobile/photo-generation/admin/before-after/presets/2")
    assert delete_response.status_code == 204
    service.list_admin_presets.assert_awaited_once()
    service.create_preset.assert_awaited_once()
    service.update_preset.assert_awaited_once()
    service.delete_preset.assert_awaited_once_with(2)


def test_admin_before_after_projects_create_and_delete_routes(client):
    c, service, _, _ = client

    list_response = c.get("/api/mobile/photo-generation/admin/before-after/projects")
    assert list_response.status_code == 200, list_response.text
    assert list_response.json()[0]["id"] == 3

    create_response = c.post(
        "/api/mobile/photo-generation/admin/before-after/projects",
        data={"sort_order": "10", "is_active": "true"},
        files={"file": ("project.jpg", b"project-bytes", "image/jpeg")},
    )
    assert create_response.status_code == 201, create_response.text
    assert create_response.json()["photo"].endswith(
        "/photo-generation/project-placeholders/project.jpg"
    )

    delete_response = c.delete("/api/mobile/photo-generation/admin/before-after/projects/3")
    assert delete_response.status_code == 204
    service.list_admin_project_placeholders.assert_awaited_once()
    service.create_project_placeholder.assert_awaited_once()
    service.delete_project_placeholder.assert_awaited_once_with(3)


def test_admin_set_balance_returns_delta(client):
    c, service, _, _ = client

    response = c.post(
        "/api/mobile/photo-generation/admin/balance",
        json={
            "account_id": 1,
            "balance": 500,
            "reason": "manual test top up",
        },
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "account_id": 1,
        "previous_balance": 5,
        "balance": 500,
        "reserved_balance": 0,
        "available_balance": 500,
        "delta": 495,
        "transaction_id": 700,
    }
    service.admin_set_balance.assert_awaited_once()
    assert service.admin_set_balance.await_args.kwargs["admin_user_id"] == 1


@pytest.mark.asyncio
@patch("app.services.photo_generation.delete_file", new_callable=AsyncMock)
@patch("app.services.photo_generation.upload_image", new_callable=AsyncMock)
async def test_upload_style_image_generates_thumbnail(mock_upload, mock_delete):
    repo = MagicMock()
    repo.get_style_by_scope = AsyncMock(return_value={
        "id": 1,
        "name": "Minimalism",
        "slug": "minimalism",
        "sort_order": 10,
        "image_url": "/old/style.jpg",
        "thumbnail_url": "/old/style_thumb.jpg",
    })
    repo.set_style_image_url = AsyncMock(return_value={
        "id": 1,
        "name": "Minimalism",
        "slug": "minimalism",
        "sort_order": 10,
        "image_url": "/photo-generation/styles/style_1.jpg",
        "thumbnail_url": "/photo-generation/styles/style_1_thumb.jpg",
    })
    mock_upload.return_value = {
        "public_url": "https://cdn.test/photo-generation/styles/style_1.jpg",
        "variants": {
            "thumbnail": "https://cdn.test/photo-generation/styles/style_1_thumb.jpg",
        },
    }
    file = UploadFile(
        file=BytesIO(b"image-bytes"),
        filename="style.jpg",
        headers=Headers({"content-type": "image/jpeg"}),
    )

    result = await PhotoGenerationService(repo).upload_style_image(1, file)

    assert result["thumbnail_url"] == "/photo-generation/styles/style_1_thumb.jpg"
    mock_upload.assert_awaited_once()
    assert mock_upload.await_args.kwargs["generate_thumbnail"] is True
    assert mock_upload.await_args.kwargs["bucket"] == "photo-generation/styles"
    repo.get_style_by_scope.assert_awaited_once_with(1, "interior")
    repo.set_style_image_url.assert_awaited_once_with(
        1,
        "https://cdn.test/photo-generation/styles/style_1.jpg",
        "https://cdn.test/photo-generation/styles/style_1_thumb.jpg",
    )
    mock_delete.assert_any_await("/old/style.jpg")
    mock_delete.assert_any_await("/old/style_thumb.jpg")


@pytest.mark.asyncio
@patch("app.services.photo_generation.upload_image", new_callable=AsyncMock)
async def test_create_before_after_photo_uploads_before_and_after(mock_upload):
    repo = MagicMock()
    now = datetime.now(UTC)
    repo.create_before_after_photo = AsyncMock(return_value={
        "id": 1,
        "before": "/photo-generation/before-after/before.jpg",
        "after": "/photo-generation/before-after/after.jpg",
        "sort_order": 10,
        "is_active": True,
        "created_at": now,
        "updated_at": now,
    })
    mock_upload.side_effect = [
        {
            "public_url": "https://cdn.test/photo-generation/before-after/before.jpg",
            "variants": {
                "thumbnail": "https://cdn.test/photo-generation/before-after/before_thumb.jpg",
            },
        },
        {
            "public_url": "https://cdn.test/photo-generation/before-after/after.jpg",
            "variants": {
                "thumbnail": "https://cdn.test/photo-generation/before-after/after_thumb.jpg",
            },
        },
    ]
    before_file = UploadFile(
        file=BytesIO(b"before-bytes"),
        filename="before.jpg",
        headers=Headers({"content-type": "image/jpeg"}),
    )
    after_file = UploadFile(
        file=BytesIO(b"after-bytes"),
        filename="after.jpg",
        headers=Headers({"content-type": "image/jpeg"}),
    )

    result = await PhotoGenerationService(repo).create_before_after_photo(
        before_file=before_file,
        after_file=after_file,
        sort_order=10,
        is_active=True,
    )

    assert result.id == 1
    assert mock_upload.await_count == 2
    repo.create_before_after_photo.assert_awaited_once()
    assert repo.create_before_after_photo.await_args.kwargs["before_image_url"] == (
        "https://cdn.test/photo-generation/before-after/before.jpg"
    )
    assert repo.create_before_after_photo.await_args.kwargs["after_image_url"] == (
        "https://cdn.test/photo-generation/before-after/after.jpg"
    )


@pytest.mark.asyncio
@patch("app.services.photo_generation.upload_image", new_callable=AsyncMock)
async def test_create_architecture_preset_validates_scope_and_building_type(mock_upload):
    repo = MagicMock()
    now = datetime.now(UTC)
    repo.get_style_by_scope = AsyncMock(return_value={"id": 18})
    repo.get_building_type = AsyncMock(return_value={"id": 4})
    repo.create_preset = AsyncMock(return_value={
        "id": 2,
        "mode": "architecture",
        "room_id": None,
        "style_id": 18,
        "building_type_id": 4,
        "photo": "/photo-generation/presets/architecture.jpg",
        "thumbnail": "/photo-generation/presets/architecture_thumb.jpg",
        "sort_order": 10,
        "is_active": True,
        "created_at": now,
        "updated_at": now,
    })
    mock_upload.return_value = {
        "public_url": "https://cdn.test/photo-generation/presets/architecture.jpg",
        "variants": {
            "thumbnail": "https://cdn.test/photo-generation/presets/architecture_thumb.jpg",
        },
    }
    file = UploadFile(
        file=BytesIO(b"preset-bytes"),
        filename="preset.jpg",
        headers=Headers({"content-type": "image/jpeg"}),
    )

    result = await PhotoGenerationService(repo).create_preset(
        file=file,
        mode="architecture",
        room_id=None,
        building_type_id=4,
        style_id=18,
        sort_order=10,
        is_active=True,
    )

    assert result.id == 2
    repo.get_style_by_scope.assert_awaited_once_with(18, "architecture")
    repo.get_building_type.assert_awaited_once_with(4)
    repo.create_preset.assert_awaited_once()
    assert repo.create_preset.await_args.kwargs["image_url"] == (
        "https://cdn.test/photo-generation/presets/architecture.jpg"
    )


@pytest.mark.asyncio
@patch("app.services.photo_generation.upload_image", new_callable=AsyncMock)
async def test_create_project_placeholder_uploads_photo(mock_upload):
    repo = MagicMock()
    now = datetime.now(UTC)
    repo.create_project_placeholder = AsyncMock(return_value={
        "id": 3,
        "photo": "/photo-generation/project-placeholders/project.jpg",
        "sort_order": 10,
        "is_active": True,
        "created_at": now,
        "updated_at": now,
    })
    mock_upload.return_value = {
        "public_url": "https://cdn.test/photo-generation/project-placeholders/project.jpg",
        "variants": {
            "thumbnail": (
                "https://cdn.test/photo-generation/project-placeholders/project_thumb.jpg"
            ),
        },
    }
    file = UploadFile(
        file=BytesIO(b"project-bytes"),
        filename="project.jpg",
        headers=Headers({"content-type": "image/jpeg"}),
    )

    result = await PhotoGenerationService(repo).create_project_placeholder(
        file=file,
        sort_order=10,
        is_active=True,
    )

    assert result.id == 3
    mock_upload.assert_awaited_once()
    assert mock_upload.await_args.kwargs["bucket"] == "photo-generation/project-placeholders"
    repo.create_project_placeholder.assert_awaited_once()
    assert repo.create_project_placeholder.await_args.kwargs["image_url"] == (
        "https://cdn.test/photo-generation/project-placeholders/project.jpg"
    )
    assert repo.create_project_placeholder.await_args.kwargs["thumbnail_url"] == (
        "https://cdn.test/photo-generation/project-placeholders/project_thumb.jpg"
    )


@pytest.mark.asyncio
async def test_admin_set_balance_sends_delta_transaction_to_repo():
    repo = MagicMock()
    repo.set_balance = AsyncMock(return_value={
        "account_id": 1,
        "previous_balance": 300,
        "balance": 0,
        "reserved_balance": 0,
        "available_balance": 0,
        "delta": -300,
        "transaction_id": 701,
    })

    result = await PhotoGenerationService(repo).admin_set_balance(
        data=PhotoGenerationAdminSetBalanceRequest(
            account_id=1,
            balance=0,
            reason="reset test balance",
        ),
        admin_user_id=9,
    )

    assert result.delta == -300
    repo.set_balance.assert_awaited_once()
    assert repo.set_balance.await_args.kwargs["account_id"] == 1
    assert repo.set_balance.await_args.kwargs["target_balance"] == 0
    assert repo.set_balance.await_args.kwargs["admin_user_id"] == 9
    assert repo.set_balance.await_args.kwargs["reason"] == "reset test balance"
    assert repo.set_balance.await_args.kwargs["idempotency_key"].startswith(
        "admin-balance-set:1:"
    )


def test_create_request_uses_oauth_account_from_token(client):
    c, service, pool, redis = client

    response = c.post(
        "/api/mobile/photo-generation/requests",
        headers={"Authorization": "Bearer access-token"},
        data={
            "mode": "interior",
            "room_id": 5,
            "style_id": 1,
            "product_ids": "[7, 8]",
            "idempotency_key": "request-key-1",
        },
        files={"file": ("source.jpg", b"image-bytes", "image/jpeg")},
    )

    assert response.status_code == 201, response.text
    assert response.json()["id"] == JOB_ID
    assert response.json()["status"] == "pending"
    redis.get.assert_awaited_once_with("session:mobile:access-token")
    service.create_request.assert_awaited_once()
    assert service.create_request.await_args.kwargs["oauth_account_id"] == 42
    assert service.create_request.await_args.kwargs["file"].filename == "source.jpg"
    service.run_generation.assert_awaited_once_with(42, JOB_ID)


def test_create_request_requires_bearer_token(client):
    c, service, _, _ = client

    response = c.post(
        "/api/mobile/photo-generation/requests",
        data={
            "mode": "interior",
            "room_id": 5,
            "style_id": 1,
            "product_ids": "[]",
            "idempotency_key": "request-key-1",
        },
        files={"file": ("source.jpg", b"image-bytes", "image/jpeg")},
    )

    assert response.status_code == 401
    service.create_request.assert_not_awaited()


def test_create_request_requires_file(client):
    c, service, _, _ = client
    # redesign без фото: проверку файла теперь делает сервис (400), а не роутер.
    service.create_request.side_effect = HTTPException(
        status_code=400, detail="Фото обязательно"
    )

    response = c.post(
        "/api/mobile/photo-generation/requests",
        headers={"Authorization": "Bearer access-token"},
        data={
            "mode": "interior",
            "room_id": 5,
            "style_id": 1,
            "product_ids": "[]",
            "idempotency_key": "request-key-1",
        },
    )

    assert response.status_code == 400
    service.create_request.assert_awaited_once()


def test_create_request_requires_idempotency_key(client):
    c, service, _, _ = client

    response = c.post(
        "/api/mobile/photo-generation/requests",
        headers={"Authorization": "Bearer access-token"},
        data={
            "mode": "interior",
            "room_id": 5,
            "style_id": 1,
            "product_ids": "[]",
        },
        files={"file": ("source.jpg", b"image-bytes", "image/jpeg")},
    )

    assert response.status_code == 422
    service.create_request.assert_not_awaited()


def test_create_request_rejects_missing_redis_session(client):
    c, service, _, redis = client
    redis.get.return_value = None

    response = c.post(
        "/api/mobile/photo-generation/requests",
        headers={"Authorization": "Bearer missing"},
        data={
            "mode": "interior",
            "room_id": 5,
            "style_id": 1,
            "product_ids": "[]",
            "idempotency_key": "request-key-1",
        },
        files={"file": ("source.jpg", b"image-bytes", "image/jpeg")},
    )

    assert response.status_code == 401
    service.create_request.assert_not_awaited()


def test_create_request_rejects_invalid_redis_session_payload(client):
    c, service, pool, redis = client
    redis.get.return_value = json.dumps({
        "oauth_account_id": 42,
        "refresh_token_hash": 321,
    })

    response = c.post(
        "/api/mobile/photo-generation/requests",
        headers={"Authorization": "Bearer access-token"},
        data={
            "mode": "interior",
            "room_id": 5,
            "style_id": 1,
            "product_ids": "[]",
            "idempotency_key": "request-key-1",
        },
        files={"file": ("source.jpg", b"image-bytes", "image/jpeg")},
    )

    assert response.status_code == 401
    pool.fetchrow.assert_not_awaited()
    service.create_request.assert_not_awaited()



def test_create_request_returns_404_when_service_cannot_resolve_reference(client):
    c, service, _, _ = client
    service.create_request.side_effect = NotFoundError("Style not found")

    response = c.post(
        "/api/mobile/photo-generation/requests",
        headers={"Authorization": "Bearer access-token"},
        data={
            "mode": "interior",
            "room_id": 5,
            "style_id": 999,
            "product_ids": "[]",
            "idempotency_key": "request-key-1",
        },
        files={"file": ("source.jpg", b"image-bytes", "image/jpeg")},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Style not found"


def test_create_request_validates_mode_payload(client):
    c, service, _, _ = client

    response = c.post(
        "/api/mobile/photo-generation/requests",
        headers={"Authorization": "Bearer access-token"},
        data={
            "mode": "architecture",
            "room_id": 5,
            "style_id": 1,
            "product_ids": "[]",
            "idempotency_key": "request-key-1",
        },
        files={"file": ("source.jpg", b"image-bytes", "image/jpeg")},
    )

    assert response.status_code == 422
    service.create_request.assert_not_awaited()


def test_get_job_status_returns_completed_photo(client):
    c, service, _, _ = client

    response = c.get(
        f"/api/mobile/photo-generation/jobs/{JOB_ID}",
        headers={"Authorization": "Bearer access-token"},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "status": "completed",
        "result": {
            "image_url": "/photo-generation/results/generated.jpg",
            "thumbnail_url": "/photo-generation/results/generated_thumb.webp",
        },
        # Признак повтора есть только у проваленной задачи.
        "retryable": None,
    }
    service.get_job_status.assert_awaited_once()


def test_get_balance(client):
    c, service, _, _ = client

    response = c.get(
        "/api/mobile/photo-generation/balance",
        headers={"Authorization": "Bearer access-token"},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "balance": 1000,
        "reserved_balance": 20,
        "available_balance": 980,
        "topup_min_kopecks": 1000,
        "topup_enabled": True,
        "generation_enabled": True,
    }
    service.get_balance.assert_awaited_once_with(account_id=42)


def test_list_transactions(client):
    c, service, _, _ = client

    response = c.get(
        "/api/mobile/photo-generation/transactions",
        headers={"Authorization": "Bearer access-token"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["amount"] == -20
    assert response.json()["items"][0]["status"] == "pending"
    service.list_transactions.assert_awaited_once_with(account_id=42, page=1, page_size=20)


def test_list_generated_photos(client):
    c, service, _, _ = client

    response = c.get(
        "/api/mobile/photo-generation/photos",
        headers={"Authorization": "Bearer access-token"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["id"] == PHOTO_ID
    service.list_generated_photos.assert_awaited_once()


def test_delete_generated_photos_batch(client):
    c, service, _, _ = client

    response = c.request(
        "DELETE",
        "/api/mobile/photo-generation/photos",
        headers={"Authorization": "Bearer access-token"},
        json={"ids": [PHOTO_ID]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["deleted"] == 1
    service.delete_photos.assert_awaited_once()


def test_folder_crud_and_photo_membership_routes(client):
    c, service, _, _ = client
    headers = {"Authorization": "Bearer access-token"}

    create_response = c.post(
        "/api/mobile/photo-generation/folders",
        headers=headers,
        json={"name": "Ideas"},
    )
    assert create_response.status_code == 201, create_response.text
    assert create_response.json()["name"] == "Ideas"

    list_response = c.get("/api/mobile/photo-generation/folders", headers=headers)
    assert list_response.status_code == 200, list_response.text
    assert list_response.json()[0]["photo_count"] == 1

    update_response = c.patch(
        "/api/mobile/photo-generation/folders/9",
        headers=headers,
        json={"name": "Updated"},
    )
    assert update_response.status_code == 200, update_response.text
    assert update_response.json()["name"] == "Updated"

    add_response = c.post(
        "/api/mobile/photo-generation/folders/9/photos",
        headers=headers,
        json={"photo_ids": [PHOTO_ID]},
    )
    assert add_response.status_code == 200, add_response.text
    assert add_response.json()["moved"] == 1

    remove_response = c.request(
        "DELETE",
        "/api/mobile/photo-generation/folders/9/photos",
        headers=headers,
        json={"photo_ids": [PHOTO_ID]},
    )
    assert remove_response.status_code == 200, remove_response.text
    assert remove_response.json()["removed"] == 1

    delete_response = c.delete("/api/mobile/photo-generation/folders/9", headers=headers)
    assert delete_response.status_code == 204
    service.create_folder.assert_awaited_once()
    service.list_folders.assert_awaited_once()
    service.update_folder.assert_awaited_once()
    service.move_photos_to_folder.assert_awaited_once()
    service.remove_photos_from_folder.assert_awaited_once()
    service.delete_folder.assert_awaited_once()


def test_get_price_is_public(client):
    """Цена генерации доступна без Bearer-токена (эндпоинт публичный)."""
    c, service, _, _ = client

    response = c.get("/api/mobile/photo-generation/price")

    assert response.status_code == 200
    assert response.json() == {"price": 20}
    service.get_price.assert_awaited_once()


# --- prompt templates: сборка промпта ---


def _facts(name, *, category_id=None, category_name=None, attributes=None):
    return {
        "name": name,
        "category_id": category_id,
        "category_name": category_name,
        "attributes": attributes or {},
    }


@pytest.mark.asyncio
async def test_build_redesign_prompt_fills_products_slot():
    repo = AsyncMock()
    # Настройки промпта не заданы в БД — используются дефолты из кода.
    repo.get_prompt_setting = AsyncMock(return_value=None)
    repo.get_prompt_template = AsyncMock(return_value="Render kitchen. Products: {products}")
    repo.get_product_prompt_facts = AsyncMock(return_value={
        101: _facts("Диван X"), 202: _facts("Лампа Y"),
    })
    # У 101 фото нет: картинка №2 достаётся следующему товару с фото.
    repo.get_product_image_counts = AsyncMock(return_value={202: 3})
    service = PhotoGenerationService(repo)

    prompt = await service.build_redesign_prompt(
        mode="interior", room_id=1, building_type_id=None,
        style_id=5, product_ids=[202, 101],
    )
    assert "no reference image — [OBJECT] «Диван X»" in prompt
    assert "image 2 — [OBJECT] «Лампа Y»" in prompt
    assert "{products}" not in prompt


@pytest.mark.asyncio
async def test_build_redesign_prompt_drops_empty_products_slot():
    repo = AsyncMock()
    repo.get_prompt_setting = AsyncMock(return_value=None)
    repo.get_prompt_template = AsyncMock(return_value="Render kitchen.\nProducts: {products}")
    repo.get_product_names = AsyncMock(return_value={})
    service = PhotoGenerationService(repo)

    prompt = await service.build_redesign_prompt(
        mode="interior", room_id=1, building_type_id=None, style_id=5, product_ids=[],
    )
    assert "{products}" not in prompt
    assert "Products:" not in prompt  # строка со слотом удалена целиком


@pytest.mark.asyncio
async def test_build_redesign_prompt_composes_parts_when_no_template():
    repo = AsyncMock()
    repo.get_prompt_setting = AsyncMock(return_value=None)
    repo.get_prompt_template = AsyncMock(return_value=None)
    repo.get_redesign_prompt_context = AsyncMock(return_value={
        "style_name": "Лофт", "style_prompt": "Target style: industrial loft.",
        "target_name": "Спальня", "target_prompt": "The room is a bedroom.",
    })
    service = PhotoGenerationService(repo)

    # Парного шаблона нет — это больше не отказ: описание собирается из частей.
    prompt = await service.build_redesign_prompt(
        mode="interior", room_id=2, building_type_id=None, style_id=4, product_ids=[],
        room_dimensions="floor 4.2 × 3.1 m, ceiling height 2.7 m",
    )
    assert prompt.index("The room is a bedroom.") < prompt.index("industrial loft")
    assert "floor 4.2 × 3.1 m, ceiling height 2.7 m" in prompt
    assert "{dimensions}" not in prompt


@pytest.mark.asyncio
async def test_build_redesign_prompt_falls_back_to_names_without_parts():
    repo = AsyncMock()
    repo.get_prompt_setting = AsyncMock(return_value=None)
    repo.get_prompt_template = AsyncMock(return_value=None)
    repo.get_redesign_prompt_context = AsyncMock(return_value={
        "style_name": "Шале", "style_prompt": None,
        "target_name": "Баня", "target_prompt": None,
    })
    service = PhotoGenerationService(repo)

    prompt = await service.build_redesign_prompt(
        mode="architecture", room_id=None, building_type_id=4, style_id=10,
        product_ids=[], room_dimensions="floor 4 × 3 m",
    )
    assert "Building type: Баня." in prompt
    assert "Target style: Шале." in prompt
    # Размеры комнаты к фасаду не относятся.
    assert "floor 4 × 3 m" not in prompt


@pytest.mark.asyncio
async def test_get_prompt_template_missing_raises_not_found():
    repo = AsyncMock()
    repo.get_prompt_template_by_id = AsyncMock(return_value=None)
    service = PhotoGenerationService(repo)

    with pytest.raises(NotFoundError):
        await service.get_prompt_template(999)


@pytest.mark.asyncio
async def test_create_request_builds_and_passes_resolved_prompt():
    repo = AsyncMock()
    repo.get_active_style = AsyncMock(return_value={"id": 5})
    repo.get_room = AsyncMock(return_value={"id": 1})
    repo.get_existing_product_ids = AsyncMock(return_value={101})
    repo.folder_exists = AsyncMock(return_value=True)
    repo.get_prompt_setting = AsyncMock(return_value=None)
    repo.get_prompt_template = AsyncMock(return_value="Render kitchen: {products}")
    repo.get_product_prompt_facts = AsyncMock(return_value={101: _facts("Диван X")})
    repo.get_product_image_counts = AsyncMock(return_value={101: 1})
    repo.create_generation_job_with_reservation = AsyncMock(
        return_value={"id": JOB_ID, "status": "pending"}
    )
    service = PhotoGenerationService(repo)
    service._current_generation_price = AsyncMock(return_value=20)

    data = PhotoGenerationRequestCreate(
        mode="interior", room_id=1, style_id=5, product_ids=[101],
        idempotency_key="idem-key-123456",
    )
    file = UploadFile(filename="a.jpg", file=BytesIO(b"x" * 10),
                      headers=Headers({"content-type": "image/jpeg"}))
    upload_ret = {"public_url": "https://cdn.test/photo-generation/sources/s.jpg", "variants": {}}
    with patch("app.services.photo_generation.upload_image",
               new=AsyncMock(return_value=upload_ret)), \
         patch("app.services.photo_generation.normalize_orientation", new=lambda b: b):
        await service.create_request(oauth_account_id=42, data=data, file=file)

    kwargs = repo.create_generation_job_with_reservation.await_args.kwargs
    assert "Диван X" in kwargs["resolved_prompt"]


def test_get_price_returns_current_price(client):
    c, service, _, _ = client

    response = c.get(
        "/api/mobile/photo-generation/price",
        headers={"Authorization": "Bearer access-token"},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {"price": 20}
    service.get_price.assert_awaited_once()


def test_admin_get_price_returns_full_row(client):
    c, service, _, _ = client

    response = c.get("/api/mobile/photo-generation/admin/price")

    assert response.status_code == 200, response.text
    assert response.json()["price"] == 20
    service.admin_get_price.assert_awaited_once()


def test_admin_set_price_updates_price(client):
    c, service, _, _ = client

    response = c.put(
        "/api/mobile/photo-generation/admin/price",
        json={"price": 35},
    )

    assert response.status_code == 200, response.text
    assert response.json()["price"] == 35
    service.admin_set_price.assert_awaited_once()
    assert service.admin_set_price.await_args.kwargs["price"] == 35
    assert service.admin_set_price.await_args.kwargs["admin_user_id"] == 1


def test_admin_set_price_rejects_negative_price(client):
    c, service, _, _ = client

    response = c.put(
        "/api/mobile/photo-generation/admin/price",
        json={"price": -5},
    )

    assert response.status_code == 422
    service.admin_set_price.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_set_price_persists_via_repo():
    repo = MagicMock()
    created = datetime.now(UTC)
    repo.set_generation_price = AsyncMock(return_value={
        "price": 50,
        "updated_by": 7,
        "created_at": created,
        "updated_at": created,
    })

    result = await PhotoGenerationService(repo).admin_set_price(price=50, admin_user_id=7)

    assert result.price == 50
    assert result.updated_by == 7
    repo.set_generation_price.assert_awaited_once_with(price=50, admin_user_id=7)


@pytest.mark.asyncio
async def test_get_price_falls_back_to_config_when_unset():
    from app.config import settings

    repo = MagicMock()
    repo.get_generation_price = AsyncMock(return_value=None)

    result = await PhotoGenerationService(repo).get_price()

    assert result.price == settings.PHOTO_GENERATION_COST


@pytest.mark.asyncio
async def test_create_request_uses_db_price_for_reservation():
    repo = MagicMock()
    repo.get_generation_settings = AsyncMock(return_value=None)
    repo.get_active_style = AsyncMock(return_value={"id": 1})
    repo.get_room = AsyncMock(return_value={"id": 5})
    repo.get_existing_product_ids = AsyncMock(return_value=set())
    repo.get_generation_price = AsyncMock(return_value=42)
    repo.get_prompt_setting = AsyncMock(return_value=None)
    repo.get_prompt_template = AsyncMock(return_value="Render room.")
    repo.create_generation_job_with_reservation = AsyncMock(return_value={
        "id": JOB_ID,
        "status": "pending",
    })

    file = UploadFile(
        filename="source.jpg",
        file=BytesIO(b"image-bytes"),
        headers=Headers({"content-type": "image/jpeg"}),
    )
    data = PhotoGenerationRequestCreate(
        mode="interior",
        room_id=5,
        style_id=1,
        idempotency_key="request-key-1",
        prompt="  сделай уютнее  ",
    )

    upload_ret = {"public_url": "https://cdn.test/photo-generation/sources/s.jpg", "variants": {}}
    with patch("app.services.photo_generation.upload_image",
               new=AsyncMock(return_value=upload_ret)), \
         patch("app.services.photo_generation.normalize_orientation", new=lambda b: b):
        result = await PhotoGenerationService(repo).create_request(
            oauth_account_id=42,
            data=data,
            file=file,
        )

    assert result["id"] == JOB_ID
    repo.get_generation_price.assert_awaited_once()
    kwargs = repo.create_generation_job_with_reservation.await_args.kwargs
    assert kwargs["cost_amount"] == 42
    # prompt нормализуется (обрезаются пробелы)
    assert kwargs["data"].prompt == "сделай уютнее"


@pytest.mark.asyncio
async def test_create_request_tryon_derives_products_from_placements():
    from app.models.photo_generation import (
        Box,
        PhotoGenerationRequestCreate,
        Placement,
    )
    repo = AsyncMock()
    repo.get_existing_product_ids = AsyncMock(return_value={101, 202})
    repo.folder_exists = AsyncMock(return_value=True)
    repo.get_product_prompt_facts = AsyncMock(return_value={
        101: _facts("Диван"), 202: _facts("Лампа"),
    })
    repo.get_product_image_counts = AsyncMock(return_value={101: 1, 202: 1})
    repo.get_prompt_setting = AsyncMock(return_value="base")
    service = PhotoGenerationService(repo)
    service._current_generation_price = AsyncMock(return_value=20)
    repo.create_generation_job_with_reservation = AsyncMock(
        return_value={"id": JOB_ID, "status": "pending"}
    )

    data = PhotoGenerationRequestCreate(
        generation_type="tryon",
        placements=[
            Placement(product_id=101, box=Box(x=0.1, y=0.1, w=0.2, h=0.2)),
            Placement(product_id=202, box=Box(x=0.5, y=0.5, w=0.2, h=0.2)),
        ],
        idempotency_key="idem-key-123456",
    )
    # tryon рисует разметку рамок поверх исходника, поэтому нужен реальный JPEG.
    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (64, 64), "white").save(buf, format="JPEG")
    file = UploadFile(filename="a.jpg", file=BytesIO(buf.getvalue()),
                      headers=Headers({"content-type": "image/jpeg"}))
    upload_ret = {"public_url": "https://erablaga.ru/static/x/s.jpg", "variants": {}}
    with patch("app.services.photo_generation.upload_image",
               new=AsyncMock(return_value=upload_ret)), \
         patch("app.services.photo_generation.normalize_orientation", new=lambda b: b):
        result = await service.create_request(
            oauth_account_id=42, data=data, file=file,
        )
    assert result["id"] == JOB_ID
    # товары для проверки существования выведены из placements
    repo.get_existing_product_ids.assert_awaited_once_with([101, 202])


@pytest.mark.asyncio
async def test_create_request_text_requires_no_file():
    from app.models.photo_generation import PhotoGenerationRequestCreate
    repo = AsyncMock()
    repo.get_existing_product_ids = AsyncMock(return_value=set())
    service = PhotoGenerationService(repo)
    service._current_generation_price = AsyncMock(return_value=20)
    repo.create_generation_job_with_reservation = AsyncMock(
        return_value={"id": JOB_ID, "status": "pending"}
    )
    data = PhotoGenerationRequestCreate(
        generation_type="text", prompt="нарисуй кухню",
        idempotency_key="idem-key-123456",
    )
    result = await service.create_request(oauth_account_id=42, data=data, file=None)
    assert result["id"] == JOB_ID


# --- prompt templates: admin API ---


def test_admin_create_prompt_template(client):
    c, service, _, _ = client
    now = datetime.now(UTC)
    service.create_prompt_template = AsyncMock(return_value={
        "id": 1, "scope": "interior", "room_id": 1, "building_type_id": None,
        "style_id": 5, "prompt": "Render {products}", "is_active": True,
        "updated_by": 1, "created_at": now, "updated_at": now,
    })

    resp = c.post(
        "/api/mobile/photo-generation/admin/prompt-templates",
        json={"scope": "interior", "room_id": 1, "style_id": 5, "prompt": "Render {products}"},
    )

    assert resp.status_code == 201, resp.text
    assert resp.json()["scope"] == "interior"
    assert service.create_prompt_template.await_args.kwargs["admin_id"] == 1


def test_admin_list_prompt_templates(client):
    c, service, _, _ = client
    service.list_prompt_templates = AsyncMock(return_value=[])

    resp = c.get("/api/mobile/photo-generation/admin/prompt-templates")

    assert resp.status_code == 200, resp.text
    service.list_prompt_templates.assert_awaited_once()


def test_admin_delete_prompt_template(client):
    c, service, _, _ = client
    service.delete_prompt_template = AsyncMock(return_value=None)

    resp = c.delete("/api/mobile/photo-generation/admin/prompt-templates/7")

    assert resp.status_code == 204, resp.text
    service.delete_prompt_template.assert_awaited_once_with(7)


# --- /requests: типы генерации через form ---


def test_endpoint_tryon_passes_placements(client):
    c, service, _, _ = client
    placements = json.dumps([
        {"product_id": 101, "box": {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}},
    ])

    resp = c.post(
        "/api/mobile/photo-generation/requests",
        headers={"Authorization": "Bearer access-token"},
        data={
            "generation_type": "tryon",
            "placements": placements,
            "idempotency_key": "idem-key-123456",
        },
        files={"file": ("a.jpg", b"x" * 10, "image/jpeg")},
    )

    assert resp.status_code == 201, resp.text
    called = service.create_request.await_args.kwargs["data"]
    assert called.generation_type == "tryon"
    assert called.placements[0].product_id == 101


def test_endpoint_text_without_file(client):
    c, service, _, _ = client

    resp = c.post(
        "/api/mobile/photo-generation/requests",
        headers={"Authorization": "Bearer access-token"},
        data={
            "generation_type": "text",
            "prompt": "нарисуй кухню",
            "idempotency_key": "idem-key-123456",
        },
    )

    assert resp.status_code == 201, resp.text
    called = service.create_request.await_args.kwargs["data"]
    assert called.generation_type == "text"
