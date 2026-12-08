"""Отправка web push через сервисы доставки браузеров (NEC-456).

Один вызов — одно уведомление на одно устройство. Исходов три, потому что
вызывающему важно ровно одно различие: подписки больше нет (браузер удалён,
разрешение отозвано — строку надо удалить) или не получилось прямо сейчас
(сеть, 5xx сервиса — строка остаётся).
"""

import base64
import ipaddress
import json
import socket
from typing import Literal

import aiohttp
from aiohttp.abc import AbstractResolver, ResolveResult
from aiohttp.resolver import DefaultResolver
from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid
from pywebpush import WebPushException, webpush_async

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("clients.webpush")

PushResult = Literal["ok", "gone", "failed"]

# Сутки. Заказ, о котором не узнали за сутки, уведомлением уже не новость, а
# телефон, пролежавший выключенным неделю, не должен при включении высыпать на
# экран всю неделю заказов.
TTL_SECONDS = 86_400
_TIMEOUT_SECONDS = 10.0
# 404 отвечают Apple и Mozilla, 410 — Google и Microsoft. Оба значат «подписки
# больше нет», и повторять отправку на неё бессмысленно.
_GONE_STATUSES = {404, 410}
_LOG_ERROR_MAX = 200


def check_vapid_keys() -> str | None:
    """Что не так с парой VAPID, или None. Выключенный канал проблемой не считается."""
    if not settings.push_enabled:
        return None
    try:
        vapid = Vapid.from_string(settings.VAPID_PRIVATE_KEY.strip())
        derived = vapid.public_key.public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
    except Exception as exc:
        return f"приватный ключ VAPID не читается ({type(exc).__name__})"
    public_key = settings.VAPID_PUBLIC_KEY.strip()
    try:
        expected = base64.urlsafe_b64decode(public_key + "=" * (-len(public_key) % 4))
    except ValueError:
        expected = b""
    if derived != expected:
        return "публичный ключ VAPID не соответствует приватному"
    return None


def log_channel_state() -> None:
    """Одна строка на старте: канал выключен или ключи не складываются в пару."""
    if not settings.push_enabled:
        logger.warning(
            "Уведомления о заказах на сайте выключены: не заданы ключи VAPID "
            "(secrets/vapid_private_key.txt и vapid_public_key.txt)"
        )
        return
    problem = check_vapid_keys()
    if problem is not None:
        # Браузер подпишется на публичный ключ, а сервис доставки отвергнет
        # подпись приватным: каждое уведомление молча не дойдёт.
        logger.error(f"Уведомления о заказах на сайте не будут доставляться: {problem}")


class BlockedAddressError(OSError):
    """Имя сервиса доставки разрешилось в адрес, куда запросы из сервера не ходят."""


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    # is_global считает групповые адреса (224.0.0.0/4) глобальными.
    return ip.is_global and not ip.is_multicast


class PublicOnlyResolver(AbstractResolver):
    """Резолвер, который не отдаёт соединению ни одного непубличного адреса.

    Адрес доставки пишет клиент, а запрос уходит изнутри сети сервера. Проверка
    имени в модели не спасает от имени, которое разрешается во внутренний адрес
    (или начинает разрешаться после проверки), и от перенаправления сервиса:
    каждый переход разрешается здесь же, поэтому проверку проходят все.
    Смешанный ответ отвергается целиком, а не фильтруется: публичный адрес
    рядом с внутренним сам по себе признак подмены.
    """

    def __init__(self, inner: AbstractResolver) -> None:
        self._inner = inner

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[ResolveResult]:
        results = await self._inner.resolve(host, port, family)
        for result in results:
            if not _is_public(result["host"]):
                raise BlockedAddressError(f"{host} разрешается в непубличный адрес {result['host']}")
        return results

    async def close(self) -> None:
        await self._inner.close()


async def refuse_internal_ip(
    request: aiohttp.ClientRequest, handler: aiohttp.ClientHandlerType
) -> aiohttp.ClientResponse:
    """Промежуточный слой сессии: IP прямо в адресе, минуя резолвер.

    aiohttp не спрашивает резолвер, когда хост уже IP, поэтому перенаправление
    сервиса на такой адрес PublicOnlyResolver не увидел бы. Слой вызывается на
    каждом переходе, перенаправления включительно.
    """
    host = request.url.host or ""
    try:
        public = _is_public(host)
    except ValueError:
        public = True  # имя, а не IP: его проверит PublicOnlyResolver
    if not public:
        raise BlockedAddressError(f"адрес {host} непубличный")
    return await handler(request)


def _blocked_cause(exc: BaseException) -> BlockedAddressError | None:
    # aiohttp заворачивает ошибку резолвера в ClientConnectorDNSError.
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if isinstance(current, BlockedAddressError):
            return current
        seen.add(id(current))
        current = getattr(current, "os_error", None) or current.__cause__ or current.__context__
    return None


def _session() -> aiohttp.ClientSession:
    # Сессия на вызов, а не общая на модуль: общую пришлось бы привязать к
    # циклу событий, а отправок немного — по одной на устройство и заказ.
    connector = aiohttp.TCPConnector(resolver=PublicOnlyResolver(DefaultResolver()))
    return aiohttp.ClientSession(connector=connector, middlewares=(refuse_internal_ip,))


async def send(*, endpoint: str, p256dh: str, auth: str, payload: dict) -> PushResult:
    try:
        async with _session() as session:
            await webpush_async(
                subscription_info={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}},
                data=json.dumps(payload, ensure_ascii=False),
                vapid_private_key=settings.VAPID_PRIVATE_KEY.strip(),
                # Новый словарь на каждый вызов: pywebpush дописывает в claims `aud`
                # под конкретный сервис доставки, и общий словарь понёс бы адрес
                # первого сервиса (Google) в запрос ко второму (Apple).
                vapid_claims={"sub": settings.VAPID_SUBJECT},
                ttl=TTL_SECONDS,
                headers={"Urgency": "high"},
                timeout=_TIMEOUT_SECONDS,
                aiohttp_session=session,
            )
    except WebPushException as exc:
        status = exc.status_code
        if status in _GONE_STATUSES:
            return "gone"
        # Текст ответа сервиса целиком в лог не несём: он чужой и бывает длинным.
        logger.warning(f"Сервис доставки отклонил уведомление | status={status} error={str(exc)[:_LOG_ERROR_MAX]}")
        return "failed"
    except Exception as exc:
        blocked = _blocked_cause(exc)
        if blocked is not None:
            # Строку не удаляем: имя могло разрешиться так на время, а
            # «failed» ничего не ломает — подписка просто молчит.
            logger.warning(f"Адрес доставки ведёт во внутреннюю сеть, отправка отменена | {blocked}")
            return "failed"
        logger.warning(f"Сервис доставки недоступен | error={repr(exc)[:_LOG_ERROR_MAX]}")
        return "failed"
    return "ok"
