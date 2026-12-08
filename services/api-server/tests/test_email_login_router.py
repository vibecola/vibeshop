# tests/test_email_login_router.py
import pytest
from httpx import ASGITransport, AsyncClient
from unittest.mock import AsyncMock, MagicMock

from app.main import app
from app.routers.oauth import get_oauth_service
from app.utils.hmac_auth import verify_hmac_signature


@pytest.fixture
def override_service():
    svc = MagicMock()
    app.dependency_overrides[get_oauth_service] = lambda: svc
    # HMAC-подпись мобильных эндпоинтов проверяется отдельными тестами;
    # здесь глушим её, чтобы не требовался Redis из lifespan.
    app.dependency_overrides[verify_hmac_signature] = lambda: None
    yield svc
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_init_returns_session_id(override_service):
    override_service.request_email_login = AsyncMock(
        return_value={"session_id": "s1", "expires_in": 900, "retry_after": 60}
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post("/api/mobile/auth/email", json={"email": "u@e.com"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["session_id"] == "s1"
    assert body["retry_after"] == 60
    assert "interval" not in body


@pytest.mark.asyncio
async def test_verify_returns_tokens_on_success(override_service):
    override_service.verify_email_code = AsyncMock(return_value={
        "access_token": "a", "refresh_token": "r", "is_new": True,
        "user": {"provider": "local", "provider_user_id": "u@e.com", "email": "u@e.com"},
    })
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            "/api/mobile/auth/email/verify",
            json={"session_id": "s1", "code": "123456"},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"] == "a"
    assert body["user"]["email"] == "u@e.com"
    override_service.verify_email_code.assert_awaited_once()
    assert override_service.verify_email_code.await_args.kwargs["session_id"] == "s1"
    assert override_service.verify_email_code.await_args.kwargs["code"] == "123456"


@pytest.mark.asyncio
async def test_verify_rejects_malformed_code_before_calling_service(override_service):
    override_service.verify_email_code = AsyncMock()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            "/api/mobile/auth/email/verify",
            json={"session_id": "s1", "code": "12"},
        )
    assert resp.status_code == 422
    override_service.verify_email_code.assert_not_awaited()


@pytest.mark.asyncio
async def test_verify_propagates_wrong_code_error(override_service):
    from fastapi import HTTPException

    override_service.verify_email_code = AsyncMock(
        side_effect=HTTPException(status_code=400, detail="Неверный код")
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.post(
            "/api/mobile/auth/email/verify",
            json={"session_id": "s1", "code": "000000"},
        )
    assert resp.status_code == 400
