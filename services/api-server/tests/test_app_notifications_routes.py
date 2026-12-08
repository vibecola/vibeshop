from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import grpc
import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from app.clients import notifications
from app.database import get_db_pool
from app.routers import admin_app_notifications, mobile_notifications
from app.routers.oauth import get_mobile_session, get_mobile_session_optional
from app.utils.admin_auth import require_admin
from generated import notifications_pb2 as pb


@pytest.fixture
def api():
    app = FastAPI()
    app.include_router(mobile_notifications.router)
    app.include_router(admin_app_notifications.router)
    app.dependency_overrides[get_mobile_session] = lambda: {
        "oauth_account_id": 41,
        "device_id": "session-device",
        "platform": "ios",
        "refresh_token_hash": "valid-refresh-hash",
        "login_generation": 901,
    }
    app.dependency_overrides[get_db_pool] = lambda: AsyncMock(fetchval=AsyncMock(return_value=313))
    return app


@pytest.mark.asyncio
async def test_device_registration_uses_only_trusted_session_identity(api, monkeypatch):
    rpc = AsyncMock()
    monkeypatch.setattr(notifications, "call", rpc)
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        response = await client.put(
            "/mobile/notifications/devices",
            json={"token": "test-token", "environment": "sandbox", "os_allowed": True},
        )
        spoofed = await client.put(
            "/mobile/notifications/devices",
            json={
                "token": "test-token",
                "environment": "sandbox",
                "os_allowed": True,
                "account_id": 55,
                "device_id": "other-device",
            },
        )
    assert response.status_code == 204
    assert spoofed.status_code == 422
    rpc.assert_awaited_once()
    method, request = rpc.await_args.args
    assert method == "UpsertDevice"
    assert request.account_id == 41
    assert request.installation_id == "session-device"
    assert request.login_generation == 313


@pytest.mark.asyncio
async def test_missing_bearer_blocks_legacy_registration(api, monkeypatch):
    async def reject():
        raise HTTPException(401, "Недействительная подпись")

    api.dependency_overrides[get_mobile_session] = reject
    rpc = AsyncMock()
    monkeypatch.setattr(notifications, "call", rpc)
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        result = await client.put(
            "/mobile/notifications/devices",
            json={"token": "test-token", "environment": "sandbox", "os_allowed": True},
        )
    assert result.status_code == 401
    rpc.assert_not_called()


@pytest.mark.asyncio
async def test_revoked_database_session_cannot_change_preference(api, monkeypatch):
    api.dependency_overrides[get_db_pool] = lambda: AsyncMock(fetchval=AsyncMock(return_value=None))
    rpc = AsyncMock()
    monkeypatch.setattr(notifications, "call", rpc)
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        result = await client.patch("/mobile/notifications/preference", json={"enabled": True})
    assert result.status_code == 401
    rpc.assert_not_called()


@pytest.mark.asyncio
async def test_preference_has_trusted_request_time_for_account_removal_ordering(api, monkeypatch):
    observed_at = datetime.fromisoformat("2026-12-02T10:00:00+00:00")
    api.dependency_overrides[mobile_notifications._observe_request] = lambda: observed_at
    rpc = AsyncMock(return_value=pb.Preference(enabled=True, updated_at=observed_at.isoformat()))
    monkeypatch.setattr(notifications, "call", rpc)
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        result = await client.patch("/mobile/notifications/preference", json={"enabled": True})
    assert result.status_code == 200
    assert result.json()["enabled"] is True
    assert result.json()["updated_at"] == "2026-12-02T10:00:00Z"
    rpc.assert_awaited_once_with(
        "SetPreference",
        pb.SetPreferenceRequest(account_id=41, enabled=True, updated_at=observed_at.isoformat()),
    )


@pytest.mark.asyncio
async def test_update_one_push_category_preserves_master_setting(api, monkeypatch):
    observed_at = datetime.fromisoformat("2026-12-02T10:00:00+00:00")
    api.dependency_overrides[mobile_notifications._observe_request] = lambda: observed_at
    rpc = AsyncMock(return_value=pb.Preference(
        enabled=True, updated_at=observed_at.isoformat(),
        categories={"campaign": False, "order_status": True, "photo_status": True},
    ))
    monkeypatch.setattr(notifications, "call", rpc)
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        result = await client.patch("/mobile/notifications/preference", json={"categories": {"campaign": False}})
        invalid = await client.patch("/mobile/notifications/preference", json={"categories": {"typo": False}})
    assert result.status_code == 200
    assert result.json()["categories"] == {"campaign": False, "order_status": True, "photo_status": True}
    assert invalid.status_code == 422
    rpc.assert_awaited_once()
    method, request = rpc.await_args.args
    assert method == "UpdatePreferences"
    assert request.account_id == 41
    assert not request.HasField("enabled")
    assert dict(request.categories) == {"campaign": False}


@pytest.mark.asyncio
async def test_admin_start_preserves_numeric_campaign_id_and_admin_identity(api, monkeypatch):
    api.dependency_overrides[require_admin] = lambda: {"id": 12, "role": "admin"}
    rpc = AsyncMock(return_value=pb.Campaign(id=9007199254740993))
    monkeypatch.setattr(notifications, "call", rpc)
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        result = await client.post("/admin/app-notifications/campaigns/9007199254740993/start")
    assert result.status_code == 200
    assert result.json()["id"] == "9007199254740993"
    method, request = rpc.await_args.args
    assert method == "StartCampaign"
    assert request.id == 9007199254740993
    assert request.admin_id == 12


@pytest.mark.asyncio
async def test_empty_audience_has_flat_zero_counts(api, monkeypatch):
    api.dependency_overrides[require_admin] = lambda: {"id": 12, "role": "admin"}
    rpc = AsyncMock(return_value=pb.Audience())
    monkeypatch.setattr(notifications, "call", rpc)
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        result = await client.get("/admin/app-notifications/audience")
    assert result.json() == {
        "enabled_accounts": 0,
        "os_allowed_accounts": 0,
        "reachable_accounts": 0,
        "guest_allowed_installations": 0,
        "guest_reachable_installations": 0,
        "reachable_devices": 0,
    }


@pytest.mark.asyncio
async def test_admin_test_push_accepts_string_account_id(api, monkeypatch):
    api.dependency_overrides[require_admin] = lambda: {"id": 12, "role": "admin"}
    rpc = AsyncMock()
    monkeypatch.setattr(notifications, "call", rpc)
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        result = await client.post("/admin/app-notifications/campaigns/1/test", json={"account_id": "9007199254740993"})
    assert result.status_code == 204
    rpc.assert_awaited_once_with("SendTest", pb.SendTestRequest(id=1, admin_id=12, account_id=9007199254740993))


@pytest.mark.asyncio
async def test_admin_sends_push_to_a_single_mobile_account(api, monkeypatch):
    api.dependency_overrides[require_admin] = lambda: {"id": 12, "role": "admin"}
    rpc = AsyncMock(return_value=pb.Campaign(id=4, status="running", pending=2))
    monkeypatch.setattr(notifications, "call", rpc)
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        result = await client.post(
            "/admin/app-notifications/account-pushes",
            json={
                "account_id": "9007199254740993",
                "request_id": "cb9f6be9-c77f-4e8d-bb7e-6f7250de6d37",
                "title": "Фото готово!",
                "body": "Откройте приложение",
            },
        )
    assert result.status_code == 202
    assert result.json()["pending"] == 2
    method, request = rpc.await_args.args
    assert method == "SendAccountPush"
    assert request.account_id == 9007199254740993
    assert request.admin_id == 12


@pytest.mark.asyncio
async def test_guest_registration_needs_no_hmac_and_invalid_bearer_is_rejected(api, monkeypatch):
    api.dependency_overrides[get_mobile_session_optional] = lambda: None
    rpc = AsyncMock()
    monkeypatch.setattr(notifications, "call", rpc)
    rpc.return_value.installation_token = "server-generated-token"
    registration_key = "A" * 43
    body = {
        "token": "apns-token", "provider": "apns", "enabled": True, "consent": True,
        "registration_key": registration_key,
    }
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        rejected = await client.put(
            "/mobile/push/token", headers={"Authorization": "Bearer expired"}, json=body,
        )
        registered = await client.put("/mobile/push/token", json=body)
        combined = await client.put(
            "/mobile/push/token", headers={"X-Push-Installation-Token": "p" * 43}, json=body,
        )
    assert rejected.status_code == 401
    assert registered.status_code == 201
    assert registered.json() == {"installation_token": "server-generated-token"}
    assert combined.status_code == 422
    rpc.assert_awaited_once()
    assert rpc.await_args.args[1].account_id == 0
    assert rpc.await_args.args[1].registration_key == registration_key


@pytest.mark.asyncio
async def test_guest_installation_can_bind_with_only_installation_key_and_bearer(api, monkeypatch):
    api.dependency_overrides[get_mobile_session_optional] = lambda: {
        "oauth_account_id": 41,
        "device_id": "trusted-session-device",
        "platform": "ios",
        "refresh_token_hash": "valid-refresh-hash",
    }
    rpc = AsyncMock(return_value=pb.InstallationRegistration())
    monkeypatch.setattr(notifications, "call", rpc)
    installation_key = "p" * 43
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        bound = await client.put(
            "/mobile/push/token",
            headers={"Authorization": "Bearer valid", "X-Push-Installation-Token": installation_key},
        )
    assert bound.status_code == 204
    method, request = rpc.await_args.args
    assert method == "RegisterInstallation"
    assert request.account_id == 41
    assert request.session_device_id == "trusted-session-device"
    assert request.platform == "ios"
    assert request.installation_token == installation_key
    assert not request.HasField("token")
    assert not request.HasField("os_allowed")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("grpc_code", "error_code"),
    [
        (grpc.StatusCode.ALREADY_EXISTS, "push_token_in_use"),
        (grpc.StatusCode.FAILED_PRECONDITION, "registration_stale"),
        (grpc.StatusCode.ABORTED, "registration_key_mismatch"),
        (grpc.StatusCode.ABORTED, "registration_key_confirmed"),
    ],
)
async def test_guest_registration_conflicts_return_machine_readable_code(api, monkeypatch, grpc_code, error_code):
    api.dependency_overrides[get_mobile_session_optional] = lambda: None
    rpc = AsyncMock(side_effect=grpc.aio.AioRpcError(
        grpc_code, grpc.aio.Metadata(), grpc.aio.Metadata(("x-error-code", error_code)), "fixture message",
    ))
    monkeypatch.setattr(notifications, "_stub", SimpleNamespace(RegisterInstallation=rpc))
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
        response = await client.put("/mobile/push/token", json={"provider": "apns", "enabled": True})
    assert response.status_code == 409
    assert response.headers["X-Error-Code"] == error_code
