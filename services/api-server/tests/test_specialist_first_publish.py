"""Заполнение анкеты и подтверждение публичной публикации — разные действия."""
from unittest.mock import AsyncMock, MagicMock

import pytest

import app.typesense.sync as ts_sync
from app.exceptions import ValidationError
from app.models.specialists import SpecialistSelfCreate, SpecialistSelfUpdate
from app.services.specialists import SpecialistService


@pytest.fixture
def repo():
    r = AsyncMock()
    r.update_specialist.return_value = {"id": 7}
    return r


@pytest.fixture
def service(repo, monkeypatch):
    monkeypatch.setattr(ts_sync, "schedule", MagicMock(side_effect=lambda task, **_: task.close()))
    monkeypatch.setattr("app.services.specialists.record_user_activity", AsyncMock())
    return SpecialistService(repo)


def _row(full_name: str, is_published: bool = False) -> dict:
    return {"id": 7, "full_name": full_name, "is_published": is_published}


def _sent(repo) -> dict:
    return repo.update_specialist.await_args.args[1]


@pytest.mark.asyncio
async def test_naming_blank_specialist_keeps_profile_hidden(service, repo):
    repo.get_by_user_id.return_value = _row("")

    await service.update_my_profile(10, SpecialistSelfUpdate(full_name="Анна Иванова"))

    assert _sent(repo) == {"full_name": "Анна Иванова"}


@pytest.mark.asyncio
async def test_onboarding_keeps_profile_hidden(service, repo):
    repo.get_by_user_id.return_value = _row("")

    await service.create_my_profile(10, SpecialistSelfCreate(full_name="Анна Иванова"))

    assert "is_published" not in _sent(repo)


@pytest.mark.asyncio
async def test_publish_requires_explicit_consent(service, repo):
    repo.get_by_user_id.return_value = _row("Анна Иванова")

    with pytest.raises(ValidationError, match="согласие"):
        await service.update_my_profile(10, SpecialistSelfUpdate(is_published=True))

    repo.update_specialist.assert_not_awaited()


@pytest.mark.asyncio
async def test_publish_saves_consent_with_publication(service, repo):
    repo.get_by_user_id.return_value = _row("Анна Иванова")

    await service.update_my_profile(
        10,
        SpecialistSelfUpdate(is_published=True, publication_consent_version="2026-11-23"),
    )

    sent = _sent(repo)
    assert sent["is_published"] is True
    assert sent["publication_consent_version"] == "2026-11-23"
    assert sent["publication_consented_at"].utcoffset().total_seconds() == 0


@pytest.mark.asyncio
async def test_hidden_profile_is_only_visible_to_private_callers(service, repo):
    repo.get_by_id.return_value = {**_row("Анна Иванова"), "role": "expert"}
    service._attach_works = AsyncMock()
    service._attach_videos = AsyncMock()

    assert await service.get_specialist_by_id(7, public_only=True) is None
    assert (await service.get_specialist_by_id(7))["full_name"] == "Анна Иванова"


@pytest.mark.asyncio
async def test_renaming_named_specialist_keeps_publication(service, repo):
    # Специалист, сам скрывший профиль, от смены имени не всплывает
    repo.get_by_user_id.return_value = _row("Анна")

    await service.update_my_profile(10, SpecialistSelfUpdate(full_name="Анна Иванова"))

    assert _sent(repo) == {"full_name": "Анна Иванова"}


@pytest.mark.asyncio
async def test_explicit_is_published_wins(service, repo):
    repo.get_by_user_id.return_value = _row("")

    await service.update_my_profile(10, SpecialistSelfUpdate(full_name="Анна", is_published=False))

    assert _sent(repo) == {"full_name": "Анна", "is_published": False}


@pytest.mark.asyncio
async def test_patch_without_name_does_not_publish_blank_specialist(service, repo):
    repo.get_by_user_id.return_value = _row("")

    await service.update_my_profile(10, SpecialistSelfUpdate(experience_years=3))

    assert "is_published" not in _sent(repo)
