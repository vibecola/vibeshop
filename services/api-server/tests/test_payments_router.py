from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.payments import PaymentStatus, TopupResponse
from app.routers.oauth import get_mobile_session
from app.routers.payments import get_payments_service


@pytest.mark.asyncio
async def test_post_topup_returns_201():
    service = AsyncMock()
    service.create_topup = AsyncMock(return_value=TopupResponse(
        payment_id=1, payment_url="https://gateway/pay/1", status=PaymentStatus.PENDING,
    ))
    app.dependency_overrides[get_payments_service] = lambda: service
    app.dependency_overrides[get_mobile_session] = lambda: {"oauth_account_id": 42}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.post(
                "/api/customer/balance/topup",
                json={"amount": 50000, "idempotency_key": "abcdef12345"},
            )
        assert resp.status_code == 201
        assert resp.json()["payment_url"] == "https://gateway/pay/1"
    finally:
        app.dependency_overrides.clear()


def _messages(resp) -> list[str]:
    return [e["msg"] for e in resp.json()["detail"]]


@pytest.mark.asyncio
async def test_post_topup_short_idempotency_key_russian_message():
    app.dependency_overrides[get_payments_service] = lambda: AsyncMock()
    app.dependency_overrides[get_mobile_session] = lambda: {"oauth_account_id": 42}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.post(
                "/api/customer/balance/topup",
                json={"amount": 50000, "idempotency_key": "short"},
            )
        assert resp.status_code == 422
        assert "Ключ идемпотентности должен содержать не менее 8 символов" in _messages(resp)
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_post_topup_non_positive_amount_russian_message():
    app.dependency_overrides[get_payments_service] = lambda: AsyncMock()
    app.dependency_overrides[get_mobile_session] = lambda: {"oauth_account_id": 42}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            resp = await ac.post(
                "/api/customer/balance/topup",
                json={"amount": 0, "idempotency_key": "abcdef12345"},
            )
        assert resp.status_code == 422
        assert "Сумма пополнения должна быть больше нуля" in _messages(resp)
    finally:
        app.dependency_overrides.clear()
