"""Клиент web push и выпуск VAPID-ключей (NEC-456)."""

import base64
import json
import socket
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
import yarl
from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid
from pywebpush import WebPushException

from app.clients import webpush
from app.config import settings
from scripts.gen_vapid_keys import generate


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def test_generated_keys_are_a_pair_pywebpush_accepts():
    private_key, public_key = generate()

    assert len(_b64decode(private_key)) == 32
    assert len(_b64decode(public_key)) == 65
    # Тот же разбор, которым pywebpush читает строку ключа при отправке.
    vapid = Vapid.from_string(private_key)
    derived = vapid.public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    assert derived == _b64decode(public_key)


def test_push_enabled_needs_both_keys(monkeypatch):
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", "private")
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", "")
    assert settings.push_enabled is False
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", "public")
    assert settings.push_enabled is True


@pytest.fixture(autouse=True)
def _vapid(monkeypatch):
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", "private")
    monkeypatch.setattr(settings, "VAPID_SUBJECT", "https://erablaga.ru")


async def _send():
    return await webpush.send(
        endpoint="https://push.example/abc",
        p256dh="p",
        auth="a",
        payload={"title": "Новый заказ №1"},
    )


def _rejected(status: int) -> WebPushException:
    response = MagicMock(spec=["status"])
    response.status = status
    return WebPushException("rejected", response=response)


@pytest.mark.asyncio
async def test_send_ok_passes_ttl_urgency_and_payload():
    with patch("app.clients.webpush.webpush_async", new=AsyncMock()) as push:
        assert await _send() == "ok"

    kwargs = push.await_args.kwargs
    assert kwargs["subscription_info"] == {"endpoint": "https://push.example/abc", "keys": {"p256dh": "p", "auth": "a"}}
    assert kwargs["ttl"] == 86_400
    assert kwargs["headers"] == {"Urgency": "high"}
    assert kwargs["vapid_private_key"] == "private"
    assert kwargs["vapid_claims"] == {"sub": "https://erablaga.ru"}
    assert json.loads(kwargs["data"]) == {"title": "Новый заказ №1"}
    # Своя сессия, а не сессия pywebpush по умолчанию: только в ней резолвер,
    # не пускающий запрос во внутреннюю сеть.
    assert isinstance(kwargs["aiohttp_session"], aiohttp.ClientSession)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [404, 410])
async def test_send_reports_dead_subscription(status):
    with patch("app.clients.webpush.webpush_async", new=AsyncMock(side_effect=_rejected(status))):
        assert await _send() == "gone"


@pytest.mark.asyncio
async def test_send_reports_temporary_failure_on_server_error():
    with patch("app.clients.webpush.webpush_async", new=AsyncMock(side_effect=_rejected(500))):
        assert await _send() == "failed"


@pytest.mark.asyncio
async def test_send_reports_temporary_failure_on_network_error():
    with patch("app.clients.webpush.webpush_async", new=AsyncMock(side_effect=OSError("timeout"))):
        assert await _send() == "failed"


@pytest.mark.asyncio
async def test_send_gives_each_call_its_own_claims():
    with patch("app.clients.webpush.webpush_async", new=AsyncMock()) as push:
        await _send()
        await _send()

    first, second = (call.kwargs["vapid_claims"] for call in push.await_args_list)
    assert first is not second


@pytest.mark.asyncio
async def test_send_strips_private_key(monkeypatch):
    # Ключ из файла секрета приходит с переводом строки.
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", "  private\r\n")
    with patch("app.clients.webpush.webpush_async", new=AsyncMock()) as push:
        await _send()
    assert push.await_args.kwargs["vapid_private_key"] == "private"


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [_rejected(400), OSError()])
async def test_send_log_does_not_carry_whole_response(error):
    # Логгер `app` не передаёт записи корню, поэтому caplog их не видит —
    # проверяем сам вызов.
    error.args = ("x" * 1000,)
    if isinstance(error, WebPushException):
        error.message = "x" * 1000
    with (
        patch("app.clients.webpush.webpush_async", new=AsyncMock(side_effect=error)),
        patch.object(webpush, "logger") as logger,
    ):
        assert await _send() == "failed"
    message = logger.warning.call_args.args[0]
    assert "x" * 201 not in message
    if isinstance(error, WebPushException):
        assert "status=400" in message


# --- доставка только на публичные адреса ------------------------------------


class _FakeResolver(aiohttp.abc.AbstractResolver):
    def __init__(self, *addresses: str):
        self.addresses = addresses
        self.closed = False

    async def resolve(self, host, port=0, family=socket.AF_INET):
        return [
            {
                "hostname": host,
                "host": address,
                "port": port,
                "family": socket.AF_INET6 if ":" in address else socket.AF_INET,
                "proto": 0,
                "flags": 0,
            }
            for address in self.addresses
        ]

    async def close(self):
        self.closed = True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "address",
    [
        "10.0.0.1",
        "127.0.0.1",
        "169.254.169.254",
        "100.64.0.1",
        "172.18.0.5",
        "0.0.0.0",
        "224.0.0.1",
        "ff02::1",
        "240.0.0.1",
        "::1",
        "fd00::1",
        "fe80::1",
        "::ffff:127.0.0.1",
    ],
)
async def test_resolver_refuses_internal_address(address):
    resolver = webpush.PublicOnlyResolver(_FakeResolver(address))
    with pytest.raises(OSError):
        await resolver.resolve("push.example", 443)


@pytest.mark.asyncio
async def test_resolver_refuses_answer_mixing_public_and_internal():
    resolver = webpush.PublicOnlyResolver(_FakeResolver("142.250.74.10", "10.0.0.1"))
    with pytest.raises(OSError):
        await resolver.resolve("push.example", 443)


@pytest.mark.asyncio
async def test_resolver_passes_public_addresses():
    resolver = webpush.PublicOnlyResolver(_FakeResolver("142.250.74.10", "2a00:1450:4010:c05::5f"))
    result = await resolver.resolve("fcm.googleapis.com", 443)
    assert [item["host"] for item in result] == ["142.250.74.10", "2a00:1450:4010:c05::5f"]


@pytest.mark.asyncio
async def test_resolver_close_releases_inner():
    inner = _FakeResolver("142.250.74.10")
    await webpush.PublicOnlyResolver(inner).close()
    assert inner.closed is True


@pytest.mark.asyncio
async def test_send_to_name_resolving_inside_network_fails_without_connecting(monkeypatch):
    # Весь путь без подмены pywebpush: имя разрешилось во внутренний адрес,
    # соединение не открывается, строка подписки остаётся («failed», не «gone»).
    private_key, _ = generate()
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", private_key)
    monkeypatch.setattr(webpush, "DefaultResolver", lambda: _FakeResolver("169.254.169.254"))
    _, subscriber_key = generate()
    with (
        patch("aiohttp.TCPConnector._wrap_create_connection", new=AsyncMock()) as connect,
        patch.object(webpush, "logger") as logger,
    ):
        result = await webpush.send(
            endpoint="https://push.example/abc",
            p256dh=subscriber_key,
            auth=base64.urlsafe_b64encode(b"0123456789abcdef").rstrip(b"=").decode(),
            payload={"title": "Новый заказ №1"},
        )
    assert result == "failed"
    connect.assert_not_awaited()
    assert "169.254.169.254" in logger.warning.call_args.args[0]



# --- проверка пары ключей на старте ------------------------------------------


def test_check_vapid_keys_accepts_generated_pair(monkeypatch):
    private_key, public_key = generate()
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", private_key + "\n")
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", public_key + "\n")
    assert webpush.check_vapid_keys() is None


def test_check_vapid_keys_reports_mismatched_pair(monkeypatch):
    private_key, _ = generate()
    _, other_public_key = generate()
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", private_key)
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", other_public_key)
    assert "не соответствует" in webpush.check_vapid_keys()


@pytest.mark.parametrize("private_key", ["garbage", "!!!"])
def test_check_vapid_keys_reports_unreadable_private_key(monkeypatch, private_key):
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", private_key)
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", generate()[1])
    assert "не читается" in webpush.check_vapid_keys()


def test_check_vapid_keys_reports_unreadable_public_key(monkeypatch):
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", generate()[0])
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", "!!!")
    assert "не соответствует" in webpush.check_vapid_keys()


def test_check_vapid_keys_silent_while_channel_is_off(monkeypatch):
    # Выключенный канал — не ошибка ключей: о нём предупреждает отдельная строка.
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", "")
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", "")
    assert webpush.check_vapid_keys() is None


def test_log_push_channel_state_warns_when_off(monkeypatch):
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", "")
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", "")
    with patch.object(webpush, "logger") as logger:
        webpush.log_channel_state()
    logger.warning.assert_called_once()
    assert "VAPID" in logger.warning.call_args.args[0]
    logger.error.assert_not_called()


def test_log_push_channel_state_errors_on_bad_pair(monkeypatch):
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", generate()[0])
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", generate()[1])
    with patch.object(webpush, "logger") as logger:
        webpush.log_channel_state()
    logger.error.assert_called_once()
    logger.warning.assert_not_called()


def test_log_push_channel_state_quiet_on_good_pair(monkeypatch):
    private_key, public_key = generate()
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", private_key)
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", public_key)
    with patch.object(webpush, "logger") as logger:
        webpush.log_channel_state()
    logger.error.assert_not_called()
    logger.warning.assert_not_called()


# aiohttp не спрашивает резолвер, если в адресе IP: такой адрес (строка,
# записанная до проверки в модели, или перенаправление сервиса) проверяет
# промежуточный слой сессии, который aiohttp вызывает на каждом переходе.


def _request(url: str) -> MagicMock:
    request = MagicMock()
    request.url = yarl.URL(url)
    return request


@pytest.mark.asyncio
@pytest.mark.parametrize("url", ["https://169.254.169.254/latest", "http://10.0.0.1/", "https://[::1]/x"])
async def test_ip_guard_refuses_internal_literal(url):
    handler = AsyncMock()
    with pytest.raises(webpush.BlockedAddressError):
        await webpush.refuse_internal_ip(_request(url), handler)
    handler.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("url", ["https://142.250.74.10/x", "https://fcm.googleapis.com/fcm/send/abc"])
async def test_ip_guard_passes_public_literal_and_names(url):
    handler = AsyncMock(return_value="response")
    assert await webpush.refuse_internal_ip(_request(url), handler) == "response"


@pytest.mark.asyncio
async def test_send_to_internal_ip_literal_fails_without_connecting(monkeypatch):
    private_key, subscriber_key = generate()
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", private_key)
    with (
        patch("aiohttp.TCPConnector._wrap_create_connection", new=AsyncMock()) as connect,
        patch.object(webpush, "logger") as logger,
    ):
        result = await webpush.send(
            endpoint="https://169.254.169.254/latest/meta-data",
            p256dh=subscriber_key,
            auth=base64.urlsafe_b64encode(b"0123456789abcdef").rstrip(b"=").decode(),
            payload={"title": "Новый заказ №1"},
        )
    assert result == "failed"
    connect.assert_not_awaited()
    assert "169.254.169.254" in logger.warning.call_args.args[0]
