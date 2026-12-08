from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.clients import notifications
from app.repositories.notification_revocations import NotificationRevocationRepository
from app.services.notification_revocations import deliver_next
from generated import notifications_pb2 as pb

_REVOKED_AT = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_account_removal_confirms_durable_job_after_rpc(monkeypatch):
    repository = AsyncMock(spec=NotificationRevocationRepository)
    repository.claim.return_value = {
        "id": 17,
        "attempts": 2,
        "oauth_account_id": 41,
        "device_id": None,
        "revoked_at": _REVOKED_AT,
    }
    rpc = AsyncMock()
    monkeypatch.setattr(notifications, "call", rpc)

    assert await deliver_next(repository)

    rpc.assert_awaited_once_with("RemoveAccount", pb.Account(account_id=41, revoked_at=_REVOKED_AT.isoformat()))
    repository.finish.assert_awaited_once_with(17, 2)
    repository.retry.assert_not_awaited()


@pytest.mark.asyncio
async def test_device_removal_retries_with_same_cutoff_after_rpc_failure(monkeypatch):
    repository = AsyncMock(spec=NotificationRevocationRepository)
    repository.claim.return_value = {
        "id": 18,
        "attempts": 2,
        "oauth_account_id": 41,
        "device_id": "phone-id",
        "revoked_at": _REVOKED_AT,
    }
    rpc = AsyncMock(side_effect=HTTPException(503))
    monkeypatch.setattr(notifications, "call", rpc)

    assert await deliver_next(repository)

    rpc.assert_awaited_once_with(
        "RemoveDevice",
        pb.RemoveDeviceRequest(account_id=41, installation_id="phone-id", revoked_at=_REVOKED_AT.isoformat()),
    )
    repository.retry.assert_awaited_once_with(18, 2)
    repository.finish.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("device_id", ["old-valid-id", "legacy device id", "устройство", "x" * 129])
async def test_permanently_invalid_revocation_job_does_not_retry(monkeypatch, device_id):
    repository = AsyncMock(spec=NotificationRevocationRepository)
    repository.claim.return_value = {
        "id": 19,
        "attempts": 2,
        "oauth_account_id": 41,
        "device_id": device_id,
        "revoked_at": _REVOKED_AT,
    }
    rpc = AsyncMock(side_effect=HTTPException(400))
    monkeypatch.setattr(notifications, "call", rpc)

    assert await deliver_next(repository)

    assert rpc.await_count == int(device_id == "old-valid-id")
    repository.finish.assert_awaited_once_with(19, 2)
    repository.retry.assert_not_awaited()
