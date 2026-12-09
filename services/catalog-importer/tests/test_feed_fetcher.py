import hashlib

import httpx
import pytest

from catalog_importer.services.feed_fetcher import (
    FeedBlocked,
    FeedFetchFailed,
    FeedFetchRetriable,
    FeedTooLarge,
    fetch_feed,
)

pytestmark = pytest.mark.asyncio

# Литеральный публичный IP — проходит SSRF-гард без DNS, MockTransport перехватывает.
_PUBLIC_URL = "http://8.8.8.8/feed.yml"


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_fetch_writes_file_and_returns_hash(tmp_path):
    body = b"<?xml version='1.0'?><yml_catalog></yml_catalog>"

    def handler(request):
        return httpx.Response(200, content=body, headers={"content-type": "application/xml"})

    dest = tmp_path / "feed.yml"
    async with _client(handler) as client:
        result = await fetch_feed(
            _PUBLIC_URL, dest_path=dest, max_mb=10, timeout_s=5, client=client
        )

    assert result.path == dest
    assert dest.read_bytes() == body
    assert result.sha256 == hashlib.sha256(body).hexdigest()
    assert result.content_type == "application/xml"


async def test_fetch_rejects_oversize(tmp_path):
    body = b"x" * (2 * 1024 * 1024)

    def handler(request):
        return httpx.Response(200, content=body)

    dest = tmp_path / "feed.yml"
    async with _client(handler) as client:
        with pytest.raises(FeedTooLarge):
            await fetch_feed(_PUBLIC_URL, dest_path=dest, max_mb=1, timeout_s=5, client=client)
    assert not dest.exists()


async def test_fetch_blocks_private_host(tmp_path):
    with pytest.raises(FeedBlocked):
        await fetch_feed(
            "http://127.0.0.1/feed.yml",
            dest_path=tmp_path / "feed.yml",
            max_mb=10,
            timeout_s=5,
        )


async def test_fetch_blocks_non_http_scheme(tmp_path):
    with pytest.raises(FeedBlocked):
        await fetch_feed(
            "ftp://8.8.8.8/feed.yml",
            dest_path=tmp_path / "feed.yml",
            max_mb=10,
            timeout_s=5,
        )


async def test_fetch_5xx_raises_retriable(tmp_path):
    def handler(request):
        return httpx.Response(503)

    dest = tmp_path / "feed.yml"
    async with _client(handler) as client:
        with pytest.raises(FeedFetchRetriable):
            await fetch_feed(_PUBLIC_URL, dest_path=dest, max_mb=10, timeout_s=5, client=client)
    assert not dest.exists()


async def test_fetch_4xx_raises_business(tmp_path):
    def handler(request):
        return httpx.Response(404)

    dest = tmp_path / "feed.yml"
    async with _client(handler) as client:
        with pytest.raises(FeedFetchFailed):
            await fetch_feed(_PUBLIC_URL, dest_path=dest, max_mb=10, timeout_s=5, client=client)
    assert not dest.exists()


async def test_fetch_transport_error_raises_retriable(tmp_path):
    def handler(request):
        raise httpx.ConnectError("boom")

    dest = tmp_path / "feed.yml"
    async with _client(handler) as client:
        with pytest.raises(FeedFetchRetriable):
            await fetch_feed(_PUBLIC_URL, dest_path=dest, max_mb=10, timeout_s=5, client=client)


async def test_fetch_blocks_redirect_to_private_host(tmp_path):
    """Публичный хост не должен уводить фетчер во внутреннюю сеть одним 302."""
    def handler(request):
        if request.url.host == "8.8.8.8":
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})
        return httpx.Response(200, content=b"secret")

    dest = tmp_path / "feed.yml"
    async with _client(handler) as client:
        with pytest.raises(FeedBlocked):
            await fetch_feed(_PUBLIC_URL, dest_path=dest, max_mb=10, timeout_s=5, client=client)
    assert not dest.exists()


async def test_fetch_follows_redirect_to_public_host(tmp_path):
    def handler(request):
        if request.url.host == "8.8.8.8":
            return httpx.Response(302, headers={"location": "http://1.1.1.1/other.yml"})
        return httpx.Response(200, content=b"<yml_catalog/>")

    dest = tmp_path / "feed.yml"
    async with _client(handler) as client:
        result = await fetch_feed(
            _PUBLIC_URL, dest_path=dest, max_mb=10, timeout_s=5, client=client
        )
    assert dest.read_bytes() == b"<yml_catalog/>"
    assert result.sha256


async def test_fetch_stops_on_redirect_loop(tmp_path):
    def handler(request):
        return httpx.Response(302, headers={"location": "http://8.8.8.8/feed.yml"})

    dest = tmp_path / "feed.yml"
    async with _client(handler) as client:
        with pytest.raises(FeedFetchFailed):
            await fetch_feed(_PUBLIC_URL, dest_path=dest, max_mb=10, timeout_s=5, client=client)


async def test_fetch_pins_resolved_ip_and_keeps_host_header(tmp_path, monkeypatch):
    """Подключаемся к проверенному адресу, имя остаётся в Host и SNI."""
    import socket as socket_module

    monkeypatch.setattr(
        "catalog_importer.services.feed_fetcher.socket.getaddrinfo",
        lambda host, port: [(socket_module.AF_INET, None, None, "", ("8.8.8.8", 0))],
    )

    seen = {}

    def handler(request):
        seen["host_in_url"] = request.url.host
        seen["host_header"] = request.headers.get("host")
        seen["sni"] = request.extensions.get("sni_hostname")
        return httpx.Response(200, content=b"ok")

    dest = tmp_path / "feed.yml"
    async with _client(handler) as client:
        await fetch_feed(
            "http://feed.example.com/feed.yml",
            dest_path=dest,
            max_mb=10,
            timeout_s=5,
            client=client,
        )

    assert seen["host_in_url"] == "8.8.8.8"
    assert seen["host_header"] == "feed.example.com"
    assert seen["sni"] == "feed.example.com"


# --- Только начало файла (NEC-545) -----------------------------------------
#
# Формат виден в первой строке, а фид бывает на полсотни мегабайт. Проба
# сначала спрашивает «что это», и тянуть ради ответа весь файл незачем: за
# ответом сидит человек, а незнакомый формат мы всё равно разбирать не станем.


async def test_head_only_stops_early(tmp_path):
    body = b"<yml_catalog>" + b"x" * 500_000

    def handler(request):
        return httpx.Response(200, content=body)

    dest = tmp_path / "head.yml"
    async with _client(handler) as client:
        await fetch_feed(
            _PUBLIC_URL,
            dest_path=dest,
            max_mb=10,
            timeout_s=5,
            client=client,
            head_bytes=64,
        )

    assert dest.read_bytes().startswith(b"<yml_catalog>")
    assert dest.stat().st_size <= 64


async def test_head_only_ignores_the_size_limit(tmp_path):
    """Фид больше лимита читается началом без отказа: мы его и не берём целиком."""
    body = b"<yml_catalog>" + b"x" * (2 * 1024 * 1024)

    def handler(request):
        return httpx.Response(200, content=body)

    dest = tmp_path / "head.yml"
    async with _client(handler) as client:
        result = await fetch_feed(
            _PUBLIC_URL,
            dest_path=dest,
            max_mb=1,
            timeout_s=5,
            client=client,
            head_bytes=128,
        )

    assert result.path == dest


async def test_a_short_file_is_read_whole(tmp_path):
    body = b"<yml_catalog/>"

    def handler(request):
        return httpx.Response(200, content=body)

    dest = tmp_path / "head.yml"
    async with _client(handler) as client:
        await fetch_feed(
            _PUBLIC_URL, dest_path=dest, max_mb=10, timeout_s=5, client=client, head_bytes=4096
        )

    assert dest.read_bytes() == body


# ── Куки сессии (выгрузки за авторизацией) ────────────────────────────────


async def test_fetch_sends_the_session_cookie(tmp_path):
    seen: dict = {}

    def handler(request):
        seen["cookie"] = request.headers.get("cookie")
        seen["host"] = request.headers.get("host")
        return httpx.Response(200, content=b"<data><product/></data>")

    async with _client(handler) as client:
        await fetch_feed(
            _PUBLIC_URL,
            dest_path=tmp_path / "feed.xml",
            max_mb=10,
            timeout_s=5,
            client=client,
            cookie="authToken=tok-42; PHPSESSID=abc",
        )

    assert seen["cookie"] == "authToken=tok-42; PHPSESSID=abc"
    # Заголовок Host качалка ставит сама (пиннинг на IP) — кука не должна его сбить
    assert seen["host"] == "8.8.8.8"


async def test_fetch_without_a_cookie_sends_no_cookie_header(tmp_path):
    seen: dict = {}

    def handler(request):
        seen["cookie"] = request.headers.get("cookie")
        return httpx.Response(200, content=b"<yml_catalog/>")

    async with _client(handler) as client:
        await fetch_feed(
            _PUBLIC_URL, dest_path=tmp_path / "feed.yml", max_mb=10, timeout_s=5, client=client
        )

    assert seen["cookie"] is None
