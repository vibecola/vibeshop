"""Матрица уведомлений: событие × канал по аккаунту."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.config import settings
from app.models.notification_settings import NotificationChannel, NotificationEvent, NotificationSettingUpdate
from app.repositories.notification_settings import NotificationSettingsRepository
from app.services.notification_settings import NotificationSettingsService

COMPANY = {"id": 5, "user_type": "company"}
SPECIALIST = {"id": 10, "user_type": "specialist"}
ADMIN = {"id": 1, "user_type": "admin"}


@pytest.fixture
def repo_pool():
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=True)
    pool.fetch = AsyncMock(return_value=[])
    pool.execute = AsyncMock()
    return pool


@pytest.fixture
def repo():
    repo = MagicMock()
    repo.saved_cells = AsyncMock(return_value={})
    repo.set_cell = AsyncMock()
    return repo


@pytest.fixture
def push_repo():
    push_repo = MagicMock()
    push_repo.list_for_user = AsyncMock(return_value=[{"id": 1}, {"id": 2}])
    return push_repo


@pytest.fixture
def service(repo, push_repo):
    return NotificationSettingsService(repo, push_repo)


@pytest.mark.asyncio
async def test_missing_row_uses_event_default(repo_pool):
    repo = NotificationSettingsRepository(repo_pool)

    await repo.is_enabled(1, "procurement_won", "push")
    assert repo_pool.fetchval.await_args.args[-1] is True

    await repo.is_enabled(1, "new_order", "push")
    assert repo_pool.fetchval.await_args.args[-1] is True


@pytest.mark.asyncio
async def test_enabled_channels_reads_default_for_absent_rows(repo_pool):
    repo_pool.fetch.return_value = [{"user_id": 1, "push": True, "email": False}]
    result = await NotificationSettingsRepository(repo_pool).enabled_channels([1], "new_order")
    assert result == {1: (True, False)}
    assert repo_pool.fetch.await_args.args[-1] is True


@pytest.mark.asyncio
async def test_enabled_channels_empty_list_skips_query(repo_pool):
    assert await NotificationSettingsRepository(repo_pool).enabled_channels([], "new_order") == {}
    repo_pool.fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_lists_company_events_with_devices(service, repo, monkeypatch):
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", "private")
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", "public")
    repo.saved_cells.return_value = {("new_order", "email"): False}

    resp = await service.get(COMPANY)

    events = {e.event: e for e in resp.events}
    assert events[NotificationEvent.NEW_ORDER].email is False
    assert events[NotificationEvent.NEW_ORDER].push is True
    # Комплектация включена по умолчанию: молчание оставляло компанию без заявок.
    assert events[NotificationEvent.PROCUREMENT_NEW_REQUEST].push is True
    assert events[NotificationEvent.PROCUREMENT_NEW_REQUEST].email is True
    assert resp.devices_count == 2
    assert resp.push_available is True


@pytest.mark.asyncio
async def test_saved_cell_overrides_default(service, repo):
    repo.saved_cells.return_value = {("procurement_new_request", "push"): False}

    resp = await service.get(COMPANY)

    state = next(e for e in resp.events if e.event == NotificationEvent.PROCUREMENT_NEW_REQUEST)
    assert state.push is False
    assert state.email is True


@pytest.mark.asyncio
async def test_specialist_sees_only_new_offer_event(service):
    resp = await service.get(SPECIALIST)
    assert [e.event for e in resp.events] == ["procurement_new_offer"]


@pytest.mark.asyncio
async def test_admin_has_no_events(service):
    assert (await service.get(ADMIN)).events == []


@pytest.mark.asyncio
async def test_set_cell_of_foreign_event_is_422(service, repo):
    body = NotificationSettingUpdate(event="new_order", channel="push", enabled=True)
    with pytest.raises(HTTPException) as exc:
        await service.set_cell(SPECIALIST, body)
    assert exc.value.status_code == 422
    assert exc.value.detail == "Это событие недоступно для вашей роли"
    repo.set_cell.assert_not_awaited()


@pytest.mark.asyncio
async def test_set_cell_upserts(service, repo):
    body = NotificationSettingUpdate(
        event=NotificationEvent.PROCUREMENT_NEW_OFFER, channel=NotificationChannel.PUSH, enabled=False
    )
    await service.set_cell(SPECIALIST, body)
    repo.set_cell.assert_awaited_once_with(10, "procurement_new_offer", "push", False)
