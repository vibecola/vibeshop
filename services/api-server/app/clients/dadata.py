"""Клиент геоподсказок (адреса, города, обратное геокодирование, расход лимита).

Сетевой обмен и ключи вынесены в внутренний сервис `services/integrations`.
Здесь остаются модели ответа, маппинг ошибок в HTTPException и push-оповещение
при отказе по квоте/ключу (401/403/429) с паузой, чтобы не заваливать ntfy.
"""
from __future__ import annotations

import time

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field

from app.clients import integrations, ntfy
from app.utils.logging import get_logger

logger = get_logger("clients.dadata")

_TIMEOUT = 8.0

_REFUSAL_REASONS = {
    401: "ключ не ушёл в запрос",
    403: "исчерпан дневной лимит или ключ недействителен",
    429: "слишком много запросов в секунду",
}

_ALERT_COOLDOWN_SECONDS = 1800
_alerted_at: dict[int, float] = {}

_ADDRESS_SERVICE = "Сервис адресов"
_CITY_SERVICE = "Сервис подсказок городов"


def _alert_refusal(status: int, context: str) -> None:
    """Push о том, что подсказки встали. Не чаще раза в _ALERT_COOLDOWN_SECONDS."""
    now = time.monotonic()
    last = _alerted_at.get(status)
    if last is not None and now - last < _ALERT_COOLDOWN_SECONDS:
        return
    _alerted_at[status] = now
    logger.error(f"DaData отказала | status={status} | {context}")
    ntfy.notify(
        "DaData: подсказки адресов встали",
        f"DaData ответила {status}: {_REFUSAL_REASONS.get(status, 'отказ')}.\n"
        f"Запрос: {context}.\n"
        "Пока так, люди видят «сервис адресов недоступен» вместо подсказок.",
        tags="rotating_light",
        priority="high",
    )


async def _post(path: str, payload: dict, *, service: str, context: str) -> list[dict]:
    try:
        response = await integrations.request("POST", path, json=payload, timeout=_TIMEOUT)
    except httpx.TimeoutException as e:
        logger.warning(f"Geo timeout | {context}")
        raise HTTPException(status_code=504, detail=f"{service} не ответил вовремя") from e
    except Exception as e:
        logger.error(f"Geo unexpected error: {e} | {context}")
        raise HTTPException(status_code=502, detail=f"{service} недоступен. Попробуйте позже") from e

    if response.status_code == 200:
        try:
            raw = response.json().get("suggestions", [])
        except ValueError as e:
            logger.error(f"Geo invalid JSON | {context}")
            raise HTTPException(status_code=502, detail=f"{service} недоступен. Попробуйте позже") from e
        return raw if isinstance(raw, list) else []

    body = {}
    try:
        body = response.json()
    except Exception:
        body = {}

    upstream_status = body.get("upstream_status")
    if upstream_status in _REFUSAL_REASONS:
        _alert_refusal(upstream_status, context)
        raise HTTPException(
            status_code=503, detail=f"{service} недоступен. Попробуйте позже"
        )
    if response.status_code == 503:
        raise HTTPException(status_code=503, detail=f"{service} недоступен")
    if response.status_code == 504:
        logger.warning(f"Geo upstream timeout | {context}")
        raise HTTPException(status_code=504, detail=f"{service} не ответил вовремя")
    logger.error(f"Geo HTTP error {response.status_code} | {context}")
    raise HTTPException(status_code=502, detail=f"{service} недоступен. Попробуйте позже")


class AddressSuggestion(BaseModel):
    value: str
    postal_code: str | None = None
    region: str | None = None
    city: str | None = None
    street: str | None = None
    house: str | None = None
    lat: float | None = None
    lon: float | None = None
    fias_id: str | None = None


class CitySuggestion(BaseModel):
    name: str
    label: str
    region: str | None = None
    fias_id: str | None = None
    lat: float | None = None
    lon: float | None = None


async def suggest_cities(query: str, count: int = 10) -> list[CitySuggestion]:
    raw = await _post(
        "/internal/v1/geo/suggest-cities",
        {"query": query, "count": count},
        service=_CITY_SERVICE,
        context=f"city query={query!r}",
    )
    return [CitySuggestion(**item) for item in raw]


async def suggest_address(query: str, count: int = 10) -> list[AddressSuggestion]:
    raw = await _post(
        "/internal/v1/geo/suggest-address",
        {"query": query, "count": count},
        service=_ADDRESS_SERVICE,
        context=f"query={query!r}",
    )
    return [AddressSuggestion(**item) for item in raw]


async def geolocate_address(lat: float, lon: float, count: int = 1) -> list[AddressSuggestion]:
    raw = await _post(
        "/internal/v1/geo/geolocate",
        {"lat": lat, "lon": lon, "count": count},
        service=_ADDRESS_SERVICE,
        context=f"geolocate lat={lat!r} lon={lon!r}",
    )
    return [AddressSuggestion(**item) for item in raw]


class DailyUsage(BaseModel):
    date: str = ""
    services: dict[str, int] = Field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.services.values())


class DailyUsageStatus(BaseModel):
    usage: DailyUsage | None = None
    reason: str | None = None


async def fetch_daily_usage_status() -> DailyUsageStatus:
    """Расход за сегодня или причина, почему его не удалось прочитать."""
    try:
        response = await integrations.request("GET", "/internal/v1/geo/daily-usage", timeout=_TIMEOUT)
        if response.status_code != 200:
            return DailyUsageStatus(reason="DaData не ответила на запрос расхода")
        raw = response.json()
    except Exception as e:
        logger.warning(f"Geo: не удалось прочитать расход за сегодня | err={e}")
        return DailyUsageStatus(reason="DaData не ответила на запрос расхода")

    if not raw.get("configured", True) or raw.get("reason"):
        return DailyUsageStatus(reason=raw.get("reason") or "DaData не ответила на запрос расхода")

    services = {
        str(name): int(value)
        for name, value in (raw.get("services") or {}).items()
        if isinstance(value, (int, float))
    }
    return DailyUsageStatus(usage=DailyUsage(date=str(raw.get("date") or ""), services=services))


async def fetch_daily_usage() -> DailyUsage | None:
    status = await fetch_daily_usage_status()
    return status.usage
