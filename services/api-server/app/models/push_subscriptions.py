"""Уведомления о новых заказах на сайте: подписки устройств (NEC-456)."""

import ipaddress
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

_HINT_MAX = 64
_BAD_ENDPOINT = "Недопустимый адрес доставки"


def _is_public_https_url(value: str) -> bool:
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return False
    host = (parts.hostname or "").rstrip(".")
    if parts.scheme != "https" or not host or "@" in parts.netloc:
        return False
    if port not in (None, 443):
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return False
    if host == "localhost" or host.endswith(".localhost"):
        return False
    # Однословное имя («intranet», «redis») разрешается только внутри сети.
    return "." in host


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=256)
    auth: str = Field(min_length=1, max_length=64)


class PushSubscriptionCreate(BaseModel):
    """То, что браузер отдаёт из `PushSubscription.toJSON()`, плюс подсказки об устройстве."""

    endpoint: str = Field(min_length=1, max_length=1024)
    keys: PushKeys
    device_model: str | None = None
    platform_version: str | None = None
    is_touch: bool = False

    @field_validator("endpoint")
    @classmethod
    def _public_https_only(cls, value: str) -> str:
        # Хост списком не проверяем: у Apple, Google, Mozilla и Microsoft свои
        # домены, и новый браузер не должен ломаться о закрытый список. Но
        # адрес пишет клиент, а запрос по нему уходит из сети сервера, поэтому
        # отсекаем всё, что похоже на адрес внутри неё. Имя, которое
        # разрешается во внутренний адрес, ловит уже clients/webpush.py.
        if not value.startswith("https://"):
            raise ValueError("Адрес доставки должен начинаться с https://")
        if not _is_public_https_url(value):
            raise ValueError(_BAD_ENDPOINT)
        return value

    @field_validator("device_model", "platform_version")
    @classmethod
    def _trim_hint(cls, value: str | None) -> str | None:
        # Обрезаем, а не отказываем: кривая подсказка об устройстве не повод
        # оставить человека без уведомлений.
        if value is None:
            return None
        value = value.strip()[:_HINT_MAX]
        return value or None


class PushPublicKeyResponse(BaseModel):
    public_key: str


class PushDeviceResponse(BaseModel):
    id: int
    endpoint: str
    platform: Literal["ios", "android", "windows", "macos", "linux", "other"]
    device: str
    browser: str | None
    created_at: datetime
    last_success_at: datetime | None
