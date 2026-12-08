"""Клиент баланса облачного биллинга через внутренний сервис `services/integrations`."""
from __future__ import annotations

import httpx
from pydantic import BaseModel

from app.clients import integrations
from app.config import settings


class BillingBalance(BaseModel):
    balance: float
    currency: str = "RUB"
    name: str = ""
    active: bool = True


class YandexCloudError(RuntimeError):
    """Баланс прочитать не удалось; текст — причина для человека."""


async def fetch_billing_balance() -> BillingBalance:
    try:
        response = await integrations.request(
            "GET",
            "/internal/v1/cloud/balance",
            timeout=settings.YANDEX_CLOUD_TIMEOUT_SECONDS * 2 + 5.0,
        )
    except httpx.HTTPError as exc:
        raise YandexCloudError("Yandex Cloud не ответил на запрос баланса") from exc

    try:
        body = response.json()
    except Exception:
        body = {}

    if response.status_code != 200:
        detail = body.get("detail") or f"Yandex Cloud ответил {response.status_code} на запрос баланса"
        raise YandexCloudError(str(detail))

    try:
        return BillingBalance(**body)
    except Exception as exc:
        raise YandexCloudError("Yandex Cloud ответил без баланса") from exc
