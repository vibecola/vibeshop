from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers.oauth import get_oauth_service, router
from app.services.oauth import OAuthService


def _make_fake_svc():
    fake_svc = AsyncMock(spec=OAuthService)
    fake_svc.login_vk = AsyncMock(return_value={
        "access_token": "our_mobile_token",
        "refresh_token": "our_mobile_refresh",
        "is_new": True,
        "user": {
            "provider": "vk",
            "provider_user_id": "99",
            "first_name": "Ivan",
            "last_name": "Petrov",
            "avatar": "",
            "email": "i@e.com",
            "phone": "",
        },
    })
    fake_svc.login_yandex = AsyncMock(return_value={
        "access_token": "our_mobile_token",
        "refresh_token": "our_mobile_refresh",
        "is_new": True,
        "user": {
            "provider": "yandex",
            "provider_user_id": "1000034426",
            "first_name": "Ivan",
            "last_name": "Petrov",
            "avatar": "https://avatars.yandex.net/get-yapic/131652443/islands-200",
            "email": "ivan@yandex.ru",
            "phone": "+79991234567",
        },
    })
    fake_svc.refresh_mobile_tokens = AsyncMock(return_value={
        "access_token": "our_mobile_token_next",
        "refresh_token": "our_mobile_refresh_next",
    })
    fake_svc.get_current_mobile_user = AsyncMock(return_value={
        "provider": "vk",
        "provider_user_id": "99",
        "first_name": "Ivan",
        "last_name": "Petrov",
        "email": "i@e.com",
        "avatar": "",
        "phone": "",
    })
    fake_svc.logout = AsyncMock()
    return fake_svc


@pytest.fixture
def client():
    app = FastAPI()
    app.state.limiter = MagicMock()
    app.include_router(router, prefix="/api/mobile")

    fake_svc = _make_fake_svc()
    app.dependency_overrides[get_oauth_service] = lambda: fake_svc

    yield TestClient(app), fake_svc

    app.dependency_overrides.clear()


def test_vk_login_returns_our_token_pair(client):
    c, _ = client
    resp = c.post("/api/mobile/auth/vk", json={
        "code": "abc",
        "code_verifier": "v" * 43,
        "device_id": "dev-1",
        "redirect_uri": "https://buildshop.app/cb",
        "platform": "ios",
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["access_token"] == "our_mobile_token"
    assert body["refresh_token"] == "our_mobile_refresh"
    assert body["user"]["first_name"] == "Ivan"
    assert body["is_new"] is True


def test_yandex_login_returns_our_token_pair(client):
    c, fake_svc = client
    resp = c.post("/api/mobile/auth/yandex", json={
        "code": "abc",
        "code_verifier": "v" * 43,
        "device_id": "dev-1",
        "redirect_uri": "https://buildshop.app/cb",
        "platform": "ios",
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["access_token"] == "our_mobile_token"
    assert body["refresh_token"] == "our_mobile_refresh"
    assert body["user"]["provider"] == "yandex"
    fake_svc.login_yandex.assert_awaited_once()


def test_vk_login_rejects_short_code_verifier(client):
    c, _ = client
    resp = c.post("/api/mobile/auth/vk", json={
        "code": "abc",
        "code_verifier": "short",
        "device_id": "d",
        "redirect_uri": "https://x",
        "platform": "android",
    })
    assert resp.status_code == 422


def test_mobile_refresh_returns_new_pair(client):
    c, fake_svc = client
    resp = c.post("/api/mobile/auth/refresh", json={"refresh_token": "our_mobile_refresh"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["access_token"] == "our_mobile_token_next"
    assert resp.json()["refresh_token"] == "our_mobile_refresh_next"
    fake_svc.refresh_mobile_tokens.assert_awaited_once()


def test_auth_me_returns_user(client):
    c, _ = client
    resp = c.get("/api/mobile/auth/me", headers={"Authorization": "Bearer our_mobile_token"})
    assert resp.status_code == 200
    assert resp.json()["first_name"] == "Ivan"


def test_auth_me_401_without_token(client):
    c, _ = client
    resp = c.get("/api/mobile/auth/me")
    assert resp.status_code == 401


def test_logout_calls_service(client):
    c, fake_svc = client
    resp = c.post("/api/mobile/auth/logout", headers={"Authorization": "Bearer our_mobile_token"})
    assert resp.status_code == 200
    fake_svc.logout.assert_awaited_once_with(access_token="our_mobile_token")


def test_unknown_provider_returns_501(client):
    c, _ = client
    resp = c.post("/api/mobile/auth/google", json={
        "code": "abc",
        "code_verifier": "v" * 43,
        "device_id": "dev-1",
        "redirect_uri": "https://buildshop.app/cb",
        "platform": "ios",
    })
    assert resp.status_code == 501
