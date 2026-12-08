"""Ручка «сообщить о проблеме» из мобильного приложения.

Один выстрел: текст, до двадцати фотографий и технические данные приезжают
одним `multipart/form-data`. Двухшаговая схема сайтовой поддержки (сначала
`POST /support/images` за ссылками, потом JSON с этими ссылками) здесь была бы
лишней: форма одноразовая, и на брошенном черновике в S3 оставались бы сироты,
которые никто не подберёт.

Авторизация опциональна (`get_mobile_session_optional`). Ровно поэтому ручка и
работает: жалоба «не могу войти» приходит именно тогда, когда войти нельзя.
С токеном к обращению привязывается аккаунт и его почта, без — только то, что
человек вписал сам.

Подпись HMAC обязательна, как у всего мобильного контура; тело она не
подписывает (только `ts`/`nonce`), так что multipart ей безразличен.

Техданные приезжают ЗАГОЛОВКАМИ целиком, в теле — только текст, почта и файлы.
Граница по автору значения: что набрал человек — в форме, что знает о себе
приложение — в заголовках. Пока она шла иначе, объяснить, почему модель
устройства в теле, а платформа в заголовке, было нечем, и рядом с
`X-App-Version` успело завестись второе написание той же величины.
"""
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from app.database import get_db_pool
from app.models.app_feedback import (
    MAX_BODY_LEN,
    MAX_DEVICE_ID_LEN,
    MAX_DEVICE_MODEL_LEN,
    MAX_EMAIL_LEN,
    MAX_OS_VERSION_LEN,
    FeedbackCreate,
    FeedbackCreated,
)
from app.repositories.app_feedback import AppFeedbackRepository
from app.repositories.oauth_identities import OAuthIdentityRepository
from app.routers.oauth import get_mobile_session_optional
from app.services.app_feedback import AppFeedbackService
from app.utils import client_meta
from app.utils.hmac_auth import verify_hmac_signature
from app.utils.rate_limit import limiter

router = APIRouter(prefix="/mobile", tags=["App Feedback (Mobile)"])

# Двадцать обращений в час с адреса. Ограничение не от целевого спама (его
# сдержал бы только счётчик в Redis), а от залипшей кнопки «отправить» и
# автоповтора на плохой связи: каждое обращение — это до двадцати заливок в S3.
RATE_LIMIT_FEEDBACK = "20/hour"


# Заголовки, которых нет у аналитики: там они не нужны (событию хватает
# платформы), а `client_meta.read` разбирает ровно общий для контура набор и
# уезжает в JSONB событий — класть туда модель устройства значило бы раздувать
# каждое событие ради одной ручки. Потолки — ширины колонок миграции 158.
#
# Значения обрезаются, а не отклоняются: длинный заголовок — это кривой клиент,
# а не повод потерять жалобу. Пустое после strip равно отсутствующему, поэтому
# ключ не заводится вовсе: NULL в колонке честнее пустой строки, которую в
# фильтре не отличить от заполненной.
_DEVICE_HEADERS = (
    ("os_version", "X-OS-Version", MAX_OS_VERSION_LEN),
    ("device_model", "X-Device-Model", MAX_DEVICE_MODEL_LEN),
    ("device_id", "X-Device-Id", MAX_DEVICE_ID_LEN),
)


def client_headers(request: Request) -> dict[str, str]:
    """Всё, что приложение рассказывает о себе, одним словарём. Зависимость.

    `client_meta.require` даёт общий для мобильного контура набор и требует
    версию с платформой; сюда добавляются три заголовка, которые есть только у
    этой ручки. Один словарь на выходе — чтобы сервис не разбирался, откуда
    приехало каждое значение, и чтобы добавление следующего сигнала не трогало
    сигнатуру эндпоинта.

    Заголовки HTTP декодируются как latin-1, поэтому `X-Device-Model` обязан
    быть ASCII. Для реальных моделей («iPhone 14 Pro», «Pixel 7») это не
    ограничение, но кириллица в имени устройства приедет мусором — на кодировку
    здесь никто не смотрит, значение просто пишется как есть.
    """
    meta = client_meta.require(request)
    for key, header, limit in _DEVICE_HEADERS:
        if value := (request.headers.get(header) or "").strip()[:limit]:
            meta[key] = value
    return meta


def get_app_feedback_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> AppFeedbackService:
    return AppFeedbackService(AppFeedbackRepository(pool), OAuthIdentityRepository(pool))


AppFeedbackServiceDep = Annotated[AppFeedbackService, Depends(get_app_feedback_service)]


def feedback_form(
    body: Annotated[str, Form(max_length=MAX_BODY_LEN, description="Описание проблемы")] = "",
    email: Annotated[
        str | None,
        Form(max_length=MAX_EMAIL_LEN,
             description="Адрес для ответа. Если не указан, берётся почта аккаунта"),
    ] = None,
) -> FeedbackCreate:
    """Поля формы → провалидированная модель.

    Поля перечислены здесь, а не отдаются FastAPI как `Annotated[FeedbackCreate,
    Form()]`: рядом с формой едут файлы, то есть тело состоит из двух
    параметров, и FastAPI перестаёт разворачивать модель в плоские поля —
    начинает ждать вложенный объект `data`. Правила проверки при этом остаются
    в модели в единственном экземпляре, а ошибка пересобирается в
    `RequestValidationError`, чтобы клиент получил привычный 422, а не 500.
    """
    try:
        return FeedbackCreate(body=body, email=email)
    except ValidationError as exc:
        raise RequestValidationError(
            exc.errors(include_url=False, include_context=False, include_input=False)
        ) from exc


@router.post("/feedback", status_code=201, response_model=FeedbackCreated)
@limiter.limit(RATE_LIMIT_FEEDBACK)
async def create_feedback(
    request: Request,
    service: AppFeedbackServiceDep,
    data: Annotated[FeedbackCreate, Depends(feedback_form)],
    files: list[UploadFile] = File(
        default_factory=list,
        description="Скриншоты (JPEG/PNG/WebP/GIF, до 20 файлов, до 20 МБ каждый)",
    ),
    meta: dict = Depends(client_headers),
    session: dict | None = Depends(get_mobile_session_optional),
    _: None = Depends(verify_hmac_signature),
):
    """Принять обращение о проблеме.

    Все технические значения берутся ЗАГОЛОВКАМИ (`client_headers`); в теле —
    текст, почта и файлы.

    Версия и платформа ОБЯЗАТЕЛЬНЫ (`client_meta.require` → 400), остальное — нет.
    Обращение без версии и платформы разбирается вслепую: первый вопрос к любой
    жалобе — «на какой версии и на чём», и задать его потом уже некому. Город,
    версия ОС, модель и device_id разбор не останавливают. Заголовки при этом не
    проставляются сами — основной Dio приложения их не ставит, — поэтому
    требование здесь единственное, что не даёт двум главным тихо потеряться:
    молчащую колонку в БД никто не заметит.
    """
    return await service.create_feedback(
        data=data,
        files=files,
        session=session,
        client_meta=meta,
    )
