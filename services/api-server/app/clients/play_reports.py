"""Клиент отчётов Google Play: месячный CSV установок из бакета Cloud Storage.

**Установок нет ни в одном API Google.** Ни androidpublisher (он про треки и
релизы, см. clients/google_play.py), ни Play Developer Reporting API — там
только vitals: краши, ANR, медленный старт. Единственный программный источник
статистики установок — bulk reports, которые Play Console сама складывает в
бакет Cloud Storage с именем `pubsite_prod_<id аккаунта разработчика>` (у
старых аккаунтов — `pubsite_prod_rev_…`; у нашего такого бакета нет).

**Бакет не наш.** Владелец — Google, привязка — к аккаунту разработчика Play, а
не к проекту `erablagacicd`, из которого наш сервисный аккаунт. Поэтому листинг
бакетов проекта его не покажет никогда (403 `storage.buckets.list`), и имя
приходится держать настройкой: найти его самим неоткуда.

Права: тому же сервисному аккаунту, которым публикуются сборки, нужно отдельное
право «Download bulk reports» в Play Console. Права на публикацию для чтения
отчётов НЕ хватает — это разные галочки в разных разделах, и отказ выглядит
обычным 403 на объект.

**Файл в UTF-16.** Play пишет эти CSV с BOM в UTF-16, а не в UTF-8; прочитанный
как UTF-8 он рассыпается на нулевые байты между символами, и заголовок не
совпадёт ни с одной колонкой. Декодирование здесь, а не в разборе: это свойство
транспорта.
"""
from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote

import httpx
import jwt

from app.clients.google_play import (
    GooglePlayError,
    GooglePlayNotConfigured,
    _service_account,
)
from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("clients.play_reports")

_SCOPE = "https://www.googleapis.com/auth/devstorage.read_only"
_TOKEN_TTL_SECONDS = 3600
_TOKEN_REFRESH_MARGIN_SECONDS = 300

_token: str = ""
_token_expires_at: float = 0.0


class PlayReportNotFound(RuntimeError):
    """Файла за этот месяц в бакете нет.

    Это штатное состояние, а не сбой: отчёт за начавшийся месяц появляется не в
    первый его день, а данные отстают на сутки-двое. Отдельный класс нужен,
    чтобы тянучка молчала про такое и шумела про всё остальное.
    """


def is_configured() -> bool:
    """Ключ и имя бакета на месте. Порознь они бесполезны."""
    return bool(
        settings.GOOGLE_PLAY_SERVICE_ACCOUNT_JSON
        and settings.GOOGLE_PLAY_PACKAGE_NAME
        and settings.GOOGLE_PLAY_REPORTS_BUCKET
    )


async def _access_token(client: httpx.AsyncClient) -> str:
    """Access token под storage-scope, с кешем на время жизни.

    Свой, а не из `google_play`: там токен выписан под androidpublisher, и
    scope у Google зашит в сам токен — одним обе задачи не закрыть.
    """
    global _token, _token_expires_at
    now = time.monotonic()
    if _token and now < _token_expires_at:
        return _token

    account: dict[str, Any] = _service_account()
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

    try:
        response = await client.post(
            account["token_uri"],
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            },
        )
    except httpx.HTTPError as exc:
        raise GooglePlayError(f"Обмен на access token не удался: {exc!r}") from exc

    if response.status_code != 200:
        logger.error(
            "Play reports: обмен на access token отказан | status=%s body=%s",
            response.status_code,
            response.text[:500],
        )
        raise GooglePlayError(f"Обмен на access token отказан: {response.status_code}")

    _token = response.json()["access_token"]
    _token_expires_at = now + _TOKEN_TTL_SECONDS - _TOKEN_REFRESH_MARGIN_SECONDS
    return _token


def installs_object_name(month: str) -> str:
    """Путь файла внутри бакета. `month` — `YYYYMM`."""
    package = settings.GOOGLE_PLAY_PACKAGE_NAME
    return f"stats/installs/installs_{package}_{month}_overview.csv"


async def fetch_installs_csv(month: str) -> str:
    """Месячный отчёт установок как текст. `month` — `YYYYMM`.

    Внутри — строки по суткам, так что месяц качается целиком и перезаписывает
    свои дни: числа за последние сутки Play уточняет задним числом.
    """
    if not is_configured():
        raise GooglePlayNotConfigured(
            "Отчёты Google Play не настроены: нужны GOOGLE_PLAY_SERVICE_ACCOUNT_JSON, "
            "GOOGLE_PLAY_PACKAGE_NAME и GOOGLE_PLAY_REPORTS_BUCKET"
        )

    obj = installs_object_name(month)
    url = (
        f"https://storage.googleapis.com/storage/v1/b/"
        f"{settings.GOOGLE_PLAY_REPORTS_BUCKET}/o/{quote(obj, safe='')}?alt=media"
    )

    async with httpx.AsyncClient(timeout=settings.GOOGLE_PLAY_TIMEOUT_SECONDS) as client:
        bearer = await _access_token(client)
        try:
            response = await client.get(
                url, headers={"Authorization": f"Bearer {bearer}"}
            )
        except httpx.HTTPError as exc:
            raise GooglePlayError(f"Бакет отчётов недоступен: {exc!r}") from exc

    if response.status_code == 404:
        raise PlayReportNotFound(f"Отчёта за {month} в бакете нет: {obj}")
    if response.status_code != 200:
        # 403 тут почти всегда одно: сервисному аккаунту не выдали право
        # «Download bulk reports». Тело в лог целиком — оно называет и объект,
        # и аккаунт, а по одному коду их не различить.
        logger.error(
            "Play reports: отказ на объект | status=%s obj=%s body=%s",
            response.status_code,
            obj,
            response.text[:500],
        )
        raise GooglePlayError(
            f"Бакет отчётов ответил {response.status_code} на {obj}"
        )

    # BOM у UTF-16 несёт порядок байт, поэтому декодируем как `utf-16`, а не
    # `utf-16-le`: иначе метка порядка станет первым «символом» заголовка.
    raw = response.content
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")
