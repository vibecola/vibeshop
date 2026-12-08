"""Общий HTTP-клиент внутреннего сервиса `services/integrations`.

Держит один переиспользуемый `httpx.AsyncClient` с заголовком `X-Admin-Token`
на текущий event loop и закрывается на остановке приложения (`close_http_client`).
"""
from __future__ import annotations

import asyncio

import httpx

from app.config import settings

_client: httpx.AsyncClient | None = None
_client_loop: asyncio.AbstractEventLoop | None = None


def _base_url() -> str:
    return settings.INTEGRATIONS_BASE_URL.rstrip("/")


def _headers() -> dict[str, str]:
    headers = {"Accept": "application/json"}
    if settings.ADMIN_TOKEN:
        headers["X-Admin-Token"] = settings.ADMIN_TOKEN
    return headers


def get_http_client() -> httpx.AsyncClient:
    global _client, _client_loop
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if _client is None or _client.is_closed or (loop is not None and _client_loop is not loop):
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.INTEGRATIONS_TIMEOUT, connect=5.0),
        )
        _client_loop = loop
    return _client


async def close_http_client() -> None:
    global _client, _client_loop
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None
    _client_loop = None


async def request(
    method: str,
    path: str,
    *,
    json: dict | None = None,
    timeout: float | httpx.Timeout | None = None,
) -> httpx.Response:
    url = f"{_base_url()}{path}"
    kwargs: dict = {"headers": _headers()}
    if json is not None:
        kwargs["json"] = json
    if timeout is not None:
        kwargs["timeout"] = timeout
    return await get_http_client().request(method, url, **kwargs)
