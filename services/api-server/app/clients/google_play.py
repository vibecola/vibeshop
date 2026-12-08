"""Клиент Google Play Developer API: что сейчас раскатано в продакшн-треке.

**У Play нет вебхука о выпуске версии** — в отличие от App Store Connect. Pub/Sub
там есть, но только про подписки и отозванные покупки, про релизы приложения не
уведомляет никто. Поэтому единственный способ узнать, что вышла новая версия, —
спрашивать самим, по расписанию (`_play_version_poll_loop` в `main.py`).

**Чтение трека идёт через edit.** Своей read-only ручки у API нет: трек живёт
внутри «правки» (`edits`), поэтому клиент открывает edit, читает трек и тут же
его удаляет. Незакоммиченный edit на приложение не влияет — публикует только
отдельный `commit`, которого здесь нет и быть не должно. Удаление стоит в
`finally`: брошенные edit'ы копятся и потом мешают релизному пайплайну.

**Ответ трека не содержит versionName**, только `versionCodes` (числа) и
свободное поле `name`. На живых данных `name` — чистый semver («2.6.69»),
потому что релизный пайплайн приложения (`r0adkll/upload-google-play`) не задаёт
`releaseName`, и Play подставляет туда versionName сборки. Но поле остаётся
редактируемым из Play Console руками, поэтому разбирает его сервис и жалуется в
ntfy, если не разобрал, — см. `services/play_versions.py`.

Авторизация — сервисный аккаунт: JWT **RS256** (не ES256, это не Apple)
обменивается на access token. Аккаунт тот же, которым релизный пайплайн
публикует сборки, так что доступ к приложению у него уже есть, а нам от него
нужно только чтение.

Отказы здесь пишутся WARNING'ом: Play то и дело отвечает 503 на заход, а через
полчаса снова работает (API-3F, 3G, 3K, 3L). Что источник действительно
сломан, решает опрос по числу неудач подряд — `_play_version_poll_loop`.
"""
from __future__ import annotations

import json
import time
from typing import Any

import httpx
import jwt

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("clients.google_play")

_API = "https://androidpublisher.googleapis.com/androidpublisher/v3"
_SCOPE = "https://www.googleapis.com/auth/androidpublisher"

# Google выдаёт access token на час. Обновляем за пять минут до конца, чтобы
# токен не протух между проверкой и запросом.
_TOKEN_TTL_SECONDS = 3600
_TOKEN_REFRESH_MARGIN_SECONDS = 300

_client: httpx.AsyncClient | None = None
_account: dict[str, Any] | None = None
_token: str = ""
_token_expires_at: float = 0.0


class GooglePlayNotConfigured(RuntimeError):
    """Ключ сервисного аккаунта не смонтирован или не разбирается."""


class GooglePlayError(RuntimeError):
    """API недоступен или ответил ошибкой."""


async def init_client() -> None:
    global _client
    if _client is not None:
        return
    _client = httpx.AsyncClient(timeout=settings.GOOGLE_PLAY_TIMEOUT_SECONDS)


async def close_client() -> None:
    global _client, _token, _token_expires_at
    if _client is not None:
        await _client.aclose()
    _client = None
    _token = ""
    _token_expires_at = 0.0


def is_configured() -> bool:
    return bool(
        settings.GOOGLE_PLAY_SERVICE_ACCOUNT_JSON and settings.GOOGLE_PLAY_PACKAGE_NAME
    )


def _service_account() -> dict[str, Any]:
    global _account
    if _account is not None:
        return _account
    if not is_configured():
        raise GooglePlayNotConfigured(
            "Сервисный аккаунт Google Play не настроен: нужны "
            "GOOGLE_PLAY_SERVICE_ACCOUNT_JSON и GOOGLE_PLAY_PACKAGE_NAME"
        )
    try:
        parsed = json.loads(settings.GOOGLE_PLAY_SERVICE_ACCOUNT_JSON)
    except ValueError as exc:
        # Частая ошибка деплоя: в секрет кладут путь к файлу вместо содержимого.
        raise GooglePlayNotConfigured(
            "GOOGLE_PLAY_SERVICE_ACCOUNT_JSON не разбирается как JSON: нужно "
            "СОДЕРЖИМОЕ файла сервисного аккаунта"
        ) from exc
    if not parsed.get("private_key") or not parsed.get("client_email"):
        raise GooglePlayNotConfigured(
            "В GOOGLE_PLAY_SERVICE_ACCOUNT_JSON нет private_key или client_email"
        )
    _account = parsed
    return _account


async def _access_token() -> str:
    """Access token сервисного аккаунта, с кешем на время его жизни."""
    global _token, _token_expires_at
    now = time.monotonic()
    if _token and now < _token_expires_at:
        return _token

    account = _service_account()
    issued = int(time.time())
    assertion = jwt.encode(
        {
            "iss": account["client_email"],
            "scope": _SCOPE,
            "aud": account["token_uri"],
            "iat": issued,
            "exp": issued + _TOKEN_TTL_SECONDS,
        },
        account["private_key"],
        algorithm="RS256",
    )

    if _client is None:
        await init_client()
    try:
        response = await _client.post(
            account["token_uri"],
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            },
        )
    except httpx.HTTPError as exc:
        raise GooglePlayError(f"Обмен на access token не удался: {exc!r}") from exc

    if response.status_code != 200:
        logger.warning(
            "Google Play: обмен на access token отказан | status=%s body=%s",
            response.status_code,
            response.text[:500],
        )
        raise GooglePlayError(f"Обмен на access token отказан: {response.status_code}")

    _token = response.json()["access_token"]
    _token_expires_at = now + _TOKEN_TTL_SECONDS - _TOKEN_REFRESH_MARGIN_SECONDS
    return _token


async def _call(method: str, path: str, bearer: str) -> httpx.Response:
    try:
        return await _client.request(
            method, f"{_API}{path}", headers={"Authorization": f"Bearer {bearer}"}
        )
    except httpx.HTTPError as exc:
        raise GooglePlayError(f"Google Play недоступен: {exc!r}") from exc


async def fetch_production_releases() -> list[dict[str, Any]]:
    """Список релизов продакшн-трека: `name`, `versionCodes`, `status`."""
    bearer = await _access_token()
    package = settings.GOOGLE_PLAY_PACKAGE_NAME

    if _client is None:
        await init_client()

    response = await _call("POST", f"/applications/{package}/edits", bearer)
    if response.status_code != 200:
        # 401 — токен, 403 — API выключен в проекте ИЛИ аккаунт не приглашён в
        # Play Console, 404 — другой package name. Чинятся по-разному, поэтому
        # тело идёт в лог целиком.
        logger.warning(
            "Google Play: не удалось открыть edit | status=%s body=%s",
            response.status_code,
            response.text[:500],
        )
        raise GooglePlayError(f"edits.insert ответил {response.status_code}")
    edit_id = response.json()["id"]

    try:
        response = await _call(
            "GET", f"/applications/{package}/edits/{edit_id}/tracks/production", bearer
        )
        if response.status_code != 200:
            logger.warning(
                "Google Play: не удалось прочитать трек | status=%s body=%s",
                response.status_code,
                response.text[:500],
            )
            raise GooglePlayError(f"tracks.get ответил {response.status_code}")
        return (response.json() or {}).get("releases") or []
    finally:
        # Брошенные edit'ы копятся и мешают релизному пайплайну, поэтому
        # удаление не должно зависеть от исхода чтения. Своя ошибка здесь только
        # логируется: ради неё терять уже прочитанный трек незачем.
        try:
            await _call("DELETE", f"/applications/{package}/edits/{edit_id}", bearer)
        except GooglePlayError as exc:
            logger.warning("Google Play: edit %s не удалён | %r", edit_id, exc)
