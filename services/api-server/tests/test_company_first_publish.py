"""Первое заполнение названия публикует компанию и через PATCH, не только через POST.

Регистрация заводит пустую карточку (name='', is_published=false), мастер
настройки находит её через GET /companies/me и называет компанию PATCH'ем —
без этого правила каждая новая компания оставалась скрытой.
"""
import os
from unittest.mock import AsyncMock

import pytest

os.environ.setdefault("JWT_SECRET_KEY", "test_secret")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token")

from app.models import CompanyUpdate
from app.services.companies import CompanyService

COMPANY_USER = {"id": 10, "user_type": "company"}


@pytest.fixture
def repo():
    return AsyncMock()


@pytest.fixture
def service(repo, monkeypatch):
    import app.typesense.sync as ts_sync

    monkeypatch.setattr(ts_sync, "fetch_and_upsert_company", AsyncMock())
    monkeypatch.setattr(ts_sync, "resync_company_products", AsyncMock())
    monkeypatch.setattr(ts_sync, "resync_author_video_posts", AsyncMock())
    svc = CompanyService(repo)
    monkeypatch.setattr(svc, "_full_response", AsyncMock(return_value={"id": 1}))
    return svc


def _sent(repo) -> dict:
    update: CompanyUpdate = repo.update.await_args.args[0]
    return update.model_dump(exclude_unset=True)


@pytest.mark.asyncio
async def test_naming_blank_company_publishes_it(service, repo):
    repo.get_by_id.return_value = {"id": 1, "name": "", "is_published": False}

    await service.update_company(1, CompanyUpdate(name="Плитка Центр"), COMPANY_USER)

    assert _sent(repo) == {"name": "Плитка Центр", "is_published": True}


@pytest.mark.asyncio
async def test_renaming_named_company_keeps_publication(service, repo):
    # Компания, которую владелец сам снял с публикации, от переименования не всплывает
    repo.get_by_id.return_value = {"id": 1, "name": "Старое", "is_published": False}

    await service.update_company(1, CompanyUpdate(name="Новое"), COMPANY_USER)

    assert _sent(repo) == {"name": "Новое"}


@pytest.mark.asyncio
async def test_explicit_is_published_wins(service, repo):
    repo.get_by_id.return_value = {"id": 1, "name": "", "is_published": False}

    await service.update_company(1, CompanyUpdate(name="Плитка", is_published=False), COMPANY_USER)

    assert _sent(repo) == {"name": "Плитка", "is_published": False}


@pytest.mark.asyncio
async def test_patch_without_name_does_not_publish_blank_company(service, repo):
    # Телефон или города без названия — ещё не онбординг
    repo.get_by_id.return_value = {"id": 1, "name": "", "is_published": False}

    await service.update_company(1, CompanyUpdate(is_nationwide=True), COMPANY_USER)

    assert _sent(repo) == {"is_nationwide": True}
