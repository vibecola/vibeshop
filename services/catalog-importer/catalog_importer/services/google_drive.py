from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, urlparse

import httpx

_API_BASE = "https://www.googleapis.com/drive/v3"
_FOLDER_MIME = "application/vnd.google-apps.folder"
_ALLOWED_SUFFIXES = frozenset({".xml", ".jpg", ".jpeg", ".png"})
_DOWNLOAD_CHUNK_SIZE = 1024 * 1024
_MAX_CONCURRENT_DOWNLOADS = 2
_THROTTLE_COOLDOWN_S = 600.0
_DRIVE_READONLY_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
_TOKEN_REFRESH_MARGIN_S = 120
_ERROR_BODY_LIMIT = 4096
# Drive отдаёт 403 и на «нет доступа», и на троттлинг. Первое ретраить
# бессмысленно, второе — обязательно: антиабузная защита включается после
# полутора сотен файлов подряд и отпускает сама.
_RETRIABLE_403_REASONS = frozenset(
    {
        "userratelimitexceeded",
        "ratelimitexceeded",
        "dailylimitexceeded",
        "quotaexceeded",
        "sharingratelimitexceeded",
        "backenderror",
        "variabletermexpireddailyexceeded",
    }
)


class GoogleDriveError(Exception):
    """Базовая ошибка чтения публичной папки Google Drive."""


class GoogleDriveRetriable(GoogleDriveError):
    """Временная ошибка Drive API (429/5xx/сеть)."""


class GoogleDriveRejected(GoogleDriveError):
    """Папка или файл нарушает ограничения безопасного импорта."""


class GoogleDriveThrottled(GoogleDriveRetriable):
    """Drive ограничил скорость: любой следующий запрос тоже получит 403."""


class GoogleDriveSnapshotChanged(GoogleDriveRetriable):
    """Содержимое папки изменилось во время формирования снимка."""


@dataclass(frozen=True, slots=True)
class GoogleDriveLimits:
    max_entries: int = 10_000
    max_total_bytes: int = 3 * 1024 * 1024 * 1024
    max_file_bytes: int = 64 * 1024 * 1024
    max_depth: int = 16
    allowed_suffixes: frozenset[str] = _ALLOWED_SUFFIXES


@dataclass(frozen=True, slots=True)
class GoogleDriveFile:
    file_id: str
    relative_path: str
    mime_type: str
    size: int
    md5_checksum: str
    modified_time: str
    resource_key: str | None = None


@dataclass(frozen=True, slots=True)
class GoogleDriveSkippedFile:
    file_id: str
    relative_path: str
    mime_type: str
    size: int
    reason: str


@dataclass(frozen=True, slots=True)
class GoogleDriveManifest:
    folder_id: str
    folder_name: str
    files: tuple[GoogleDriveFile, ...]
    skipped_files: tuple[GoogleDriveSkippedFile, ...]
    entry_count: int
    total_bytes: int
    download_bytes: int
    fingerprint: str

    def to_dict(self) -> dict:
        return asdict(self)


def parse_google_drive_folder_url(value: str) -> tuple[str, str | None]:
    """Извлечь folder id и optional resource key из публичной ссылки Drive."""
    raw = value.strip()
    if not raw:
        raise GoogleDriveRejected("ссылка Google Drive пуста")

    # Внутреннему коду и тестам разрешаем передать уже извлечённый стабильный id.
    if "/" not in raw and ":" not in raw and "?" not in raw:
        return raw, None

    parsed = urlparse(raw)
    if parsed.scheme != "https":
        raise GoogleDriveRejected("ссылка Google Drive должна использовать https")
    host = (parsed.hostname or "").lower()
    if host not in {"drive.google.com", "docs.google.com"}:
        raise GoogleDriveRejected("ожидалась ссылка на drive.google.com")

    parts = [part for part in parsed.path.split("/") if part]
    try:
        marker = parts.index("folders")
        folder_id = parts[marker + 1]
    except (ValueError, IndexError) as exc:
        raise GoogleDriveRejected("в ссылке нет id папки Google Drive") from exc

    resource_key = (parse_qs(parsed.query).get("resourcekey") or [None])[0]
    return folder_id, resource_key


class GoogleDriveClient:
    """Read-only клиент публичных папок Google Drive по API key."""

    def __init__(
        self,
        api_key: str = "",
        *,
        service_account_file: str | Path | None = None,
        timeout_s: float = 120,
        client: httpx.AsyncClient | None = None,
        throttle_cooldown_s: float = _THROTTLE_COOLDOWN_S,
    ) -> None:
        # Service account предпочтительнее api-key: его запросы авторизованы,
        # а квоты Drive считаются на аккаунт, а не на IP — anti-abuse 403 на
        # alt=media перестаёт срабатывать на пакетной выкачке.
        self._credentials = (
            _load_service_account(service_account_file) if service_account_file else None
        )
        if self._credentials is None and not api_key.strip():
            raise GoogleDriveRejected(
                "Google Drive не настроен: нужен service account или API key"
            )
        self._api_key = api_key.strip()
        self._timeout_s = timeout_s
        self._client = client or httpx.AsyncClient()
        self._owns_client = client is None
        # Скачивание идёт параллельно из нескольких image-задач, а Drive
        # включает антиабузную защиту по скорости с одного IP — потолок держим
        # здесь, чтобы он действовал на любой вызов клиента.
        self._download_sem = asyncio.Semaphore(_MAX_CONCURRENT_DOWNLOADS)
        # Антиабуз Drive держится минутами: пока он включён, каждый следующий
        # запрос — это ещё один 403 и продление блокировки. Один общий на
        # клиент cooldown отвечает за всех, не ходя в сеть.
        self._throttle_cooldown_s = throttle_cooldown_s
        self._download_blocked_until = 0.0
        self._token_lock = asyncio.Lock()

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def build_manifest(
        self,
        folder_url_or_id: str,
        *,
        limits: GoogleDriveLimits | None = None,
    ) -> GoogleDriveManifest:
        limits = limits or GoogleDriveLimits()
        folder_id, root_resource_key = parse_google_drive_folder_url(folder_url_or_id)
        root = await self._get_metadata(folder_id, root_resource_key)
        if root.get("mimeType") != _FOLDER_MIME:
            raise GoogleDriveRejected("Google Drive id указывает не на папку")

        files: list[GoogleDriveFile] = []
        skipped: list[GoogleDriveSkippedFile] = []
        queue: list[tuple[str, PurePosixPath, int, str | None]] = [
            (folder_id, PurePosixPath(), 0, root_resource_key)
        ]
        visited_folders: set[str] = set()
        paths_casefolded: set[str] = set()
        entry_count = 0
        total_bytes = 0

        while queue:
            parent_id, parent_path, depth, parent_resource_key = queue.pop(0)
            if parent_id in visited_folders:
                raise GoogleDriveRejected("в дереве Google Drive обнаружен цикл папок")
            visited_folders.add(parent_id)

            for item in await self._list_children(parent_id, parent_resource_key):
                entry_count += 1
                if entry_count > limits.max_entries:
                    raise GoogleDriveRejected(
                        f"в папке больше {limits.max_entries} файлов и каталогов"
                    )

                name = _validate_member_name(str(item.get("name") or ""))
                relative = parent_path / name
                _register_path(relative, paths_casefolded)
                mime_type = str(item.get("mimeType") or "")
                resource_key = _optional_str(item.get("resourceKey"))

                if mime_type == _FOLDER_MIME:
                    next_depth = depth + 1
                    if next_depth > limits.max_depth:
                        raise GoogleDriveRejected(
                            f"глубина папок превышает {limits.max_depth}: {relative}"
                        )
                    queue.append((str(item["id"]), relative, next_depth, resource_key))
                    continue

                size = _parse_size(item, relative)
                if size > limits.max_file_bytes:
                    raise GoogleDriveRejected(
                        f"файл {relative} больше лимита {limits.max_file_bytes} байт"
                    )
                total_bytes += size
                if total_bytes > limits.max_total_bytes:
                    raise GoogleDriveRejected(
                        "суммарный размер папки превышает "
                        f"{limits.max_total_bytes} байт"
                    )

                suffix = relative.suffix.lower()
                if suffix not in limits.allowed_suffixes:
                    skipped.append(
                        GoogleDriveSkippedFile(
                            file_id=str(item["id"]),
                            relative_path=relative.as_posix(),
                            mime_type=mime_type,
                            size=size,
                            reason=f"неподдерживаемое расширение {suffix or '<none>'}",
                        )
                    )
                    continue

                checksum = _optional_str(item.get("md5Checksum"))
                if not checksum:
                    raise GoogleDriveRejected(f"у файла {relative} нет md5Checksum")
                files.append(
                    GoogleDriveFile(
                        file_id=str(item["id"]),
                        relative_path=relative.as_posix(),
                        mime_type=mime_type,
                        size=size,
                        md5_checksum=checksum.lower(),
                        modified_time=str(item.get("modifiedTime") or ""),
                        resource_key=resource_key,
                    )
                )

        files.sort(key=lambda item: item.relative_path.casefold())
        skipped.sort(key=lambda item: item.relative_path.casefold())
        fingerprint = _manifest_fingerprint(files, skipped)
        return GoogleDriveManifest(
            folder_id=folder_id,
            folder_name=str(root.get("name") or folder_id),
            files=tuple(files),
            skipped_files=tuple(skipped),
            entry_count=entry_count,
            total_bytes=total_bytes,
            download_bytes=sum(item.size for item in files),
            fingerprint=fingerprint,
        )

    async def download_snapshot(
        self,
        folder_url_or_id: str,
        *,
        dest_dir: str | Path,
        limits: GoogleDriveLimits | None = None,
        expected_manifest: GoogleDriveManifest | None = None,
        include_suffixes: frozenset[str] | None = None,
    ) -> GoogleDriveManifest:
        """Скачать неизменяемый снимок папки и записать manifest последним.

        ``include_suffixes`` позволяет забрать только XML, сохранив в манифесте
        метаданные картинок. Затем image-worker скачает конкретные картинки по
        file id: не копируем весь двухгигабайтный каталог перед каждым разбором.
        """
        limits = limits or GoogleDriveLimits()
        destination = Path(dest_dir).resolve()
        if destination.exists():
            raise GoogleDriveRejected(f"каталог снимка уже существует: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(
            tempfile.mkdtemp(prefix=f".{destination.name}.", dir=destination.parent)
        ).resolve()

        try:
            before = expected_manifest or await self.build_manifest(
                folder_url_or_id, limits=limits
            )
            folder_id, _ = parse_google_drive_folder_url(folder_url_or_id)
            if before.folder_id != folder_id:
                raise GoogleDriveRejected("манифест относится к другой папке")
            for item in before.files:
                if include_suffixes is not None:
                    suffix = PurePosixPath(item.relative_path).suffix.lower()
                    if suffix not in include_suffixes:
                        continue
                await self._download_file(item, temp_dir, limits)

            after = await self.build_manifest(folder_url_or_id, limits=limits)
            if after.fingerprint != before.fingerprint:
                raise GoogleDriveSnapshotChanged(
                    "папка Google Drive изменилась во время скачивания"
                )

            manifest_path = temp_dir / "drive-manifest.json"
            manifest_path.write_text(
                json.dumps(before.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            temp_dir.replace(destination)
            return before
        except Exception:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise

    async def download_bytes(
        self,
        file_id: str,
        *,
        expected_size: int,
        expected_md5: str,
        max_bytes: int,
        resource_key: str | None = None,
    ) -> bytes:
        """Скачать один публичный файл, проверив размер и checksum манифеста."""
        if expected_size < 0 or expected_size > max_bytes:
            raise GoogleDriveRejected(
                f"Drive-файл больше лимита {max_bytes} байт"
            )
        digest = hashlib.md5(usedforsecurity=False)
        chunks: list[bytes] = []
        total = 0
        async with self._download_slot(), self._stream(
            f"/files/{file_id}",
            params={"alt": "media"},
            resource_keys=((file_id, resource_key),) if resource_key else (),
        ) as response:
            async for chunk in response.aiter_bytes(_DOWNLOAD_CHUNK_SIZE):
                total += len(chunk)
                if total > max_bytes or total > expected_size:
                    raise GoogleDriveSnapshotChanged("размер Drive-файла изменился")
                digest.update(chunk)
                chunks.append(chunk)
        if total != expected_size or digest.hexdigest().lower() != expected_md5.lower():
            raise GoogleDriveSnapshotChanged("checksum Drive-файла изменился")
        return b"".join(chunks)

    @asynccontextmanager
    async def _download_slot(self) -> AsyncIterator[None]:
        """Семафор + общий cooldown: под троттлингом в сеть не ходим вовсе."""
        remaining = self._download_blocked_until - asyncio.get_running_loop().time()
        if remaining > 0:
            raise GoogleDriveThrottled(
                f"Drive API ограничил скорость, повтор через {remaining:.0f}s"
            )
        async with self._download_sem:
            try:
                yield
            except GoogleDriveThrottled:
                self._download_blocked_until = (
                    asyncio.get_running_loop().time() + self._throttle_cooldown_s
                )
                raise

    async def _get_metadata(
        self, file_id: str, resource_key: str | None
    ) -> dict:
        return await self._get_json(
            f"/files/{file_id}",
            params={"fields": "id,name,mimeType,resourceKey"},
            resource_keys=((file_id, resource_key),) if resource_key else (),
        )

    async def _list_children(
        self, folder_id: str, resource_key: str | None
    ) -> list[dict]:
        items: list[dict] = []
        page_token: str | None = None
        while True:
            params = {
                "q": f"'{folder_id}' in parents and trashed = false",
                "fields": (
                    "nextPageToken,files("
                    "id,name,mimeType,size,md5Checksum,modifiedTime,resourceKey)"
                ),
                "pageSize": "1000",
            }
            if page_token:
                params["pageToken"] = page_token
            payload = await self._get_json(
                "/files",
                params=params,
                resource_keys=((folder_id, resource_key),) if resource_key else (),
            )
            items.extend(payload.get("files") or [])
            page_token = _optional_str(payload.get("nextPageToken"))
            if not page_token:
                return items

    async def _download_file(
        self,
        item: GoogleDriveFile,
        root: Path,
        limits: GoogleDriveLimits,
    ) -> None:
        relative = PurePosixPath(item.relative_path)
        destination = root.joinpath(*relative.parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp_path = destination.with_name(f".{destination.name}.part")
        digest = hashlib.md5(usedforsecurity=False)
        total = 0

        try:
            async with self._download_slot(), self._stream(
                f"/files/{item.file_id}",
                params={"alt": "media"},
                resource_keys=(
                    ((item.file_id, item.resource_key),) if item.resource_key else ()
                ),
            ) as response:
                with temp_path.open("wb") as output:
                    async for chunk in response.aiter_bytes(_DOWNLOAD_CHUNK_SIZE):
                        total += len(chunk)
                        if total > limits.max_file_bytes or total > item.size:
                            raise GoogleDriveSnapshotChanged(
                                f"размер файла {item.relative_path} изменился"
                            )
                        digest.update(chunk)
                        output.write(chunk)

            if total != item.size or digest.hexdigest().lower() != item.md5_checksum:
                raise GoogleDriveSnapshotChanged(
                    f"checksum файла {item.relative_path} изменился"
                )
            temp_path.replace(destination)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

    async def _get_json(
        self,
        path: str,
        *,
        params: dict[str, str],
        resource_keys: tuple[tuple[str, str | None], ...] = (),
    ) -> dict:
        response = await self._request("GET", path, params=params, resource_keys=resource_keys)
        try:
            return response.json()
        except ValueError as exc:
            raise GoogleDriveError("Drive API вернул невалидный JSON") from exc

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str],
        resource_keys: tuple[tuple[str, str | None], ...] = (),
    ) -> httpx.Response:
        try:
            response = await self._client.request(
                method,
                f"{_API_BASE}{path}",
                params=params,
                headers=await self._headers(resource_keys),
                timeout=self._timeout_s,
            )
            await self._raise_for_status(response)
            return response
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise GoogleDriveRetriable(f"запрос Drive API не выполнен: {exc}") from exc

    @asynccontextmanager
    async def _stream(
        self,
        path: str,
        *,
        params: dict[str, str],
        resource_keys: tuple[tuple[str, str | None], ...] = (),
    ) -> AsyncIterator[httpx.Response]:
        try:
            async with self._client.stream(
                    "GET",
                    f"{_API_BASE}{path}",
                    params=params,
                    headers=await self._headers(resource_keys),
                    timeout=self._timeout_s,
                ) as response:
                await self._raise_for_status(response)
                yield response
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise GoogleDriveRetriable(
                f"скачивание Drive-файла не выполнено: {exc}"
            ) from exc

    async def _headers(
        self, resource_keys: tuple[tuple[str, str | None], ...]
    ) -> dict[str, str]:
        if self._credentials is not None:
            headers = {"Authorization": f"Bearer {await self._access_token()}"}
        else:
            headers = {"X-goog-api-key": self._api_key}
        values = [f"{file_id}/{key}" for file_id, key in resource_keys if key]
        if values:
            headers["X-Goog-Drive-Resource-Keys"] = ",".join(values)
        return headers

    async def _access_token(self) -> str:
        """Токен живёт час; refresh синхронный, поэтому уходит в тред."""
        async with self._token_lock:
            credentials = self._credentials
            if not credentials.valid or _expires_soon(credentials):
                try:
                    await asyncio.to_thread(_refresh_credentials, credentials)
                except Exception as exc:  # noqa: BLE001 — библиотека кидает своё
                    raise GoogleDriveRetriable(
                        f"не удалось обновить токен service account: {exc}"
                    ) from exc
            return credentials.token

    @staticmethod
    async def _raise_for_status(response: httpx.Response) -> None:
        if 200 <= response.status_code <= 299:
            return
        if response.status_code == 429:
            raise GoogleDriveThrottled("Drive API ограничил скорость: HTTP 429")
        if 500 <= response.status_code <= 599:
            raise GoogleDriveRetriable(
                f"Drive API временно недоступен: HTTP {response.status_code}"
            )
        if response.status_code == 403:
            reason = _403_reason(await _error_body(response))
            if reason is None or reason in _RETRIABLE_403_REASONS:
                raise GoogleDriveThrottled(
                    "Drive API ограничил скорость скачивания: HTTP 403"
                    + (f" ({reason})" if reason else " (антиабузная защита)")
                )
        raise GoogleDriveError(f"Drive API вернул HTTP {response.status_code}")


def _load_service_account(path: str | Path):
    try:
        from google.oauth2 import service_account
    except ImportError as exc:  # pragma: no cover — пакет в зависимостях
        raise GoogleDriveRejected(
            "для service account нужен пакет google-auth"
        ) from exc
    try:
        return service_account.Credentials.from_service_account_file(
            str(path), scopes=[_DRIVE_READONLY_SCOPE]
        )
    except (OSError, ValueError, KeyError) as exc:
        raise GoogleDriveRejected(
            f"некорректный ключ service account: {exc}"
        ) from exc


@dataclass(frozen=True, slots=True)
class _AuthResponse:
    """Ответ в форме, которую ждёт google-auth (status/headers/data)."""

    status: int
    headers: dict
    data: bytes


class _HttpxAuthRequest:
    """Транспорт для google-auth поверх httpx.

    Штатный ``google.auth.transport.requests`` тянет ``requests``, а весь
    сервис ходит по сети через httpx — ради одного refresh-запроса раз в час
    вторая http-библиотека в образе не нужна.
    """

    def __call__(
        self,
        url,
        method="GET",
        body=None,
        headers=None,
        timeout=None,
        **kwargs,
    ):
        response = httpx.request(
            method,
            str(url),
            content=body,
            headers=headers,
            timeout=timeout or 60,
        )
        return _AuthResponse(
            status=response.status_code,
            headers=dict(response.headers),
            data=response.content,
        )


def _refresh_credentials(credentials) -> None:
    credentials.refresh(_HttpxAuthRequest())


def _expires_soon(credentials) -> bool:
    expiry = getattr(credentials, "expiry", None)
    if expiry is None:
        return False
    return expiry <= datetime.now(UTC).replace(tzinfo=None) + timedelta(
        seconds=_TOKEN_REFRESH_MARGIN_S
    )


async def _error_body(response: httpx.Response) -> str:
    """Прочитать тело ошибки; для streaming-ответа оно ещё не загружено."""
    try:
        raw = response.content if response.is_closed else await response.aread()
    except (httpx.HTTPError, RuntimeError):
        return ""
    return raw[:_ERROR_BODY_LIMIT].decode("utf-8", errors="replace")


def _403_reason(body: str) -> str | None:
    """reason из JSON-ошибки Drive; None — тело не JSON (HTML «Sorry...»)."""
    try:
        payload = json.loads(body)
        errors = payload["error"]["errors"]
        return str(errors[0]["reason"]).casefold()
    except (ValueError, KeyError, TypeError, IndexError):
        return None


def _optional_str(value) -> str | None:
    text = str(value or "").strip()
    return text or None


def _validate_member_name(name: str) -> str:
    value = name.strip()
    if not value or value in {".", ".."}:
        raise GoogleDriveRejected("в Google Drive найдено пустое или служебное имя")
    if any(char in value for char in ("/", "\\", "\x00", ":")):
        raise GoogleDriveRejected(f"небезопасное имя в Google Drive: {value!r}")
    return value


def _register_path(path: PurePosixPath, seen: set[str]) -> None:
    normalized = path.as_posix().casefold()
    if normalized in seen:
        raise GoogleDriveRejected(
            f"дублирующийся путь без учёта регистра: {path.as_posix()}"
        )
    seen.add(normalized)


def _parse_size(item: dict, relative: PurePosixPath) -> int:
    try:
        size = int(item["size"])
    except (KeyError, TypeError, ValueError) as exc:
        raise GoogleDriveRejected(f"у файла {relative} нет корректного размера") from exc
    if size < 0:
        raise GoogleDriveRejected(f"у файла {relative} отрицательный размер")
    return size


def _manifest_fingerprint(
    files: list[GoogleDriveFile], skipped: list[GoogleDriveSkippedFile]
) -> str:
    payload = {
        "files": [asdict(item) for item in files],
        "skipped": [asdict(item) for item in skipped],
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
