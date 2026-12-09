from __future__ import annotations

import asyncio
import ipaddress
import logging
import posixpath
import re
import socket
from dataclasses import dataclass
from urllib.parse import parse_qs, urljoin, urlparse

import httpx

from catalog_importer.services import http_connect
from catalog_importer.services.google_drive import (
    GoogleDriveError,
    GoogleDriveRejected,
    GoogleDriveRetriable,
)
from catalog_importer.workers.errors import ImageSourceError, RetriableError

log = logging.getLogger("catalog_importer.image_download")

_MAX_REDIRECTS = 5
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


@dataclass(frozen=True)
class DownloadedImage:
    content: bytes
    content_type: str
    filename: str


@dataclass(frozen=True, slots=True)
class GoogleDriveImageSource:
    file_id: str
    filename: str
    content_type: str
    size: int
    md5_checksum: str
    resource_key: str | None


_DRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,200}$")
_MD5_RE = re.compile(r"^[0-9a-fA-F]{32}$")
_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}


def parse_google_drive_image_source(url: str) -> GoogleDriveImageSource:
    parsed = urlparse(url)
    if parsed.scheme != "gdrive" or parsed.path not in {"", "/"}:
        raise ValueError("ожидалась внутренняя gdrive-ссылка")
    file_id = parsed.netloc
    if not _DRIVE_ID_RE.fullmatch(file_id):
        raise ValueError("некорректный Google Drive file id")
    query = parse_qs(parsed.query, keep_blank_values=True)

    def one(name: str) -> str:
        values = query.get(name) or []
        if len(values) != 1 or not values[0]:
            raise ValueError(f"в gdrive-ссылке отсутствует {name}")
        return values[0]

    filename = one("name")
    if posixpath.basename(filename) != filename:
        raise ValueError("небезопасное имя Drive-изображения")
    if posixpath.splitext(filename)[1].lower() not in _IMAGE_SUFFIXES:
        raise ValueError("неподдерживаемое расширение Drive-изображения")
    content_type = one("mime").lower()
    if content_type not in {"image/jpeg", "image/png"}:
        raise ValueError("неподдерживаемый MIME Drive-изображения")
    try:
        size = int(one("size"))
    except ValueError as exc:
        raise ValueError("некорректный размер Drive-изображения") from exc
    if size < 0:
        raise ValueError("некорректный размер Drive-изображения")
    checksum = one("md5")
    if not _MD5_RE.fullmatch(checksum):
        raise ValueError("некорректный MD5 Drive-изображения")
    resource_values = query.get("resourcekey") or []
    if len(resource_values) > 1:
        raise ValueError("дублирующийся resourcekey Drive-изображения")
    return GoogleDriveImageSource(
        file_id=file_id,
        filename=filename,
        content_type=content_type,
        size=size,
        md5_checksum=checksum.lower(),
        resource_key=resource_values[0] if resource_values else None,
    )


# Drive троттлит по скорости с одного IP: ретрай без паузы вернул бы тот же
# 403 и превратил очередь картинок в busy-loop по Google. Ждём на месте —
# heartbeat держит лизинг, а задача чаще всего проходит со второй-третьей
# попытки, не уходя на новый круг через стрим.
_DRIVE_RETRY_DELAYS_S = (3.0, 10.0, 30.0)


async def download_google_drive_image(
    client,
    url: str,
    *,
    max_bytes: int,
    retry_delays_s: tuple[float, ...] = _DRIVE_RETRY_DELAYS_S,
) -> DownloadedImage:
    source = parse_google_drive_image_source(url)
    for attempt, delay in enumerate((*retry_delays_s, None)):
        try:
            content = await client.download_bytes(
                source.file_id,
                expected_size=source.size,
                expected_md5=source.md5_checksum,
                max_bytes=max_bytes,
                resource_key=source.resource_key,
            )
        except GoogleDriveRetriable as exc:
            if delay is None:
                raise RetriableError(str(exc)) from exc
            log.warning(
                "Drive-картинка %s: попытка %s не удалась (%s), пауза %.0fs",
                source.file_id,
                attempt + 1,
                exc,
                delay,
            )
            await asyncio.sleep(delay)
            continue
        except GoogleDriveRejected:
            raise
        except GoogleDriveError as exc:
            raise ImageSourceError(str(exc)) from exc
        return DownloadedImage(
            content=content,
            content_type=source.content_type,
            filename=source.filename,
        )
    raise AssertionError("unreachable")


async def download_image(
    http: httpx.AsyncClient,
    url: str,
    *,
    timeout_s: float,
    max_bytes: int,
    cookie: str | None = None,
) -> DownloadedImage:
    """Скачать картинку по ссылке.

    `cookie` — готовый заголовок для источников за авторизацией (у Transistor
    закрыты и выгрузка, и все фотографии). Заголовком, а не через cookie jar:
    клиент один на все задачи воркера, и куки одного поставщика не должны
    прикрепляться к ссылкам другого.
    """
    current_url = httpx.URL(url)
    headers = {"Cookie": cookie} if cookie else None

    try:
        for _ in range(_MAX_REDIRECTS + 1):
            await _validate_url(current_url)
            async with http.stream(
                "GET",
                current_url,
                headers=headers,
                follow_redirects=False,
                timeout=http_connect.request_timeout(timeout_s),
            ) as response:
                if response.status_code in _REDIRECT_STATUSES:
                    location = response.headers.get("location")
                    if not location:
                        raise ImageSourceError("image download redirect missing Location")
                    next_url = httpx.URL(urljoin(str(response.url), location))
                    await _validate_url(next_url)
                    current_url = next_url
                    continue

                if 500 <= response.status_code <= 599:
                    raise RetriableError(
                        f"image download returned {response.status_code}"
                    )
                if response.status_code in (401, 403) and cookie:
                    # С сессией отказ означает, что она протухла, а не что
                    # файла нет: постоянная ошибка похоронила бы картинку
                    # навсегда, тогда как достаточно перелогина и повтора.
                    raise RetriableError(
                        f"image download returned {response.status_code} "
                        "с сессией — похоже, она истекла"
                    )
                if not 200 <= response.status_code <= 299:
                    raise ImageSourceError(f"image download returned {response.status_code}")

                content_type = _image_content_type(response)
                content = await _read_limited(response, max_bytes)
                return DownloadedImage(
                    content=content,
                    content_type=content_type,
                    filename=_filename_from_url(current_url),
                )
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise RetriableError(f"image download failed: {exc}") from exc

    raise ImageSourceError("image download exceeded redirect limit")


async def _validate_url(url: httpx.URL) -> None:
    if url.scheme not in {"http", "https"}:
        raise ImageSourceError("image URL must use http or https")
    if not url.host:
        raise ImageSourceError("image URL must include a host")

    host = url.host.strip("[]")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        for resolved_ip in await _resolve_host_ips(host):
            _validate_ip(resolved_ip)
    else:
        _validate_ip(ip)


async def _resolve_host_ips(host: str) -> set[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        results = await asyncio.to_thread(socket.getaddrinfo, host, None)
    except socket.gaierror as exc:
        raise RetriableError(f"image host could not be resolved: {host}") from exc

    ips: set[ipaddress.IPv4Address | ipaddress.IPv6Address] = set()
    for result in results:
        sockaddr = result[4]
        if not sockaddr:
            continue
        ips.add(ipaddress.ip_address(sockaddr[0]))
    return ips


def _validate_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> None:
    if (
        not ip.is_global
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_unspecified
        or ip.is_private
        or ip.is_reserved
    ):
        raise ImageSourceError(f"image URL host resolves to a blocked IP: {ip}")


def _image_content_type(response: httpx.Response) -> str:
    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip()
    if not content_type.lower().startswith("image/"):
        raise ImageSourceError("image download response must be an image")
    return content_type


async def _read_limited(response: httpx.Response, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    async for chunk in response.aiter_bytes():
        total += len(chunk)
        if total > max_bytes:
            raise ImageSourceError("image download exceeded size limit")
        chunks.append(chunk)
    return b"".join(chunks)


def _filename_from_url(url: httpx.URL) -> str:
    name = posixpath.basename(url.path)
    return name or "image"
