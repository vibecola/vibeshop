import json

import httpx
import pytest
from fastapi import HTTPException

from app.clients import payment_gateway
from app.clients.payment_gateway import (
    AcquiringGatewayClient,
    GatewayOrderStatus,
    GatewayRegisterResult,
)


@pytest.mark.asyncio
async def test_gateway_client_registers_order(monkeypatch):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["token"] = request.headers.get("X-Admin-Token")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "provider": "provider_a",
                "provider_payment_id": "pay-777",
                "payment_url": "https://pay.example/777",
            },
        )

    async def fake_client():
        return httpx.AsyncClient(
            base_url="http://acquiring:8080",
            transport=httpx.MockTransport(handler),
            headers={"X-Admin-Token": "admin-secret"},
        )

    monkeypatch.setattr(payment_gateway, "_get_http_client", fake_client)

    client = AcquiringGatewayClient(provider="provider_a")
    res = await client.register_order(
        order_number="topup-7",
        amount=50000,
        description="Пополнение баланса",
        client_id="42",
    )

    assert res == GatewayRegisterResult(
        provider_payment_id="pay-777",
        payment_url="https://pay.example/777",
    )
    assert captured["url"] == "http://acquiring:8080/internal/v1/orders"
    assert captured["token"] == "admin-secret"
    assert captured["body"] == {
        "provider": "provider_a",
        "order_number": "topup-7",
        "amount": 50000,
        "description": "Пополнение баланса",
        "client_id": "42",
    }


@pytest.mark.asyncio
async def test_gateway_client_gets_order_status(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body == {"provider": "provider_a", "provider_payment_id": "pay-777"}
        return httpx.Response(
            200,
            json={
                "raw_status": "CONFIRMED",
                "is_paid": True,
                "is_declined": False,
                "is_expired": False,
                "is_gateway_error": False,
                "is_not_found": False,
                "paid_amount": 50000,
                "error_code": "0",
                "error": None,
            },
        )

    async def fake_client():
        return httpx.AsyncClient(
            base_url="http://acquiring:8080",
            transport=httpx.MockTransport(handler),
        )

    monkeypatch.setattr(payment_gateway, "_get_http_client", fake_client)

    st = await AcquiringGatewayClient(provider="provider_a").get_order_status("pay-777")
    assert st == GatewayOrderStatus(
        raw_status="CONFIRMED",
        is_paid=True,
        is_declined=False,
        is_expired=False,
        is_gateway_error=False,
        is_not_found=False,
        paid_amount=50000,
        error_code="0",
        error=None,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "detail"),
    [
        (502, "Ошибка платёжного шлюза"),
        (503, "Платёжный шлюз не настроен"),
        (504, "Платёжный шлюз не ответил вовремя"),
    ],
)
async def test_gateway_client_forwards_gateway_errors(monkeypatch, code, detail):
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(code, json={"detail": detail})

    async def fake_client():
        return httpx.AsyncClient(
            base_url="http://acquiring:8080",
            transport=httpx.MockTransport(handler),
        )

    monkeypatch.setattr(payment_gateway, "_get_http_client", fake_client)

    with pytest.raises(HTTPException) as exc:
        await AcquiringGatewayClient(provider="provider_a").register_order(
            order_number="topup-1", amount=1000, description="Пополнение"
        )
    assert exc.value.status_code == code
    assert exc.value.detail == detail


@pytest.mark.asyncio
async def test_gateway_client_maps_timeout_to_504(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    async def fake_client():
        return httpx.AsyncClient(
            base_url="http://acquiring:8080",
            transport=httpx.MockTransport(handler),
        )

    monkeypatch.setattr(payment_gateway, "_get_http_client", fake_client)

    with pytest.raises(HTTPException) as exc:
        await AcquiringGatewayClient(provider="provider_a").register_order(
            order_number="topup-1", amount=1000, description="Пополнение"
        )
    assert exc.value.status_code == 504
    assert exc.value.detail == "Платёжный шлюз не ответил вовремя"


@pytest.mark.asyncio
async def test_gateway_client_maps_connect_error_to_502(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async def fake_client():
        return httpx.AsyncClient(
            base_url="http://acquiring:8080",
            transport=httpx.MockTransport(handler),
        )

    monkeypatch.setattr(payment_gateway, "_get_http_client", fake_client)

    with pytest.raises(HTTPException) as exc:
        await AcquiringGatewayClient(provider="provider_a").get_order_status("pay-1")
    assert exc.value.status_code == 502
    assert exc.value.detail == "Ошибка платёжного шлюза"
