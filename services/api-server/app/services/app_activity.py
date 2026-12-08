"""Присутствие в приложении — по запросам, которые приложение и так делает.

Аудитория до сих пор считалась по событиям аналитики (показы, просмотры,
дочитывания): устройство «онлайн», если прислало хоть одно событие за окно.
Это активность, а не присутствие — человек, который открыл приложение и
листает экран без карточек, или ждёт ответа магазина в чате, в счёт не попадал,
а длительность пребывания не измерялась вовсе: событий «приложение открыто» и
«сессия закончилась» приложение не шлёт (аудиторные метрики отданы AppMetrica,
см. шапку routers/analytics.py).

Второй источник, который был под рукой всё это время, — сами HTTP-запросы.
Приложение ходит в api-server на каждом экране: лента, карточка, поиск ключа
Typesense, профиль, корзина. Каждый запрос несёт `X-Device-Id` (тот же UUID, что
в событиях аналитики) и заголовки `X-Platform` / `X-App-Version` / `X-City-Id`.
Этого достаточно, чтобы знать, что устройство живо в эту минуту, без единой
правки приложения и без нового события.

**Что уезжает и как.** Один «пинг» на устройство в минуту — в стрим
`analytics:app_activity`, а не по записи на запрос: экран с лентой делает
десяток запросов за секунду, и воркер аналитики тонул бы в повторах одного
факта. Дедупликация — `SET NX` по ключу (устройство, минута) с TTL в две
минуты; при недоступном Redis `set_nx` отвечает True (fail-open), и XADD тоже
не удаётся — запрос от этого не страдает, а минута просто не считается.

Пинг — не событие аналитики: у него нет сущности, действия и источника, и в
`events` он не попадает. Воркер пишет его в свою таблицу `app_activity`
(миграция 028 сервиса аналитики) и склеивает с событиями при подсчёте онлайна,
пиков и сессий: сессия — это ряд минут одного устройства с разрывами короче
получаса.

**Кто вызывает.** Два места, и оба нужны:

  * `AccessLogMiddleware` в main.py — по заголовку `X-Device-Id` на любом
    запросе. Это и есть присутствие; счётчик здесь не знает, чем занят экран,
    и знать ему незачем;
  * ручки приёма аналитики — по `device_id` из тела, потому что старые сборки
    шлют заголовок не везде, а событие с device_id внутри — это тоже «устройство
    живо». Повтор внутри минуты гасится тем же ключом.

**Откуда пинг знает аккаунт.** Сам `X-Device-Id` говорит только «устройство
живо»; «вошёл ли человек» — это `Authorization: Bearer`, который приложение
шлёт почти во все запросы. Разбирают его зависимости `get_mobile_*`
(routers/oauth.py), и они запоминают аккаунт в `request.state`. Но зависимость
есть у немногих ручек: карточка товара, статья, проект, видео и ключ поиска
токен не читают вовсе. А пинг один на минуту, и побеждает первый запрос —
вошедший человек, листающий карточки, уезжал бы пингом без аккаунта, а
следующий запрос той же минуты, уже с аккаунтом, гасился бы как повтор. Поэтому
там, где зависимость промолчала, middleware читает сессию по токену сам
(`account_from_bearer`): один `GET` в Redis на устройство в минуту, после
дедупликации. Просроченный или чужой токен — это «без входа», не ошибка.

Запись идёт fire-and-forget: ответ клиенту не ждёт Redis. Ссылки на задачи
держатся в модуле — asyncio хранит только слабые, и без этого задачу могли бы
собрать до выполнения (то же правило, что у Typesense-синка и ntfy).

**Что НЕ считается.** Веб-фронт заголовок `X-Device-Id` не шлёт, так что сайт
сюда не попадает по построению — отчёт про приложение, и это его единственный
фильтр. Админский предпросмотр лент (routers/admin_feed_preview.py) ходит в те
же ручки через ASGI и подставляет чужой `X-Device-Id`, чтобы увидеть выдачу
глазами устройства; он помечает запрос заголовком `X-Audience-Ignore`, и
такой запрос пингом не становится. Нагрузочный прогон (`X-Load-Test`) едет с
флагом `is_test`, и воркер его в аудиторию не включает — ровно как события.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from functools import partial

from fastapi import Request

from app.redis import SafeRedis
from app.services.oauth import MOBILE_SESSION_PREFIX
from app.utils import client_meta
from app.utils.logging import get_logger

logger = get_logger("services.app_activity")

STREAM = "analytics:app_activity"

# Заголовок устройства — тот же, что читают ленты и обращения из приложения.
DEVICE_HEADER = "X-Device-Id"
# Запрос, который не должен считаться присутствием: админский предпросмотр
# лент с подставленным device_id.
IGNORE_HEADER = "X-Audience-Ignore"

# Та же длина, что у лент (routers/products_feed.py) и обращений: один и тот же
# идентификатор не должен обрезаться в трёх местах по-разному.
MAX_DEVICE_ID_LEN = 64
_MIN_DEVICE_ID_LEN = 8
# UUID и его варианты без дефисов; что-то другое в заголовке — не устройство,
# а мусор, и в вечный ключ ему попадать незачем.
_DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")

# Минута, в которую устройство уже посчитано, повторно не публикуется. TTL
# длиннее минуты с запасом: ключ обязан дожить до конца своей минуты даже при
# расхождении часов двух процессов api-server.
_SEEN_TTL_SECONDS = 120
_SEEN_PREFIX = "audience:seen"

# Приблизительный потолок стрима — тот же, что у событий (routers/analytics.py):
# при лежащем воркере продюсер не даёт стриму распухать.
_STREAM_MAXLEN = 10_000

# Ссылки на fire-and-forget задачи: asyncio держит только слабые.
_tasks: set[asyncio.Task] = set()


def normalize_device_id(raw: str | None) -> str | None:
    """Идентификатор устройства из заголовка или None, если его нельзя считать.

    Пустое, слишком короткое, слишком длинное или с посторонними символами —
    None, а не обрезка: обрезанный id это другое устройство, и «одно
    устройство в двух строках» хуже, чем «не посчитали».
    """
    if not raw:
        return None
    value = raw.strip()
    if not (_MIN_DEVICE_ID_LEN <= len(value) <= MAX_DEVICE_ID_LEN):
        return None
    if not _DEVICE_ID_RE.match(value):
        return None
    return value


def minute_bucket(now: float) -> int:
    """Номер минуты от эпохи — ключ дедупликации."""
    return int(now) // 60


def seen_key(device_id: str, bucket: int) -> str:
    return f"{_SEEN_PREFIX}:{device_id}:{bucket}"


def build_fields(
    *,
    device_id: str,
    account_id: int | None,
    meta: dict[str, str],
    now: float,
) -> dict[str, str]:
    """Поля записи стрима. Всё — строки: так требует Redis Streams.

    Отсутствующие свойства не попадают в запись вовсе (как в client_meta.read):
    `platform=""` ничем не лучше отсутствия, а воркеру проще проверять наличие.
    """
    fields = {
        "device_id": device_id,
        "ts": str(int(now * 1000)),
    }
    if account_id is not None:
        fields["account_id"] = str(account_id)
    for key in ("platform", "app_version", "city_id", "is_load_test"):
        value = meta.get(key)
        if value:
            fields[key] = value
    return fields


Meta = dict[str, str] | Callable[[], dict[str, str]]
# Аккаунт известен сразу (зависимость auth, сессия ручки приёма) или
# выясняется по токену — тогда только для первого запроса минуты.
Account = int | None | Callable[[], Awaitable[int | None]]


async def touch(
    redis: SafeRedis,
    *,
    device_id: str,
    account_id: Account,
    meta: Meta,
    now: float | None = None,
) -> bool:
    """Отметить устройство живым в текущую минуту.

    Возвращает True, если пинг опубликован, False — если минута уже была
    посчитана. Ошибки Redis наружу не выходят: SafeRedis их глотает, а
    присутствие не стоит того, чтобы ломать запрос.

    `meta` может быть функцией: тогда свойства клиента разбираются только для
    первого запроса минуты. Разбор не бесплатен в логах — незнакомая платформа
    пишет WARNING (models/analytics_details.normalize), и в middleware это был
    бы WARNING на каждый запрос приложения, а не раз в минуту. `account_id`
    может быть функцией по той же причине: поход в Redis за сессией нужен
    одному запросу в минуту, а не каждому.
    """
    if now is None:
        now = time.time()
    bucket = minute_bucket(now)
    first = await redis.set_nx(seen_key(device_id, bucket), "1", ex=_SEEN_TTL_SECONDS)
    if not first:
        return False
    if callable(meta):
        meta = meta()
    if callable(account_id):
        account_id = await account_id()
    fields = build_fields(device_id=device_id, account_id=account_id, meta=meta, now=now)
    await redis.xadd(STREAM, fields, maxlen=_STREAM_MAXLEN)
    return True


def schedule_touch(
    redis: SafeRedis,
    *,
    device_id: str,
    account_id: Account,
    meta: Meta,
) -> None:
    """`touch` в фоне: ответ клиенту не ждёт Redis."""

    async def run() -> None:
        try:
            await touch(redis, device_id=device_id, account_id=account_id, meta=meta)
        except Exception as exc:  # noqa: BLE001 — присутствие не роняет ничего
            logger.warning("пинг присутствия не записан | device=%s error=%r", device_id, exc)

    task = asyncio.create_task(run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def remember_account(request: Request, account_id: int | None) -> None:
    """Запомнить мобильный аккаунт запроса для middleware.

    Через `request.state`, а не через ContextVar из utils/request_context:
    BaseHTTPMiddleware исполняет приложение в дочерней задаче, и значение
    ContextVar, выставленное внутри обработчика, наружу не возвращается. Словарь
    `scope["state"]` у обоих `Request` один и тот же.
    """
    if account_id is None:
        return
    request.state.mobile_account_id = account_id


def account_of(request: Request) -> int | None:
    """Мобильный аккаунт, если зависимость auth его запомнила."""
    value = request.scope.get("state", {}).get("mobile_account_id")
    return value if isinstance(value, int) else None


_BEARER = "bearer "


def bearer_token(request: Request) -> str | None:
    """Токен из `Authorization: Bearer …` или None."""
    raw = request.headers.get("Authorization") or ""
    if raw[: len(_BEARER)].lower() != _BEARER:
        return None
    return raw[len(_BEARER):].strip() or None


async def account_from_bearer(redis: SafeRedis, token: str) -> int | None:
    """Мобильный аккаунт по access-токену — тем же ключом, что `get_mobile_*`.

    Только чтение: прав этот поиск никому не даёт и ответ запроса не меняет,
    он лишь решает, в какую колонку отчёта попадёт устройство. Всё, что не
    похоже на сессию (ключа нет, не JSON, аккаунт не число), — «без входа».
    """
    raw = await redis.get(f"{MOBILE_SESSION_PREFIX}{token}")
    if not raw:
        return None
    try:
        session = json.loads(raw)
    except (TypeError, ValueError):
        return None
    value = session.get("oauth_account_id") if isinstance(session, dict) else None
    # bool — подкласс int, а True аккаунтом не является.
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def touch_from_request(request: Request) -> None:
    """Точка входа middleware: пинг по заголовку `X-Device-Id`, если он есть."""
    if request.headers.get(IGNORE_HEADER):
        return
    device_id = normalize_device_id(request.headers.get(DEVICE_HEADER))
    if device_id is None:
        return
    redis = getattr(request.app.state, "redis", None)
    if redis is None:
        return
    account: Account = account_of(request)
    if account is None:
        token = bearer_token(request)
        if token:
            # Зависимости auth у ручки не было, а токен приложение прислало.
            account = partial(account_from_bearer, redis, token)
    schedule_touch(
        redis,
        device_id=device_id,
        account_id=account,
        # Лениво: заголовки разбираются только для первого запроса минуты.
        # Заголовки лежат в scope и доступны после ответа, когда задача
        # выполняется.
        meta=lambda: client_meta.read(request),
    )
