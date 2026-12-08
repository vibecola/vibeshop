from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.projects import ProjectAdminUpdate, ProjectUpdate
from app.repositories.articles import ArticleRepository
from app.repositories.projects import ProjectRepository
from app.services.projects import ProjectService


def _project_repo() -> MagicMock:
    project = {
        "id": 1,
        "specialist_id": 5,
        "name": "Проект",
        "type": "design_project",
        "is_active": True,
        "is_published": False,
        "is_idea": False,
    }
    repo = MagicMock()
    repo.get_specialist_by_user_id = AsyncMock(return_value={"id": 5, "user_id": 10})
    repo.get_by_id_raw = AsyncMock(return_value=dict(project))
    repo.get_by_id_full = AsyncMock(return_value=dict(project))
    repo.update_project = AsyncMock(return_value=dict(project))
    repo.replace_technologies = AsyncMock()
    repo.mark_manual_edit = AsyncMock()
    return repo


@pytest.mark.asyncio
async def test_project_owner_update_marks_manual_edit():
    repo = _project_repo()
    service = ProjectService(repo)
    service._schedule_typesense_project_sync = MagicMock()

    await service.update_my_project(10, 1, ProjectUpdate(name="Новый проект"))

    repo.update_project.assert_awaited_once_with(
        1, {"name": "Новый проект"}, mark_manual=True
    )


@pytest.mark.asyncio
async def test_project_admin_update_does_not_mark_manual_edit():
    repo = _project_repo()
    service = ProjectService(repo)
    service._schedule_typesense_project_sync = MagicMock()

    await service.admin_update_project(1, ProjectAdminUpdate(name="Правка админа"))

    repo.update_project.assert_awaited_once_with(1, {"name": "Правка админа"})
    repo.mark_manual_edit.assert_not_awaited()


@pytest.mark.asyncio
async def test_project_owner_technology_update_marks_manual_edit():
    repo = _project_repo()
    service = ProjectService(repo)
    service._schedule_typesense_project_sync = MagicMock()

    await service.update_my_project(10, 1, ProjectUpdate(technologies=["Камень"]))

    repo.update_project.assert_not_awaited()
    repo.mark_manual_edit.assert_awaited_once_with(1)


@pytest.mark.asyncio
async def test_article_repository_manual_marker_updates_only_live_article():
    pool = MagicMock()
    pool.execute = AsyncMock()
    repo = ArticleRepository(pool)

    await repo.mark_manual_edit(7)

    sql = pool.execute.await_args.args[0]
    assert "manual_edited_at = now()" in sql
    assert "deleted_at IS NULL" in sql
    assert pool.execute.await_args.args[1] == 7


@pytest.mark.asyncio
async def test_project_repository_manual_marker_updates_only_live_project():
    pool = MagicMock()
    pool.execute = AsyncMock()
    repo = ProjectRepository(pool)

    await repo.mark_manual_edit(8)

    sql = pool.execute.await_args.args[0]
    assert "manual_edited_at = now()" in sql
    assert "deleted_at IS NULL" in sql
    assert pool.execute.await_args.args[1] == 8
