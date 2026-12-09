"""Повтор неудавшегося подключения к серверу поставщика.

Сервер Transistor (`213.87.50.98`) не принимает примерно половину TCP-подключений:
замерено 6 из 12 на 443 и 5 из 12 на 80, соседние сайты при этом 12 из 12.
Синхронизация — это вход и шесть файлов, семь подключений подряд, и без повтора
все семь проходят примерно раз из ста двадцати восьми.
"""

from unittest.mock import AsyncMock

import httpcore
import httpx
import pytest

from catalog_importer.services import feed_fetcher, http_connect, transistor_auth
from catalog_importer.workers import image_download

pytestmark = pytest.mark.asyncio

# Литеральный публичный IP: проходит SSRF-гард без DNS.
_PUBLIC = "http://93.184.216.34"


class _DroppingBackend(httpcore.AsyncNetworkBackend):
    """Сервер, который не отвечает на SYN: ни одно подключение не встаёт."""

    def __init__(self) -> None:
        self.attempts = 0
        self.delays: list[float] = []

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.attempts += 1
        raise httpcore.ConnectTimeout("SYN без ответа")

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise NotImplementedError

    async def sleep(self, seconds: float) -> None:
        self.delays.append(seconds)


async def test_a_dropped_connection_is_retried_before_giving_up():
    transport = http_connect.transport()
    backend = _DroppingBackend()
    # Сетевой бэкенд httpx наружу не выставляет; подменяем его, чтобы считать
    # попытки подключения, не трогая сеть.
    transport._pool._network_backend = backend

    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(httpx.ConnectTimeout):
            await client.get(f"{_PUBLIC}/feed.xml")

    assert backend.attempts == http_connect.CONNECT_RETRIES + 1


async def test_connect_is_capped_separately_from_the_download():
    """Потерянное подключение не должно ждать весь таймаут скачивания.

    Фид на 112 МБ законно качается минутами, а SYN без ответа на Linux висел бы
    те же две минуты — и так на каждой из повторных попыток.
    """
    timeout = http_connect.request_timeout(120)

    assert timeout.connect == http_connect.CONNECT_TIMEOUT_S
    assert timeout.read == 120


def _recording_factory(handler):
    calls: list[dict] = []

    def factory(**kwargs):
        calls.append(kwargs)
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), **kwargs)

    factory.calls = calls
    return factory


async def test_feed_download_uses_the_retrying_client(tmp_path, monkeypatch):
    seen: list[dict] = []

    def handler(request):
        seen.append(request.extensions["timeout"])
        return httpx.Response(200, content=b"<yml_catalog/>")

    factory = _recording_factory(handler)
    monkeypatch.setattr(feed_fetcher.http_connect, "new_client", factory)

    await feed_fetcher.fetch_feed(
        f"{_PUBLIC}/feed.yml", dest_path=tmp_path / "feed.yml", max_mb=10, timeout_s=120
    )

    assert factory.calls, "качалка без переданного клиента обязана брать клиент с повтором"
    assert seen[0]["connect"] == http_connect.CONNECT_TIMEOUT_S
    assert seen[0]["read"] == 120


async def test_dealer_login_uses_the_retrying_client(monkeypatch):
    seen: list[dict] = []

    def handler(request):
        seen.append(request.extensions["timeout"])
        return httpx.Response(302, headers={"Set-Cookie": "authToken=tok; Path=/", "Location": "/"})

    factory = _recording_factory(handler)
    monkeypatch.setattr(transistor_auth.http_connect, "new_client", factory)
    redis = AsyncMock()
    redis.get.return_value = None
    redis.set.return_value = True

    header = await transistor_auth.cookie_for_url(
        redis,
        "https://assets.transistor.ru/catalog/v3/sites/products.xml",
        login="dealer@example.com",
        password="s3cret",
    )

    assert header == "authToken=tok"
    assert factory.calls and factory.calls[0].get("follow_redirects") is True
    assert seen[0]["connect"] == http_connect.CONNECT_TIMEOUT_S


async def test_image_download_caps_the_connect_separately():
    seen: list[dict] = []

    def handler(request):
        seen.append(request.extensions["timeout"])
        return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=b"jpeg")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await image_download.download_image(
            client, f"{_PUBLIC}/photo.jpg", timeout_s=60, max_bytes=1024
        )

    assert seen[0]["connect"] == http_connect.CONNECT_TIMEOUT_S
    assert seen[0]["read"] == 60
