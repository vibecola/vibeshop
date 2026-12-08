from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError as PydanticValidationError

from app.exceptions import ValidationError
from app.models.projects import ProjectAdminCreate, ProjectAdminUpdate
from app.repositories.projects import ProjectRepository
from app.routers import admin_projects
from app.services.projects import ProjectService
from app.typesense.indexer import project_to_doc
from app.typesense.visibility import project_is_public
from app.utils.admin_auth import require_admin
from tests.route_list import flat_routes

PROJECT = {
    "id": 7,
    "name": "Гостиная BuildShop",
    "description": None,
    "type": "design_project",
    "is_active": True,
    "is_published": False,
    "is_idea": True,
    "specialist_id": None,
    "author_name": "BuildShop",
    "created_by_admin": True,
    "specialist": None,
    "created_at": datetime.now(UTC),
    "updated_at": datetime.now(UTC),
    "attributes": [],
    "technologies": [],
    "products": [],
    "images": [],
}


def test_admin_project_requires_explicit_author_name():
    with pytest.raises(PydanticValidationError):
        ProjectAdminCreate(name="Интерьер без автора", type="design_project")


@pytest.mark.asyncio
async def test_admin_creates_platform_project_with_products():
    repo = MagicMock()
    repo.get_specialist_by_id = AsyncMock()
    repo.validate_product_ids = AsyncMock(return_value=[])
    repo.create_project = AsyncMock(return_value=dict(PROJECT))
    repo.replace_products = AsyncMock(return_value=[])
    repo.replace_technologies = AsyncMock()
    repo.get_by_id_full = AsyncMock(
        return_value={
            **PROJECT,
            "is_published": True,
            "products": [{"id": 10}],
        }
    )
    service = ProjectService(repo)
    service._schedule_typesense_project_sync = MagicMock()

    result = await service.admin_create_project(
        ProjectAdminCreate(
            name="Гостиная BuildShop",
            author_name="BuildShop",
            type="design_project",
            is_published=True,
            is_idea=False,
            product_ids=[10, 10],
        )
    )

    payload = repo.create_project.await_args.args[0]
    assert payload["specialist_id"] is None
    assert payload["author_name"] == "BuildShop"
    assert payload["created_by_admin"] is True
    assert payload["is_idea"] is True
    repo.replace_products.assert_awaited_once_with(7, [10])
    assert result["products"] == [{"id": 10}]


@pytest.mark.asyncio
async def test_published_platform_project_requires_products():
    service = ProjectService(MagicMock())
    with pytest.raises(ValidationError, match="хотя бы один товар"):
        await service.admin_create_project(
            ProjectAdminCreate(
                name="Пустой интерьер",
                author_name="BuildShop",
                type="design_project",
                is_published=True,
            )
        )


@pytest.mark.asyncio
async def test_admin_can_detach_specialist():
    repo = MagicMock()
    repo.get_by_id_full = AsyncMock(
        side_effect=[
            {**PROJECT, "specialist_id": 42, "products": [{"id": 10}]},
        ]
    )
    repo.update_project = AsyncMock(return_value={**PROJECT, "products": [{"id": 10}]})
    service = ProjectService(repo)
    service._schedule_typesense_project_sync = MagicMock()

    await service.admin_update_project(7, ProjectAdminUpdate(specialist_id=None))

    repo.update_project.assert_awaited_once_with(7, {"specialist_id": None})


@pytest.mark.asyncio
async def test_admin_cannot_clear_assembly_interior_marker():
    repo = MagicMock()
    repo.get_by_id_full = AsyncMock(return_value={**PROJECT, "products": [{"id": 10}]})
    service = ProjectService(repo)

    with pytest.raises(ValidationError, match="is_idea"):
        await service.admin_update_project(7, ProjectAdminUpdate(is_idea=False))

    repo.update_project.assert_not_called()


@pytest.mark.asyncio
async def test_platform_project_detail_contains_synthetic_specialist_card():
    pool = MagicMock()
    pool.fetchrow = AsyncMock(
        return_value={
            "id": 7,
            "specialist_id": None,
            "author_name": "Редакция BuildShop",
            "created_by_admin": True,
        }
    )
    pool.fetch = AsyncMock(return_value=[])

    project = await ProjectRepository(pool).get_by_id_full(7)

    assert project["specialist"] == {
        "id": 0,
        "full_name": "Редакция BuildShop",
        "role": "expert",
        "avatar": "https://erablaga.ru/static/logo.png",
        "avatar_thumbnail": "https://erablaga.ru/static/logo.png",
        "is_verified": True,
        "experience_years": 0,
        "specializations": [],
    }


def test_platform_project_is_public_and_uses_platform_author():
    row = {
        **PROJECT,
        "is_published": True,
        "created_at": datetime.now(UTC),
        "product_count": 2,
        "specialist_name": "BuildShop",
    }
    assert project_is_public(row) is True
    doc = project_to_doc(row)
    assert doc["created_by_admin"] is True
    assert doc["specialist_name"] == "BuildShop"
    assert "author_name" not in doc


@pytest.mark.asyncio
async def test_admin_project_routes_accept_service_auth_override():
    app = FastAPI()
    app.include_router(admin_projects.router)
    service = AsyncMock()
    service.list_admin_projects.return_value = {
        "items": [],
        "total": 0,
        "page": 1,
        "page_size": 20,
    }
    app.dependency_overrides[admin_projects.get_project_service] = lambda: service
    app.dependency_overrides[require_admin] = lambda: {
        "id": 0,
        "user_type": "admin",
        "service": True,
    }

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get("/admin/projects?created_by_admin=true")

    assert response.status_code == 200
    assert response.json()["total"] == 0
    assert service.list_admin_projects.await_args.kwargs["created_by_admin"] is True


def test_admin_projects_migration_declares_platform_ownership():
    sql = open(
        "migrations/145_admin_authored_projects.sql",
        encoding="utf-8",
    ).read()
    assert "created_by_admin boolean NOT NULL DEFAULT false" in sql
    assert "ALTER COLUMN specialist_id DROP NOT NULL" not in sql
    assert "projects_admin_author_name_check" in sql
    assert "projects_admin_is_idea_check" in sql


@pytest.mark.asyncio
async def test_published_platform_project_cannot_be_left_without_products():
    repo = MagicMock()
    repo.get_by_id_raw = AsyncMock(
        return_value={**PROJECT, "is_published": True, "created_by_admin": True}
    )
    service = ProjectService(repo)

    with pytest.raises(ValidationError, match="хотя бы один товар"):
        await service.admin_set_products(7, [])

    repo.replace_products.assert_not_called()


def test_admin_project_router_exposes_editor_operations():
    paths = {route.path for route in flat_routes(admin_projects.router.routes)}
    assert "/admin/projects" in paths
    assert "/admin/projects/{project_id}/products" in paths
    assert "/admin/projects/{project_id}/attributes" in paths
    assert "/admin/projects/{project_id}/images" in paths
    assert "/admin/projects/{project_id}/images/order" in paths
    assert "/admin/projects/{project_id}/images/{image_id}/rotate" in paths


@pytest.mark.asyncio
async def test_admin_creates_specialist_shoppable_interior():
    repo = MagicMock()
    repo.get_specialist_by_id = AsyncMock(return_value={"id": 42, "full_name": "Иван"})
    repo.validate_product_ids = AsyncMock(return_value=[])
    specialist_interior = {
        **PROJECT,
        "id": 9,
        "specialist_id": 42,
        "author_name": None,
        "created_by_admin": False,
        "is_idea": True,
        "is_published": True,
        "products": [{"id": 15}],
    }
    repo.create_project = AsyncMock(return_value=dict(specialist_interior))
    repo.replace_products = AsyncMock(return_value=[{"id": 15}])
    repo.replace_technologies = AsyncMock()
    repo.get_by_id_full = AsyncMock(return_value=specialist_interior)
    service = ProjectService(repo)
    service._schedule_typesense_project_sync = MagicMock()

    result = await service.admin_create_project(
        ProjectAdminCreate(
            name="Спальня от спеца",
            type="design_project",
            specialist_id=42,
            is_idea=True,
            is_published=True,
            product_ids=[15],
        )
    )

    payload = repo.create_project.await_args.args[0]
    assert payload["specialist_id"] == 42
    assert payload["created_by_admin"] is False
    assert payload["is_idea"] is True
    assert payload["author_name"] is None
    repo.replace_products.assert_awaited_once_with(9, [15])
    assert result["specialist_id"] == 42


@pytest.mark.asyncio
async def test_admin_creates_specialist_portfolio_project_without_products():
    repo = MagicMock()
    repo.get_specialist_by_id = AsyncMock(return_value={"id": 42, "full_name": "Иван"})
    repo.validate_product_ids = AsyncMock(return_value=[])
    specialist_portfolio = {
        **PROJECT,
        "id": 10,
        "specialist_id": 42,
        "author_name": None,
        "created_by_admin": False,
        "is_idea": False,
        "is_published": True,
        "products": [],
    }
    repo.create_project = AsyncMock(return_value=dict(specialist_portfolio))
    repo.replace_products = AsyncMock()
    repo.replace_technologies = AsyncMock()
    repo.get_by_id_full = AsyncMock(return_value=specialist_portfolio)
    service = ProjectService(repo)
    service._schedule_typesense_project_sync = MagicMock()

    await service.admin_create_project(
        ProjectAdminCreate(
            name="Портфолио спеца",
            type="design_project",
            specialist_id=42,
            is_idea=False,
            is_published=True,
        )
    )

    payload = repo.create_project.await_args.args[0]
    assert payload["specialist_id"] == 42
    assert payload["created_by_admin"] is False
    assert payload["is_idea"] is False
    assert payload["author_name"] is None
    repo.replace_products.assert_not_called()


@pytest.mark.asyncio
async def test_published_specialist_interior_requires_products():
    repo = MagicMock()
    repo.get_by_id_full = AsyncMock(
        return_value={
            **PROJECT,
            "specialist_id": 42,
            "created_by_admin": False,
            "is_idea": True,
            "is_published": False,
            "products": [],
        }
    )
    service = ProjectService(repo)

    with pytest.raises(ValidationError, match="хотя бы один товар"):
        await service.admin_update_project(7, ProjectAdminUpdate(is_published=True))
