"""Внутренний HTTP-клиент к сервису эквайринга (services/acquiring).

Все банковские интеграции, ключи терминалов и дополнительные корневые
сертификаты изолированы в services/acquiring. api-server общается с ним по
внутренней сети Docker с заголовком X-Admin-Token.
"""
import asyncio
from dataclasses import dataclass
from typing import Protocol

import httpx
from fastapi import HTTPException

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("clients.payment_gateway")


class PaymentOrderStatus(Protocol):
    """Статус заказа в терминах, одинаковых для всех эквайрингов."""

    error: str | None
    paid_amount: int | None
    error_code: str | None

    @property
    def is_paid(self) -> bool: ...
    @property
    def is_declined(self) -> bool: ...
    @property
    def is_expired(self) -> bool: ...
    @property
    def is_gateway_error(self) -> bool: ...
    @property
    def is_not_found(self) -> bool: ...


class PaymentRegisterResult(Protocol):
    provider_payment_id: str
    payment_url: str


class PaymentClient(Protocol):
    """Контракт эквайринга."""

    provider: str

    async def register_order(
        self,
        *,
        order_number: str,
        amount: int,
        description: str,
        client_id: str | None = None,
    ) -> PaymentRegisterResult: ...

    async def get_order_status(
        self, provider_payment_id: str
    ) -> PaymentOrderStatus: ...


@dataclass
class GatewayRegisterResult:
    provider_payment_id: str
    payment_url: str


@dataclass
class GatewayOrderStatus:
    raw_status: str = ""
    is_paid: bool = False
    is_declined: bool = False
    is_expired: bool = False
    is_gateway_error: bool = False
    is_not_found: bool = False
    paid_amount: int | None = None
    error_code: str | None = None
    error: str | None = None


_shared_client: httpx.AsyncClient | None = None
_client_lock = asyncio.Lock()


async def _get_http_client() -> httpx.AsyncClient:
    global _shared_client
    if _shared_client is None or _shared_client.is_closed:
        async with _client_lock:
            if _shared_client is None or _shared_client.is_closed:
                _shared_client = httpx.AsyncClient(
                    base_url=settings.ACQUIRING_BASE_URL.rstrip("/"),
                    timeout=settings.ACQUIRING_TIMEOUT,
                    headers={"X-Admin-Token": settings.ADMIN_TOKEN},
                )
    return _shared_client


async def close_http_client() -> None:
    """Закрыть общий клиент при остановке приложения (вызывается в lifespan)."""
    global _shared_client
    if _shared_client is not None and not _shared_client.is_closed:
        await _shared_client.aclose()
    _shared_client = None


def _extract_detail(resp: httpx.Response, fallback: str) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict) and isinstance(data.get("detail"), str) and data["detail"]:
            return data["detail"]
    except ValueError:
        pass
    return fallback


class AcquiringGatewayClient:
    """HTTP-клиент к services/acquiring для конкретного провайдера."""

    def __init__(self, provider: str) -> None:
        self.provider = provider

    async def _post(self, path: str, payload: dict) -> dict:
        if not settings.ACQUIRING_BASE_URL:
            raise HTTPException(status_code=503, detail="Платёжный шлюз не настроен")
        try:
            client = await _get_http_client()
            resp = await client.post(path, json=payload)
        except httpx.TimeoutException:
            logger.warning("acquiring %s timeout (provider=%s)", path, self.provider)
            raise HTTPException(
                status_code=504, detail="Платёжный шлюз не ответил вовремя"
            )
        except httpx.HTTPError as e:
            logger.error("acquiring %s error (provider=%s): %s", path, self.provider, e)
            raise HTTPException(status_code=502, detail="Ошибка платёжного шлюза")

        if resp.status_code >= 400:
            status_code = resp.status_code if resp.status_code in (502, 503, 504) else 502
            detail = _extract_detail(resp, "Ошибка платёжного шлюза")
            logger.warning(
                "acquiring %s returned %s (provider=%s): %s",
                path, resp.status_code, self.provider, detail,
            )
            raise HTTPException(status_code=status_code, detail=detail)

        try:
            return resp.json()
        except ValueError as e:
            logger.error("acquiring %s invalid JSON (provider=%s): %s", path, self.provider, e)
            raise HTTPException(
                status_code=502, detail="Платёжный шлюз вернул некорректный ответ"
            )

    async def register_order(
        self,
        *,
        order_number: str,
        amount: int,
        description: str,
        client_id: str | None = None,
    ) -> GatewayRegisterResult:
        payload: dict = {
            "provider": self.provider,
            "order_number": order_number,
            "amount": amount,
            "description": description,
        }
        if client_id:
            payload["client_id"] = client_id

        data = await self._post("/internal/v1/orders", payload)
        payment_id = data.get("provider_payment_id")
        payment_url = data.get("payment_url")
        if not payment_id or not payment_url:
            logger.error("acquiring bad register response (provider=%s): %s", self.provider, data)
            raise HTTPException(
                status_code=502, detail="Платёжный шлюз вернул некорректный ответ"
            )
        return GatewayRegisterResult(
            provider_payment_id=str(payment_id),
            payment_url=str(payment_url),
        )

    async def get_order_status(self, provider_payment_id: str) -> GatewayOrderStatus:
        data = await self._post(
            "/internal/v1/orders/status",
            {
                "provider": self.provider,
                "provider_payment_id": provider_payment_id,
            },
        )
        return GatewayOrderStatus(
            raw_status=str(data.get("raw_status") or ""),
            is_paid=bool(data.get("is_paid")),
            is_declined=bool(data.get("is_declined")),
            is_expired=bool(data.get("is_expired")),
            is_gateway_error=bool(data.get("is_gateway_error")),
            is_not_found=bool(data.get("is_not_found")),
            paid_amount=data.get("paid_amount"),
            error_code=data.get("error_code"),
            error=data.get("error"),
        )
