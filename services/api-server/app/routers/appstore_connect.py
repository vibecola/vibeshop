"""Вебхук App Store Connect: `POST /api/appstoreconnect`.

Ручку зовёт Apple, а не наше приложение, поэтому здесь нет ни сессии, ни
мобильной HMAC-подписи: чужой сервис наши заголовки подписывать не умеет.
Авторизация — общий секрет, который задаётся при создании вебхука в кабинете
(Users and Access → Integrations → Webhooks) и которым Apple подписывает каждую
доставку.

**Подпись считается по СЫРОМУ телу.** Отсюда `await request.body()` вместо
разобранной моделью схемы: пересборка JSON меняет байты (порядок ключей,
пробелы, экранирование не-ASCII) и подпись перестаёт сходиться.

**Ответ 200 почти на всё.** Не-2xx попадает в кабинет Apple как Failed, а
ругаться там незачем: незнакомый тип события, Ping от кнопки Test, событие про
билд или ревью — всё это нормальная работа, просто писать нечего. Отказов два и
они разные:

  * **403** — подпись не сошлась или секрет не смонтирован. Ретраить нечего.
  * **503** — не отработала запись в БД. В отличие от постбэка AppMetrica здесь
    это не проглатывается: у Apple есть кнопка Resend с тем же event id, и
    Failed в списке доставок — единственное, по чему пропущенный релиз вообще
    можно заметить и переслать. Молчаливое 200 потеряло бы его навсегда.

**Хранилища у ручки нет.** Событие не складывается в таблицу: единственное, что
из него нужно, — номер вышедшей версии, и он идемпотентно ложится в уже
существующую строку `mydb.mobile_app_versions` (миграция 147). Дедуплицировать
повторную доставку тоже нечем и незачем — запись «та же версия» отсекается
сравнением «строго выше» в сервисе.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, status
from starlette.datastructures import Headers

from app.config import settings
from app.database import get_db_pool
from app.repositories.app_versions import AppVersionRepository
from app.services.app_versions import AppVersionService
from app.services.appstore_webhook import AppStoreWebhookService
from app.utils.logging import get_logger
from app.utils.token_compare import tokens_match

router = APIRouter(tags=["App Store Connect"])
logger = get_logger("routers.appstore_connect")

# Заголовок подписи. Имя X-Apple-Signature подтверждено живой доставкой (регистр
# заголовков в Starlette не важен). Соседнее написание оставлено на случай, если
# Apple когда-нибудь переименует заголовок: промах означал бы 403 на КАЖДОМ
# событии, то есть тихо неработающий вебхук.
_SIGNATURE_HEADERS = (
    "x-apple-signature",
    "x-apple-webhook-signature",
)

# Сколько байт тела писать в лог. Первые доставки нужны целиком — по ним
# уточняется схема payload (см. services/appstore_webhook.py), — но лог не
# должен раздуваться от неожиданно большого события.
_LOG_BODY_LIMIT = 4000


def _read_signature(headers: Headers) -> str:
    for name in _SIGNATURE_HEADERS:
        value = headers.get(name)
        if value and value.strip():
            return value.strip()
    return ""


def _signature_matches(body: bytes, secret: str, provided: str) -> bool:
    """Сошлась ли подпись доставки.

    Живая доставка приезжает как `hmacsha256=<hex>` — и на этом ручка спотыкалась:
    снимался только префикс `sha256=`, с которого `hmacsha256=` не начинается, так
    что с дайджестом сравнивалась строка вместе с префиксом и 403 получала каждая
    доставка, включая Ping от кнопки Test.

    Поэтому префикс снимается по общему правилу, а не по конкретному написанию:
    имя алгоритма до `=`, если после `=` что-то осталось. Оба условия нужны —
    без второго правило съело бы паддинг base64 (`...=`), оставив пустую строку.
    Принимаются оба представления HMAC-SHA256, hex и base64: защиту это не
    ослабляет, они считаются одним и тем же секретом, а промах по кодировке
    стоил бы ровно того же тихо неработающего вебхука.
    """
    head, sep, tail = provided.partition("=")
    if sep and tail and head.isalnum():
        provided = tail.strip()

    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256)
    if tokens_match(provided.lower(), digest.hexdigest()):
        return True
    return tokens_match(provided, base64.b64encode(digest.digest()).decode("ascii"))


def get_appstore_webhook_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> AppStoreWebhookService:
    return AppStoreWebhookService(AppVersionService(AppVersionRepository(pool)))


AppStoreWebhookServiceDep = Annotated[
    AppStoreWebhookService, Depends(get_appstore_webhook_service)
]


@router.post(
    "/appstoreconnect",
    status_code=status.HTTP_200_OK,
    summary="Вебхук App Store Connect о состоянии версии приложения",
    description=(
        "Вызывается App Store Connect по адресу, настроенному в кабинете Apple. "
        "Авторизация — HMAC-SHA256 по сырому телу заголовком `X-Apple-Signature`. "
        "Выпуск версии в App Store подставляет её номер в `latest_version` для "
        "iOS; остальные события принимаются и игнорируются."
    ),
)
async def appstore_connect_webhook(
    request: Request,
    service: AppStoreWebhookServiceDep,
) -> dict:
    secret = settings.APPSTORE_WEBHOOK_SECRET.strip()
    if not secret:
        # Секрет не смонтирован — ручка закрыта, а не открыта всем: HMAC с
        # пустым ключом прекрасно считается, и подпись сошлась бы у любого.
        logger.error("APPSTORE_WEBHOOK_SECRET не задан — вебхук отклонён")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Приём вебхуков App Store Connect не настроен",
        )

    body = await request.body()
    provided = _read_signature(request.headers)
    if not provided or not _signature_matches(body, secret, provided):
        # Имена заголовков — в лог: если Apple шлёт подпись под другим именем,
        # понять это можно только отсюда (значения заголовков не пишем, там
        # подпись).
        logger.warning(
            "App Store Connect: подпись не сошлась | headers=%s",
            sorted(request.headers.keys()),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Неверная подпись"
        )

    logger.info(
        "App Store Connect: доставка | %s",
        body[:_LOG_BODY_LIMIT].decode("utf-8", "replace"),
    )

    try:
        payload = json.loads(body)
    except ValueError:
        logger.warning("App Store Connect: тело не разобрать как JSON — пропуск")
        return {"status": "ignored"}
    if not isinstance(payload, dict):
        logger.warning("App Store Connect: тело не объект — пропуск")
        return {"status": "ignored"}

    try:
        result = await service.handle(payload)
    except Exception:
        # 503, а не 200: см. докстринг модуля — Failed в кабинете Apple и
        # кнопка Resend это единственный способ не потерять релиз.
        logger.exception("App Store Connect: обработка события не удалась")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Событие не обработано, повторите доставку",
        ) from None

    return {"status": result.action.value, "version": result.version}
