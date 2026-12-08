"""Push-уведомления через ntfy (https://ntfy.sh/<topic>).

Канал для редких событий, о которых нужно узнать сразу, а не при разборе логов
— сейчас это срабатывание защиты обработки изображений (NEC-471).

Отправка всегда fire-and-forget: ntfy.sh — сторонний сервис, и его недоступность
или тормоза не должны влиять на ответ пользователю. Ошибки только логируются:
уведомление — побочный эффект, а не часть контракта эндпоинта.

Топик — это и адрес, и весь «пароль» ntfy: кто его знает, тот читает и пишет.
Поэтому он задаётся через `NTFY_TOPIC` и меняется без правок кода.
"""
import asyncio
import base64

import httpx

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("clients.ntfy")

_TIMEOUT = httpx.Timeout(5.0)

# Задачи держим за ссылки: у asyncio на них только слабые ссылки, и без этого
# сборщик мусора может убить отправку на полпути.
_pending: set[asyncio.Task] = set()


async def _send(title: str, message: str, tags: str, priority: str) -> None:
    url = f"{settings.NTFY_BASE_URL.rstrip('/')}/{settings.NTFY_TOPIC}"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                url,
                content=message.encode("utf-8"),
                headers={
                    # Заголовки ntfy обязаны быть latin-1 (иначе httpx падает на
                    # кодировании), а заголовки нужны нам с кириллицей — поэтому
                    # ntfy принимает их в RFC 2047: =?UTF-8?B?<base64>?=.
                    "Title": _encode_header(title),
                    "Tags": tags,
                    "Priority": priority,
                },
            )
        if resp.status_code >= 400:
            logger.warning(f"ntfy отклонил уведомление | status={resp.status_code} "
                           f"body={resp.text[:200]}")
    except Exception as e:
        logger.warning(f"ntfy недоступен | err={e}")


def _encode_header(value: str) -> str:
    """RFC 2047 для не-ASCII заголовка (Title у ntfy — обычный HTTP-заголовок)."""
    if value.isascii():
        return value
    encoded = base64.b64encode(value.encode("utf-8")).decode("ascii")
    return f"=?UTF-8?B?{encoded}?="


def notify(title: str, message: str, *, tags: str = "warning",
           priority: str = "default") -> None:
    """Поставить уведомление в отправку и сразу вернуться.

    Вызывается из обработчика запроса, поэтому не async: ждать сторонний сервис
    в запросе нельзя. Вне работающего event loop (скрипты, тесты) — тихо ничего
    не делает, а не падает.
    """
    if not settings.NTFY_ENABLED:
        return
    if not settings.NTFY_TOPIC:
        logger.warning("ntfy: топик не задан, уведомление пропущено")
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.debug("ntfy: нет event loop, уведомление пропущено")
        return
    task = loop.create_task(_send(title, message, tags, priority))
    _pending.add(task)
    task.add_done_callback(_pending.discard)
