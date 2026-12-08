"""Модели обращений «сообщить о проблеме» из мобильного приложения.

Переписки здесь нет: приложение присылает текст с фотографиями, поддержка
отвечает почтой, если адрес известен. Поэтому и статуса всего два — «новое» и
«отвечено», — а не жизненный цикл тикета из support.tickets.

Откуда берутся технические поля: ВСЕ до единого едут заголовками (`X-Platform`,
`X-App-Version`, `X-City-Id`, `X-OS-Version`, `X-Device-Model`, `X-Device-Id`;
разбор в `app/utils/client_meta.py` и `routers/app_feedback.py`). В теле формы
остаётся только то, что человек набрал сам: текст и адрес для ответа.

Граница проведена по автору значения, а не по удобству: раньше половина
техданных ехала заголовками, половина полями, и объяснить, почему модель
устройства в теле, а платформа в заголовке, было нечем. Побочный эффект той
границы — второе написание одного значения: `build_number` в теле рядом с
`X-App-Version` в заголовке. Теперь такое место завести негде.
"""
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, EmailStr, Field, field_validator

# Потолки строк. Тела — 5000: это форма жалобы, а не статья; всё, что длиннее,
# в разборе всё равно не читают. Остальные повторяют ширины колонок миграции 158.
MAX_BODY_LEN = 5000
MAX_EMAIL_LEN = 255
# Ниже — ширины колонок для значений, которые приезжают заголовками. Обрезка по
# ним обязательна: заголовок длиннее колонки уронил бы INSERT пятисоткой.
MAX_OS_VERSION_LEN = 32
MAX_DEVICE_MODEL_LEN = 64
MAX_DEVICE_ID_LEN = 255

# Двадцать фотографий на обращение. Ограничение не столько от злого умысла
# (ручка подписана HMAC и лимитирована по IP), сколько от случайного «выделить
# всю галерею»: каждый файл — это обработка PIL и заливка в S3 внутри запроса.
MAX_IMAGES = 20


class FeedbackStatus(StrEnum):
    NEW = "new"
    RESOLVED = "resolved"


class FeedbackCreate(BaseModel):
    """Тело формы: только то, что написал человек. Приходит multipart-ом с файлами."""

    body: str = Field(min_length=1, max_length=MAX_BODY_LEN)
    email: EmailStr | None = Field(default=None, max_length=MAX_EMAIL_LEN)

    @field_validator("body")
    @classmethod
    def _body_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Опишите проблему")
        return value

    @field_validator("email", mode="before")
    @classmethod
    def _blank_to_none(cls, value):
        """Пустая строка из формы — это отсутствие значения, а не значение.

        HTML-форма и multipart мобильного клиента шлют незаполненное поле как
        `""`, а `EmailStr` на пустой строке падает с ошибкой формата — то есть
        без этого «почту не указали» выглядело бы как «почта кривая».
        """
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class FeedbackMedia(BaseModel):
    url: str
    thumbnail_url: str | None = None


class FeedbackCreated(BaseModel):
    """Ответ на отправку: подтверждение приёма, не карточка обращения.

    Отдавать содержимое обратно незачем — клиент его только что отправил, а
    ничего, кроме номера, ему не пригодится (номер называют в переписке).
    """

    id: int
    created_at: datetime


class FeedbackItem(BaseModel):
    """Обращение в списке админки. Отдельной карточки нет: список её и есть."""

    id: int
    status: FeedbackStatus
    body: str
    email: str | None = None
    account_id: int | None = None
    platform: str | None = None
    os_version: str | None = None
    app_version: str | None = None
    build_number: str | None = None
    device_model: str | None = None
    device_id: str | None = None
    city_id: int | None = None
    resolved_at: datetime | None = None
    resolved_by: int | None = None
    created_at: datetime
    media: list[FeedbackMedia] = Field(default_factory=list)


class FeedbackListResponse(BaseModel):
    items: list[FeedbackItem] = Field(default_factory=list)
    total: int = 0
    limit: int = 50
    offset: int = 0


class FeedbackStatusUpdate(BaseModel):
    status: FeedbackStatus
