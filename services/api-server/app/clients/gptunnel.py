"""AI-клиент (генерация изображений и текстовый чат) через `services/integrations`.

Сетевой обмен, ключи провайдера и allowlist моделей вынесены в `services/integrations`.
Здесь остаются типы ошибок (`GptunnelError`, `GptunnelPollTimeout`), классификация
ответа поллинга и цикл ожидания `wait_for_media`.
"""
from __future__ import annotations

import asyncio
import time

import httpx

from app.clients import integrations
from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("clients.gptunnel")

_FAILED_STATUSES = {
    "error",
    "failed",
    "fail",
    "canceled",
    "cancelled",
    "rejected",
    "moderation",
}

_TRANSIENT_PROVIDER_CODES = {6}

_ALLOWED_IMAGE_CONTENT_TYPES = {
    "image/png",
    "image/jpeg",
    "image/jpg",
    "image/webp",
}


class GptunnelError(Exception):
    def __init__(
        self,
        message: str,
        *,
        transient: bool = False,
        auth: bool = False,
        definite: bool = False,
        not_configured: bool = False,
    ) -> None:
        super().__init__(message)
        self.transient = transient
        self.definite = definite
        self.auth = auth
        self.not_configured = not_configured


class GptunnelPollTimeout(GptunnelError):
    def __init__(self, message: str, *, task_id: str | None = None) -> None:
        super().__init__(message)
        self.task_id = task_id


_CAUSE_DEPTH = 4


def describe_error(e: BaseException) -> str:
    parts: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = e
    while current is not None and id(current) not in seen and len(parts) < _CAUSE_DEPTH:
        seen.add(id(current))
        text = str(current).strip()
        part = f"{type(current).__name__}: {text}" if text else type(current).__name__
        if not parts or parts[-1] != part:
            parts.append(part)
        current = current.__cause__ or current.__context__
    return " ← ".join(parts)


def _raise_from_response(resp: httpx.Response, fallback: str) -> None:
    try:
        body = resp.json()
    except Exception:
        body = {}
    detail = str(body.get("detail") or f"{fallback} ({resp.status_code})")
    raise GptunnelError(
        detail,
        transient=bool(body.get("transient", False)),
        auth=bool(body.get("auth", False)),
        definite=bool(body.get("definite", False)),
        not_configured=bool(body.get("not_configured", False)),
    )


async def get_balance() -> dict:
    try:
        response = await integrations.request(
            "GET",
            "/internal/v1/ai/balance",
            timeout=settings.GPTUNNEL_REQUEST_TIMEOUT_SECONDS + 10.0,
        )
    except httpx.TimeoutException as e:
        raise GptunnelError(f"AI-сервис не ответил вовремя на /balance: {describe_error(e)}") from e
    except httpx.HTTPError as e:
        raise GptunnelError(f"Сетевая ошибка AI-сервиса /balance: {describe_error(e)}") from e

    if response.status_code >= 400:
        _raise_from_response(response, "AI /balance ошибка")
    return response.json()


async def create_media_task(
    *,
    model: str,
    prompt: str,
    images: list[str] | None = None,
    **extra,
) -> str:
    payload: dict = {"model": model, "prompt": prompt, **extra}
    if images:
        payload["images"] = images

    timeout = httpx.Timeout(
        settings.GPTUNNEL_REQUEST_TIMEOUT_SECONDS,
        read=settings.GPTUNNEL_CREATE_READ_TIMEOUT_SECONDS + 10.0,
    )
    try:
        response = await integrations.request(
            "POST",
            "/internal/v1/ai/media/create",
            json=payload,
            timeout=timeout,
        )
    except (httpx.ConnectTimeout, httpx.ConnectError) as e:
        raise GptunnelError(
            f"Сетевая ошибка AI-сервиса /media/create: {describe_error(e)}",
            transient=True,
        ) from e
    except httpx.TimeoutException as e:
        raise GptunnelError(
            f"AI-сервис не ответил вовремя на /media/create: {describe_error(e)}"
        ) from e
    except httpx.HTTPError as e:
        raise GptunnelError(
            f"Сетевая ошибка AI-сервиса /media/create: {describe_error(e)}"
        ) from e

    if response.status_code >= 400:
        _raise_from_response(response, "AI /media/create ошибка")

    data = response.json()
    task_id = data.get("id")
    if not task_id:
        raise GptunnelError(f"AI /media/create не вернул id: {data}")
    logger.info("AI media task created | id=%s model=%s", task_id, model)
    return task_id


async def get_media_result(task_id: str) -> dict:
    try:
        response = await integrations.request(
            "POST",
            "/internal/v1/ai/media/result",
            json={"task_id": task_id},
            timeout=settings.GPTUNNEL_REQUEST_TIMEOUT_SECONDS + 10.0,
        )
    except httpx.TimeoutException as e:
        raise GptunnelError(
            f"AI-сервис не ответил вовремя на /media/result: {describe_error(e)}",
            transient=True,
        ) from e
    except httpx.HTTPError as e:
        raise GptunnelError(
            f"Сетевая ошибка AI-сервиса /media/result: {describe_error(e)}",
            transient=True,
        ) from e

    if response.status_code >= 400:
        _raise_from_response(response, "AI /media/result ошибка")
    return response.json()


def classify_media_result(data: dict) -> tuple[str, str | None]:
    code = data.get("code")
    if code not in (0, None):
        raise GptunnelError(
            f"GPTunnel /media/result code={code}: {data}",
            transient=code in _TRANSIENT_PROVIDER_CODES,
        )

    url = data.get("url")
    if url:
        return "done", url

    status = str(data.get("status") or "").lower()
    if status in _FAILED_STATUSES:
        return "failed", None

    return "pending", None


async def wait_for_media(task_id: str) -> str:
    deadline = time.monotonic() + settings.GPTUNNEL_POLL_TIMEOUT_SECONDS
    interval = settings.GPTUNNEL_POLL_INTERVAL_SECONDS

    while True:
        try:
            data = await get_media_result(task_id)
        except GptunnelError as e:
            if not e.transient:
                raise
            if time.monotonic() >= deadline:
                raise GptunnelPollTimeout(
                    f"GPTunnel задача {task_id} не завершилась за "
                    f"{settings.GPTUNNEL_POLL_TIMEOUT_SECONDS}s "
                    f"(последняя ошибка опроса: {e})",
                    task_id=task_id,
                ) from e
            logger.warning(
                "GPTunnel poll blip | task=%s err=%s — продолжаем опрос", task_id, e
            )
            await asyncio.sleep(interval)
            continue

        outcome, url = classify_media_result(data)
        if outcome == "done":
            return url
        if outcome == "failed":
            raise GptunnelError(
                f"GPTunnel задача {task_id} завершилась с ошибкой: {data}"
            )

        if time.monotonic() >= deadline:
            raise GptunnelPollTimeout(
                f"GPTunnel задача {task_id} не завершилась за "
                f"{settings.GPTUNNEL_POLL_TIMEOUT_SECONDS}s",
                task_id=task_id,
            )

        await asyncio.sleep(interval)


async def download_media(url: str) -> tuple[bytes, str]:
    try:
        response = await integrations.request(
            "POST",
            "/internal/v1/ai/media/download",
            json={"url": url},
            timeout=settings.GPTUNNEL_REQUEST_TIMEOUT_SECONDS * 2 + 15.0,
        )
    except httpx.TimeoutException as e:
        raise GptunnelError(
            f"Таймаут при скачивании изображения: {describe_error(e)}"
        ) from e
    except httpx.HTTPError as e:
        raise GptunnelError(
            f"Сетевая ошибка при скачивании изображения: {describe_error(e)}"
        ) from e

    if response.status_code >= 400:
        _raise_from_response(response, "Скачивание изображения ошибка")

    content_type = response.headers.get("content-type", "image/jpeg").split(";")[0].strip()
    if content_type not in _ALLOWED_IMAGE_CONTENT_TYPES:
        content_type = "image/jpeg"
    return response.content, content_type


async def chat_completion(messages: list[dict]) -> str:
    try:
        response = await integrations.request(
            "POST",
            "/internal/v1/ai/chat",
            json={"messages": messages},
            timeout=settings.FREENEURO_REQUEST_TIMEOUT_SECONDS * 2 + 10.0,
        )
    except httpx.TimeoutException as e:
        raise GptunnelError(
            f"AI-сервис не ответил вовремя на /chat: {type(e).__name__}"
        ) from e
    except httpx.HTTPError as e:
        raise GptunnelError(
            f"Сетевая ошибка AI-сервиса /chat: {type(e).__name__}: {e}"
        ) from e

    if response.status_code >= 400:
        _raise_from_response(response, "AI /chat ошибка")

    try:
        data = response.json()
    except ValueError as e:
        raise GptunnelError(f"AI /chat ответил не JSON: {response.text[:300]}") from e

    content = data.get("content") if isinstance(data, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise GptunnelError(f"AI /chat вернул пустой ответ: {str(data)[:300]}")
    return content
