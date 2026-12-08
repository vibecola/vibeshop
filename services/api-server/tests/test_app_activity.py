"""Присутствие в приложении по запросам (services/app_activity).

Без Redis и без сети: проверяется, что устройство становится пингом один раз
в минуту, что в запись попадают только присланные свойства клиента, что веб
(без X-Device-Id) и предпросмотр лент (X-Audience-Ignore) в аудиторию не
попадают, а middleware доносит мобильный аккаунт — из зависимости auth или,
если у ручки её нет, сам по Bearer-токену.
"""
from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import Request
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services import app_activity

DEVICE = "11111111-1111-1111-1111-111111111111"


def _redis(first: bool = True, session: str | None = None) -> MagicMock:
    redis = MagicMock()
    redis.set_nx = AsyncMock(return_value=first)
    redis.get = AsyncMock(return_value=session)
    redis.xadd = AsyncMock(return_value="1-0")
    return redis


# --------------------------------------------------------------------------- #
# Разбор заголовка
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "raw,expected",
    [
        (DEVICE, DEVICE),
        (f"  {DEVICE} ", DEVICE),
        ("7f3a1c9e", "7f3a1c9e"),
        (None, None),
        ("", None),
        ("short", None),
        ("x" * 65, None),
        ("с-кириллицей-1234", None),
        ("has space 1234", None),
    ],
)
def test_normalize_device_id(raw, expected):
    assert app_activity.normalize_device_id(raw) == expected


def test_fields_carry_only_what_the_client_sent():
    fields = app_activity.build_fields(
        device_id=DEVICE,
        account_id=None,
        meta={"platform": "android", "app_version": "2.6.64"},
        now=1_700_000_000.5,
    )
    assert fields == {
        "device_id": DEVICE,
        "ts": "1700000000500",
        "platform": "android",
        "app_version": "2.6.64",
    }
    # Все значения — строки: так требует Redis Streams.
    assert all(isinstance(v, str) for v in fields.values())


def test_fields_with_account_and_load_test():
    fields = app_activity.build_fields(
        device_id=DEVICE,
        account_id=42,
        meta={"city_id": "7", "is_load_test": "k6-run-3"},
        now=1_700_000_000,
    )
    assert fields["account_id"] == "42"
    assert fields["city_id"] == "7"
    assert fields["is_load_test"] == "k6-run-3"
    assert "platform" not in fields


# --------------------------------------------------------------------------- #
# Дедупликация по минуте
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_first_touch_in_a_minute_publishes():
    redis = _redis(first=True)

    published = await app_activity.touch(
        redis, device_id=DEVICE, account_id=7, meta={"platform": "ios"}, now=1_700_000_000,
    )

    assert published is True
    key = redis.set_nx.await_args.args[0]
    assert key == f"audience:seen:{DEVICE}:{1_700_000_000 // 60}"
    stream, fields = redis.xadd.await_args.args[:2]
    assert stream == app_activity.STREAM
    assert fields["device_id"] == DEVICE
    assert fields["account_id"] == "7"
    assert fields["platform"] == "ios"


@pytest.mark.asyncio
async def test_repeat_in_the_same_minute_is_not_published():
    redis = _redis(first=False)

    published = await app_activity.touch(
        redis, device_id=DEVICE, account_id=None, meta={}, now=1_700_000_000,
    )

    assert published is False
    redis.xadd.assert_not_awaited()


def test_minute_bucket_changes_once_a_minute():
    start = 1_700_000_040  # кратно 60: начало минуты
    assert app_activity.minute_bucket(start) == app_activity.minute_bucket(start + 59.9)
    assert app_activity.minute_bucket(start + 60) == app_activity.minute_bucket(start) + 1


@pytest.mark.asyncio
async def test_schedule_touch_runs_in_background_and_swallows_errors():
    redis = _redis(first=True)
    redis.xadd = AsyncMock(side_effect=RuntimeError("redis упал"))

    app_activity.schedule_touch(redis, device_id=DEVICE, account_id=None, meta={})
    # Задача держится в модуле, пока не выполнится, и исключение не выходит
    # наружу: присутствие не стоит того, чтобы ломать запрос.
    await asyncio.gather(*app_activity._tasks, return_exceptions=True)

    redis.xadd.assert_awaited_once()
    assert not app_activity._tasks


# --------------------------------------------------------------------------- #
# Middleware: кто становится пингом, а кто нет
# --------------------------------------------------------------------------- #


async def _wait_background():
    if app_activity._tasks:
        await asyncio.gather(*app_activity._tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_request_with_device_header_becomes_a_ping():
    redis = _redis(first=True)
    app.state.redis = redis
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await client.get(
            "/api/health",
            headers={"X-Device-Id": DEVICE, "X-Platform": "android", "X-App-Version": "2.7.0"},
        )
    await _wait_background()

    redis.xadd.assert_awaited_once()
    stream, fields = redis.xadd.await_args.args[:2]
    assert stream == "analytics:app_activity"
    assert fields["device_id"] == DEVICE
    assert fields["platform"] == "android"
    assert fields["app_version"] == "2.7.0"
    assert "account_id" not in fields


@pytest.mark.asyncio
async def test_web_request_without_device_header_is_not_counted():
    redis = _redis(first=True)
    app.state.redis = redis
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await client.get("/api/health", headers={"X-Platform": "web"})
    await _wait_background()

    redis.set_nx.assert_not_awaited()
    redis.xadd.assert_not_awaited()


@pytest.mark.asyncio
async def test_feed_preview_marker_is_not_counted():
    redis = _redis(first=True)
    app.state.redis = redis
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await client.get(
            "/api/health",
            headers={"X-Device-Id": DEVICE, app_activity.IGNORE_HEADER: "1"},
        )
    await _wait_background()

    redis.xadd.assert_not_awaited()


@pytest.mark.asyncio
async def test_account_remembered_by_auth_dependency_reaches_the_ping():
    """`request.state` — общий словарь scope, он виден middleware после обработчика."""
    redis = _redis(first=True)
    app.state.redis = redis

    async def _endpoint(request: Request):
        app_activity.remember_account(request, 42)
        return {"ok": True}

    # В начало списка: публичные маршруты с параметром в пути перехватили бы
    # незнакомый адрес раньше, чем до него дошла бы очередь.
    route = APIRoute("/__test_presence_account", _endpoint, methods=["GET"])
    app.router.routes.insert(0, route)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.get("/__test_presence_account", headers={"X-Device-Id": DEVICE})
        await _wait_background()
    finally:
        app.router.routes.remove(route)

    fields = redis.xadd.await_args.args[1]
    assert fields["account_id"] == "42"
    # Зависимость уже ответила — второй раз токен в Redis не ищут.
    redis.get.assert_not_awaited()


async def _health_with_bearer(redis: MagicMock, token: str = "tok-123") -> None:
    """Запрос приложения в ручку без мобильной auth-зависимости."""
    app.state.redis = redis
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await client.get(
            "/api/health",
            headers={"X-Device-Id": DEVICE, "Authorization": f"Bearer {token}"},
        )
    await _wait_background()


@pytest.mark.asyncio
async def test_bearer_is_resolved_where_the_endpoint_has_no_auth_dependency():
    """Карточка товара, статья, ключ поиска токен не читают — а человек вошёл."""
    redis = _redis(first=True, session=json.dumps({"oauth_account_id": 77, "provider": "vk"}))
    await _health_with_bearer(redis)

    redis.get.assert_awaited_once_with("session:mobile:tok-123")
    assert redis.xadd.await_args.args[1]["account_id"] == "77"


@pytest.mark.asyncio
async def test_expired_bearer_is_anonymous():
    redis = _redis(first=True, session=None)
    await _health_with_bearer(redis)

    redis.xadd.assert_awaited_once()
    assert "account_id" not in redis.xadd.await_args.args[1]


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", ["не json", "[1, 2]", '{"oauth_account_id": "77"}', '{"oauth_account_id": true}'])
async def test_unreadable_session_does_not_lose_the_ping(raw):
    redis = _redis(first=True, session=raw)
    await _health_with_bearer(redis)

    redis.xadd.assert_awaited_once()
    assert "account_id" not in redis.xadd.await_args.args[1]


@pytest.mark.asyncio
async def test_bearer_is_looked_up_only_for_the_first_request_of_a_minute():
    redis = _redis(first=False, session=json.dumps({"oauth_account_id": 77}))
    await _health_with_bearer(redis)

    redis.get.assert_not_awaited()
    redis.xadd.assert_not_awaited()


@pytest.mark.asyncio
async def test_meta_factory_runs_only_for_the_first_request_of_a_minute():
    """Разбор заголовков (и его WARNING на незнакомую платформу) — раз в минуту."""
    calls = []

    def factory():
        calls.append(1)
        return {"platform": "android"}

    first = _redis(first=True)
    await app_activity.touch(first, device_id=DEVICE, account_id=None, meta=factory, now=1_700_000_000)
    assert calls == [1]
    assert first.xadd.await_args.args[1]["platform"] == "android"

    repeat = _redis(first=False)
    await app_activity.touch(repeat, device_id=DEVICE, account_id=None, meta=factory, now=1_700_000_010)
    assert calls == [1]
