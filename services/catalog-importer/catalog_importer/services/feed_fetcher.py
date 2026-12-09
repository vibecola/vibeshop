from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import socket
from dataclasses import dataclass
from pathlib import Path

import httpx

from catalog_importer.services import http_connect


class FeedFetchError(Exception):
    """Базовая ошибка скачивания фида."""


class FeedFetchRetriable(FeedFetchError):
    """Временная ошибка (сеть/таймаут/5xx/DNS) — повтор на следующем тике."""


class FeedFetchFailed(FeedFetchError):
    """Постоянная ошибка (4xx/неверная схема) — фид помечается failed."""


class FeedTooLarge(FeedFetchFailed):
    """Тело фида превысило лимит размера."""


class FeedBlocked(FeedFetchFailed):
    """Хост заблокирован SSRF-гардом (приватный/loopback/неверная схема)."""


# Переадресации проходим сами, чтобы проверить каждый хост; глубина как у httpx.
_MAX_REDIRECTS = 5


@dataclass(frozen=True)
class FetchResult:
    path: Path
    sha256: str
    content_type: str


async def fetch_feed(
    url: str,
    *,
    dest_path: str | Path,
    max_mb: int,
    timeout_s: float,
    client: httpx.AsyncClient | None = None,
    head_bytes: int | None = None,
    cookie: str | None = None,
) -> FetchResult:
    """Скачивает фид по URL в dest_path, считая sha256 на лету.

    `head_bytes` — взять только начало и оборвать соединение. Формат виден в
    первой строке, а фид бывает на полсотни мегабайт: проба сначала спрашивает
    «что это вообще», и тянуть ради ответа весь файл незачем — за ответом сидит
    человек, а незнакомый формат мы всё равно разбирать не станем. Лимит размера
    в этом режиме не действует и `sha256` считается по прочитанному куску: это
    не снимок фида, а взгляд на него.

    `cookie` — готовый заголовок `Cookie` для выгрузок за авторизацией
    (Transistor отдаёт анониму 403). Именно заголовком, а не через cookie jar:
    ниже хост в URL подменяется на литеральный IP ради SSRF-гарда, и по домену
    jar такие куки не прикрепил бы.

    Бросает FeedBlocked (SSRF/схема), FeedTooLarge (лимит), FeedFetchFailed (4xx),
    FeedFetchRetriable (сеть/таймаут/5xx/DNS).
    """
    parsed = httpx.URL(url)
    await assert_public_host(parsed)

    dest = Path(dest_path)
    max_bytes = max_mb * 1024 * 1024

    owns_client = client is None
    http = client or http_connect.new_client()
    try:
        return await _stream_to_file(
            http, parsed, dest, max_bytes, timeout_s, head_bytes=head_bytes, cookie=cookie
        )
    finally:
        if owns_client:
            await http.aclose()


async def _stream_to_file(
    http: httpx.AsyncClient,
    url: httpx.URL,
    dest: Path,
    max_bytes: int,
    timeout_s: float,
    *,
    head_bytes: int | None = None,
    cookie: str | None = None,
) -> FetchResult:
    digest = hashlib.sha256()
    current = url
    try:
        for hop in range(_MAX_REDIRECTS + 1):
            # Каждый прыжок проверяется заново: `follow_redirects=True` отдавал
            # переходы httpx, и публичный хост мог увести фетчер на
            # 169.254.169.254 одним 302 — гард к тому моменту уже отработал.
            ip = await assert_public_host(current)
            target, headers, extensions = _pin_to_ip(current, ip)
            if cookie:
                headers = {**headers, "Cookie": cookie}

            async with http.stream(
                "GET",
                target,
                headers=headers,
                extensions=extensions,
                follow_redirects=False,
                timeout=http_connect.request_timeout(timeout_s),
            ) as response:
                if response.has_redirect_location:
                    if hop == _MAX_REDIRECTS:
                        raise FeedFetchFailed(f"фид переадресует больше {_MAX_REDIRECTS} раз")
                    current = current.join(response.headers["location"])
                    continue

                if 500 <= response.status_code <= 599:
                    raise FeedFetchRetriable(f"фид вернул {response.status_code}")
                if not 200 <= response.status_code <= 299:
                    raise FeedFetchFailed(f"фид вернул {response.status_code}")

                content_type = response.headers.get("content-type", "").split(";", 1)[0].strip()

                total = 0
                with dest.open("wb") as fh:
                    async for chunk in response.aiter_bytes():
                        if head_bytes is not None:
                            # Начало берём ровно по границе: лишний хвост чанка
                            # ничего не добавляет, а размер ответа перестал бы
                            # быть предсказуемым.
                            chunk = chunk[: head_bytes - total]
                        total += len(chunk)
                        if head_bytes is None and total > max_bytes:
                            raise FeedTooLarge(f"фид больше {max_bytes} байт")
                        digest.update(chunk)
                        fh.write(chunk)
                        if head_bytes is not None and total >= head_bytes:
                            break

                return FetchResult(path=dest, sha256=digest.hexdigest(), content_type=content_type)
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        _unlink(dest)
        raise FeedFetchRetriable(f"скачивание фида не удалось: {exc}") from exc
    except FeedFetchError:
        _unlink(dest)
        raise

    raise FeedFetchFailed(f"фид переадресует больше {_MAX_REDIRECTS} раз")


def _pin_to_ip(
    url: httpx.URL,
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None,
) -> tuple[httpx.URL, dict[str, str], dict[str, str]]:
    """Подключаемся к уже проверенному адресу, а не к имени.

    Между резолвом в гарде и соединением httpx резолвил бы имя второй раз —
    и запись с нулевым TTL успевала бы поменяться на приватный адрес
    (DNS rebinding). Имя при этом никуда не девается: оно остаётся в `Host`
    и в SNI, поэтому виртуальный хостинг и проверка сертификата работают
    как прежде.
    """
    if ip is None:
        return url, {}, {}

    literal = f"[{ip}]" if ip.version == 6 else str(ip)
    headers = {"Host": url.netloc.decode("ascii")}
    return url.copy_with(host=literal), headers, {"sni_hostname": url.host}


def _unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


async def assert_public_host(
    url: httpx.URL,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Проверяет хост и возвращает адрес, к которому можно подключаться.

    None — если в URL уже стоит литеральный IP: подменять там нечего.
    """
    if url.scheme not in {"http", "https"}:
        raise FeedBlocked("фид должен использовать http или https")
    if not url.host:
        raise FeedBlocked("в URL фида нет хоста")

    host = url.host.strip("[]")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        _assert_public_ip(ip)
        return None

    resolved = await _resolve_host_ips(host)
    for candidate in resolved:
        _assert_public_ip(candidate)
    return resolved[0] if resolved else None


async def _resolve_host_ips(
    host: str,
) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """Все адреса имени, в порядке getaddrinfo — проверяем каждый, берём первый.

    Порядок важен: подключаться будем ровно к одному адресу из этого списка,
    и системный порядок учитывает, есть ли на машине IPv6.
    """
    try:
        results = await asyncio.to_thread(socket.getaddrinfo, host, None)
    except socket.gaierror as exc:
        raise FeedFetchRetriable(f"хост фида не резолвится: {host}") from exc

    ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for result in results:
        sockaddr = result[4]
        if not sockaddr:
            continue
        ip = ipaddress.ip_address(sockaddr[0])
        if ip not in ips:
            ips.append(ip)
    return ips


def _assert_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> None:
    if (
        not ip.is_global
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_unspecified
        or ip.is_private
        or ip.is_reserved
    ):
        raise FeedBlocked(f"хост фида резолвится в заблокированный IP: {ip}")
