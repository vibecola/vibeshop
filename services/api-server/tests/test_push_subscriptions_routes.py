"""HTTP-контракт устройств для уведомлений о заказах (NEC-456)."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.routers.push_subscriptions import get_push_service
from app.services.push_subscriptions import PushSubscriptionService
from app.utils import security

BASE = "/api/users/me/push-subscriptions"
COMPANY = {"id": 7, "user_type": "company"}
SPECIALIST = {"id": 8, "user_type": "specialist"}
ANDROID = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Mobile Safari/537.36"
)


def _row(subscription_id: int = 1) -> dict:
    return {
        "id": subscription_id,
        "user_id": 7,
        "endpoint": f"https://push.example/{subscription_id}",
        "p256dh": "p",
        "auth": "a",
        "user_agent": ANDROID,
        "device_model": "SM-S918B",
        "platform_version": "14.0.0",
        "is_touch": True,
        "created_at": datetime(2026, 9, 15, 10, 0, tzinfo=UTC),
        "last_success_at": None,
    }


@pytest.fixture
def repo():
    repo = MagicMock()
    repo.upsert = AsyncMock(return_value=_row())
    repo.list_for_user = AsyncMock(return_value=[_row()])
    repo.get_for_user = AsyncMock(return_value=_row())
    repo.delete_for_user = AsyncMock(return_value=True)
    repo.delete = AsyncMock()
    repo.mark_success = AsyncMock()
    return repo


@pytest.fixture
def client(repo, monkeypatch):
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", "private")
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", "BPublicKey")
    app.dependency_overrides[get_push_service] = lambda: PushSubscriptionService(repo)
    app.dependency_overrides[security.get_current_user] = lambda: COMPANY
    with TestClient(app) as test_client:
        yield test_client


def test_public_key(client):
    response = client.get(f"{BASE}/key")
    assert response.status_code == 200
    assert response.json() == {"public_key": "BPublicKey"}


def test_public_key_503_without_keys(client, monkeypatch):
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", "")
    response = client.get(f"{BASE}/key")
    assert response.status_code == 503
    assert response.json()["detail"] == "Уведомления временно недоступны"


def test_subscribe_reads_user_agent_from_header(client, repo):
    response = client.put(
        BASE,
        json={
            "endpoint": "https://push.example/1",
            "keys": {"p256dh": "p", "auth": "a"},
            "device_model": "SM-S918B",
            "platform_version": "14.0.0",
            "is_touch": True,
        },
        headers={"User-Agent": ANDROID},
    )
    assert response.status_code == 200
    assert repo.upsert.await_args.kwargs["user_agent"] == ANDROID
    body = response.json()
    assert body["platform"] == "android"
    assert body["device"] == "SM-S918B · Android 14"
    assert body["browser"] == "Chrome"


def test_subscribe_rejects_plain_http_endpoint(client, repo):
    response = client.put(BASE, json={"endpoint": "http://push.example/1", "keys": {"p256dh": "p", "auth": "a"}})
    assert response.status_code == 422
    repo.upsert.assert_not_awaited()


def test_list_devices(client):
    response = client.get(BASE)
    assert response.status_code == 200
    assert [device["id"] for device in response.json()] == [1]


def test_specialist_can_use_devices(client):
    # Специалист получает уведомления комплектации, поэтому устройства ему открыты.
    app.dependency_overrides[security.get_current_user] = lambda: SPECIALIST
    assert client.get(BASE).status_code == 200
    assert client.get(f"{BASE}/key").status_code == 200


def test_remove_device(client, repo):
    assert client.delete(f"{BASE}/1").status_code == 204
    repo.delete_for_user.assert_awaited_once_with(7, 1)


def test_remove_foreign_device_is_404(client, repo):
    repo.delete_for_user.return_value = False
    assert client.delete(f"{BASE}/99").status_code == 404


def test_send_test(client, monkeypatch):
    monkeypatch.setattr("app.services.push_subscriptions.webpush.send", AsyncMock(return_value="ok"))
    assert client.post(f"{BASE}/1/test").status_code == 204


def test_versioned_prefix_serves_the_same_routes(client):
    assert client.get("/api/v1/users/me/push-subscriptions/key").status_code == 200


@pytest.fixture
def fresh_limiter():
    # Счётчики slowapi живут в памяти процесса и общие для всего прогона.
    app.state.limiter.reset()
    was_enabled = app.state.limiter.enabled
    app.state.limiter.enabled = True
    yield
    app.state.limiter.enabled = was_enabled
    app.state.limiter.reset()


def test_subscribe_is_rate_limited(client, fresh_limiter):
    body = {"endpoint": "https://push.example/1", "keys": {"p256dh": "p", "auth": "a"}}
    statuses = [client.put(BASE, json=body).status_code for _ in range(11)]
    assert statuses == [200] * 10 + [429]


def test_send_test_is_rate_limited(client, fresh_limiter, monkeypatch):
    monkeypatch.setattr("app.services.push_subscriptions.webpush.send", AsyncMock(return_value="ok"))
    statuses = [client.post(f"{BASE}/1/test").status_code for _ in range(11)]
    assert statuses == [204] * 10 + [429]
