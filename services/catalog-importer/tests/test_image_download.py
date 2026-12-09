import hashlib
import ipaddress
from unittest.mock import AsyncMock

import httpx
import pytest

from catalog_importer.services.google_drive import GoogleDriveRetriable
from catalog_importer.workers.errors import RetriableError
from catalog_importer.workers.image_download import (
    download_google_drive_image,
    download_image,
    parse_google_drive_image_source,
)


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def resolve_public(monkeypatch):
    async def fake_resolve(host: str):
        return {ipaddress.ip_address("93.184.216.34")}

    monkeypatch.setattr(
        "catalog_importer.workers.image_download._resolve_host_ips",
        fake_resolve,
    )


@pytest.mark.asyncio
async def test_download_image_valid_image() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert str(request.url) == "https://cdn.example.test/photos/chair.jpg"
        return httpx.Response(
            200,
            headers={"content-type": "image/jpeg; charset=binary"},
            content=b"jpeg-data",
        )

    image = await download_image(
        _client(handler),
        "https://cdn.example.test/photos/chair.jpg",
        timeout_s=1,
        max_bytes=100,
    )

    assert image.content == b"jpeg-data"
    assert image.content_type == "image/jpeg"
    assert image.filename == "chair.jpg"


@pytest.mark.asyncio
async def test_download_image_rejects_bad_scheme() -> None:
    with pytest.raises(ValueError, match="http or https"):
        await download_image(
            _client(lambda request: httpx.Response(200)),
            "file:///tmp/image.jpg",
            timeout_s=1,
            max_bytes=100,
        )


@pytest.mark.asyncio
async def test_download_image_rejects_blocked_ip() -> None:
    with pytest.raises(ValueError, match="blocked IP"):
        await download_image(
            _client(lambda request: httpx.Response(200)),
            "http://127.0.0.1/image.jpg",
            timeout_s=1,
            max_bytes=100,
        )


@pytest.mark.asyncio
async def test_download_image_rejects_hostname_resolving_to_blocked_ip(monkeypatch) -> None:
    async def resolve_private(host: str):
        return {ipaddress.ip_address("10.0.0.5")}

    monkeypatch.setattr(
        "catalog_importer.workers.image_download._resolve_host_ips",
        resolve_private,
    )

    with pytest.raises(ValueError, match="blocked IP"):
        await download_image(
            _client(lambda request: httpx.Response(200)),
            "https://internal.example.test/image.jpg",
            timeout_s=1,
            max_bytes=100,
        )


@pytest.mark.asyncio
async def test_download_image_rejects_redirect_to_blocked_ip_before_fetch() -> None:
    seen_urls = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if str(request.url) == "https://cdn.example.test/image.jpg":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})
        raise AssertionError("blocked redirect target must not be fetched")

    with pytest.raises(ValueError, match="blocked IP"):
        await download_image(
            _client(handler),
            "https://cdn.example.test/image.jpg",
            timeout_s=1,
            max_bytes=100,
        )

    assert seen_urls == ["https://cdn.example.test/image.jpg"]


@pytest.mark.asyncio
async def test_download_image_rejects_non_image_content_type() -> None:
    client = _client(
        lambda request: httpx.Response(
            200,
            headers={"content-type": "text/html"},
            content=b"<html></html>",
        )
    )

    with pytest.raises(ValueError, match="must be an image"):
        await download_image(
            client,
            "https://cdn.example.test/image.jpg",
            timeout_s=1,
            max_bytes=100,
        )


@pytest.mark.asyncio
async def test_download_image_enforces_size_limit() -> None:
    client = _client(
        lambda request: httpx.Response(
            200,
            headers={"content-type": "image/png"},
            content=b"too large",
        )
    )

    with pytest.raises(ValueError, match="size limit"):
        await download_image(
            client,
            "https://cdn.example.test/image.png",
            timeout_s=1,
            max_bytes=3,
        )


@pytest.mark.asyncio
async def test_download_image_transport_error_is_retriable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network down", request=request)

    with pytest.raises(RetriableError, match="network down"):
        await download_image(
            _client(handler),
            "https://cdn.example.test/image.jpg",
            timeout_s=1,
            max_bytes=100,
        )


@pytest.mark.asyncio
async def test_download_google_drive_image_uses_manifest_constraints() -> None:
    body = b"jpeg-data"
    checksum = hashlib.md5(body, usedforsecurity=False).hexdigest()
    client = AsyncMock()
    client.download_bytes.return_value = body
    url = (
        "gdrive://File_Id-1?name=chair.jpg&size=9&md5="
        f"{checksum}&mime=image%2Fjpeg&resourcekey=rk"
    )

    image = await download_google_drive_image(client, url, max_bytes=100)

    assert image.content == body
    assert image.filename == "chair.jpg"
    assert image.content_type == "image/jpeg"
    client.download_bytes.assert_awaited_once_with(
        "File_Id-1",
        expected_size=9,
        expected_md5=checksum,
        max_bytes=100,
        resource_key="rk",
    )


def test_parse_google_drive_image_source_rejects_path_and_bad_checksum() -> None:
    with pytest.raises(ValueError, match="gdrive"):
        parse_google_drive_image_source(
            "gdrive://file-id/path?name=x.jpg&size=1&md5=" + "0" * 32 + "&mime=image/jpeg"
        )
    with pytest.raises(ValueError, match="MD5"):
        parse_google_drive_image_source(
            "gdrive://file-id?name=x.jpg&size=1&md5=bad&mime=image/jpeg"
        )


async def test_download_google_drive_image_retries_throttling() -> None:
    """Троттлинг Drive лечится паузой, а не падением задачи."""
    url = (
        "gdrive://file-1?name=a.jpg&size=3"
        f"&md5={hashlib.md5(b'abc').hexdigest()}&mime=image/jpeg"
    )
    client = AsyncMock()
    client.download_bytes.side_effect = [
        GoogleDriveRetriable("Drive API ограничил скорость скачивания: HTTP 403"),
        b"abc",
    ]

    image = await download_google_drive_image(
        client, url, max_bytes=100, retry_delays_s=(0.0,)
    )

    assert image.content == b"abc"
    assert client.download_bytes.await_count == 2


async def test_download_google_drive_image_gives_up_as_retriable() -> None:
    url = (
        "gdrive://file-1?name=a.jpg&size=3"
        f"&md5={hashlib.md5(b'abc').hexdigest()}&mime=image/jpeg"
    )
    client = AsyncMock()
    client.download_bytes.side_effect = GoogleDriveRetriable("HTTP 403")

    with pytest.raises(RetriableError):
        await download_google_drive_image(
            client, url, max_bytes=100, retry_delays_s=(0.0, 0.0)
        )

    assert client.download_bytes.await_count == 3


# ── Фотографии за авторизацией ────────────────────────────────────────────
#
# Все файлы Transistor закрыты сессией. Скачивает их image-воркер — отдельный
# процесс, парсера там нет вовсе, поэтому куки он получает по хосту.


@pytest.mark.asyncio
async def test_download_image_sends_the_session_cookie() -> None:
    seen: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["cookie"] = request.headers.get("cookie")
        return httpx.Response(
            200, headers={"content-type": "image/jpeg"}, content=b"jpeg"
        )

    await download_image(
        _client(handler),
        "https://assets.transistor.ru/files/v3/sites/file.file?id=ABC",
        timeout_s=1,
        max_bytes=100,
        cookie="authToken=tok-42",
    )

    assert seen["cookie"] == "authToken=tok-42"


@pytest.mark.asyncio
async def test_download_image_without_a_cookie_sends_no_cookie_header() -> None:
    seen: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["cookie"] = request.headers.get("cookie")
        return httpx.Response(
            200, headers={"content-type": "image/jpeg"}, content=b"jpeg"
        )

    await download_image(
        _client(handler),
        "https://cdn.example.test/photos/chair.jpg",
        timeout_s=1,
        max_bytes=100,
    )

    assert seen["cookie"] is None


@pytest.mark.asyncio
async def test_a_forbidden_answer_is_retriable_when_a_cookie_was_used() -> None:
    """403 с сессией — она протухла, а не «файла нет».

    Разница практическая: постоянная ошибка пометит картинку неудачной
    навсегда, тогда как сессию достаточно обновить и повторить. Перелогин
    делает воркер, здесь важно лишь не хоронить задачу.
    """

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="forbidden")

    with pytest.raises(RetriableError):
        await download_image(
            _client(handler),
            "https://assets.transistor.ru/files/v3/sites/file.file?id=ABC",
            timeout_s=1,
            max_bytes=100,
            cookie="authToken=stale",
        )


@pytest.mark.asyncio
async def test_a_forbidden_answer_without_a_cookie_stays_permanent() -> None:
    """Без сессии 403 — это просто закрытый файл, повторять нечего."""

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="forbidden")

    with pytest.raises(ValueError):
        await download_image(
            _client(handler),
            "https://cdn.example.test/photos/chair.jpg",
            timeout_s=1,
            max_bytes=100,
        )
