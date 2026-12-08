"""Услуги компании: выезд дизайнера, замер, ремонт под ключ.

Списки типов, форматов цены и единиц — `StrEnum` плюс словари подписей.
Подписи отдаются кабинету и приложению ручкой `GET /company-services/meta`,
как `ACTION_TITLES` у журнала: вторая раскладка в React разошлась бы с
первой. Дизайн: docs/plans/2026-09-25-company-services-design.md.
"""

import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, computed_field, field_validator, model_validator

from app.utils.short_code import build_share_url, encode_id

MAX_SERVICES = 20
NAME_MAX = 120
DESCRIPTION_MAX = 600


class ServiceKind(StrEnum):
    """Тип услуги. Даёт единообразные карточки и фильтр в приложении на
    будущее; свободное название остаётся названием."""

    CONSULTATION = "consultation"
    MEASUREMENT = "measurement"
    DESIGN = "design"
    # Код остался от первой подписи («Пошив…»): пользователь его не видит, а
    # смена кода — это UPDATE по строкам ради красоты слова в базе.
    TAILORING = "tailoring"
    INSTALLATION = "installation"
    REPAIR = "repair"
    LANDSCAPING = "landscaping"
    OTHER = "other"


# Порядок словаря — порядок в выпадающем списке кабинета.
SERVICE_KIND_TITLES: dict[str, str] = {
    ServiceKind.CONSULTATION: "Консультация",
    ServiceKind.MEASUREMENT: "Выезд и замер",
    ServiceKind.DESIGN: "Дизайн-проект",
    ServiceKind.TAILORING: "Изготовление на заказ",
    ServiceKind.INSTALLATION: "Монтаж и установка",
    ServiceKind.REPAIR: "Ремонт и отделка",
    ServiceKind.LANDSCAPING: "Благоустройство и озеленение",
    ServiceKind.OTHER: "Другое",
}

# Что относится к типу — вторая строка в выпадающем списке кабинета. Тип
# выбирает компания, и «Изготовление на заказ» без примеров мебельщик и
# швея читают по-разному.
SERVICE_KIND_HINTS: dict[str, str] = {
    ServiceKind.CONSULTATION: "Совет по выбору в салоне, по телефону или видеосвязи",
    ServiceKind.MEASUREMENT: "Выезд к клиенту: замер, образцы, расчёт на месте",
    ServiceKind.DESIGN: "Проект интерьера, участка или текстиля",
    ServiceKind.TAILORING: "Кухни, шкафы, шторы, ковка по размерам клиента",
    ServiceKind.INSTALLATION: "Монтаж, установка и подключение",
    ServiceKind.REPAIR: "Ремонт под ключ, отделка, реставрация",
    ServiceKind.LANDSCAPING: "Газон, посадки, дорожки, полив",
    ServiceKind.OTHER: "Всё, что не подходит под типы выше",
}


class ServicePriceType(StrEnum):
    """Формат цены. Число есть только у `fixed` и `from`."""

    FREE = "free"
    FIXED = "fixed"
    FROM = "from"
    ON_REQUEST = "on_request"


SERVICE_PRICE_TYPE_TITLES: dict[str, str] = {
    ServicePriceType.FREE: "Бесплатно",
    ServicePriceType.FIXED: "Фиксированная цена",
    ServicePriceType.FROM: "Цена от",
    ServicePriceType.ON_REQUEST: "Цена по запросу",
}


class ServiceUnit(StrEnum):
    """За что взята цена. Только при числовой цене."""

    VISIT = "visit"
    SQM = "sqm"
    METER = "meter"
    HOUR = "hour"
    PIECE = "piece"
    OBJECT = "object"
    PROJECT = "project"


SERVICE_UNIT_TITLES: dict[str, str] = {
    ServiceUnit.VISIT: "за выезд",
    ServiceUnit.SQM: "за м²",
    ServiceUnit.METER: "за пог. м",
    ServiceUnit.HOUR: "за час",
    ServiceUnit.PIECE: "за шт.",
    ServiceUnit.OBJECT: "за объект",
    ServiceUnit.PROJECT: "за проект",
}

_PRICED = {ServicePriceType.FIXED, ServicePriceType.FROM}

MAX_PHOTOS = 8
PRICE_NOTE_MAX = 200
DURATION_MAX = 80
LEAD_TIME_MAX = 80
AREA_MAX = 120
WARRANTY_MAX_MONTHS = 120
INCLUDED_MAX = 10
INCLUDED_ITEM_MAX = 120
STEPS_MAX = 8
STEP_ITEM_MAX = 80
MAX_CITIES = 50


class ServiceImage(BaseModel):
    """Фото услуги: оригинал и превью, как их вернула ручка загрузки.

    Адреса проверяет сервис (`_check_images`): принимаются только свои, из
    папки company-services/ бакета, и превью обязано быть превью этого же
    оригинала. Иначе в карточку компании можно было бы вписать чужой файл.
    """

    url: str = Field(..., max_length=1000)
    thumbnail_url: str = Field(..., max_length=1000)


def _clean_list(values: list[str], item_max: int, what: str) -> list[str]:
    """Пустые строки — остаток незаполненной формы, их молча убираем."""
    cleaned = [v.strip() for v in values if v and v.strip()]
    for value in cleaned:
        if len(value) > item_max:
            raise ValueError(f"{what}: не длиннее {item_max} символов")
    return cleaned


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip() or None


class CompanyServiceIn(BaseModel):
    """Тело создания и сохранения одной услуги (`POST`, `PUT …/services/{id}`).

    Сохранение — целиком, как форма: поле, которого нет в теле, становится
    пустым. Страница услуги в кабинете всегда отправляет все поля.
    """

    kind: ServiceKind = Field(ServiceKind.OTHER, description="Тип услуги")
    name: str = Field(..., min_length=1, max_length=NAME_MAX, description="Название услуги")
    description: str | None = Field(None, max_length=DESCRIPTION_MAX, description="Об услуге")
    price_type: ServicePriceType = Field(ServicePriceType.ON_REQUEST, description="Формат цены")
    price_rub: int | None = Field(None, gt=0, le=100_000_000, description="Цена в рублях")
    unit: ServiceUnit | None = Field(None, description="За что цена")
    price_note: str | None = Field(
        None, max_length=PRICE_NOTE_MAX, description="Условия цены: «при заказе от 30 000 ₽»"
    )
    images: list[ServiceImage] = Field(
        default_factory=list, max_length=MAX_PHOTOS, description="Фото, первое станет обложкой"
    )
    duration: str | None = Field(None, max_length=DURATION_MAX, description="Сколько длится")
    lead_time: str | None = Field(None, max_length=LEAD_TIME_MAX, description="Срок выполнения")
    area: str | None = Field(None, max_length=AREA_MAX, description="Где работают")
    warranty_months: int | None = Field(
        None, ge=1, le=WARRANTY_MAX_MONTHS, description="Гарантия, месяцев"
    )
    included: list[str] = Field(default_factory=list, description="Что входит, по пункту")
    steps: list[str] = Field(default_factory=list, description="Как проходит, по этапу")
    is_published: bool = Field(
        False, description="Показывать в приложении; черновик видит только компания"
    )
    city_ids: list[int] | None = Field(
        None,
        description="Только эти города; null значит как у компании",
    )
    is_online: bool = Field(False, description="Оказывается дистанционно, доступна везде")

    @field_validator("city_ids")
    @classmethod
    def _cities(cls, value: list[int] | None) -> list[int] | None:
        # Пустой список — это «не выбрано ни одного», то есть «как у компании»:
        # услуги, недоступной нигде, не бывает — для этого есть черновик.
        if not value:
            return None
        unique = list(dict.fromkeys(value))
        if len(unique) > MAX_CITIES:
            raise ValueError(f"Не больше {MAX_CITIES} городов")
        return unique

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Название услуги не может быть пустым")
        return value

    @field_validator("description", "price_note", "duration", "lead_time", "area")
    @classmethod
    def _optional_text(cls, value: str | None) -> str | None:
        return _blank_to_none(value)

    @field_validator("included")
    @classmethod
    def _included(cls, value: list[str]) -> list[str]:
        cleaned = _clean_list(value, INCLUDED_ITEM_MAX, "Пункт «Что входит»")
        if len(cleaned) > INCLUDED_MAX:
            raise ValueError(f"В «Что входит» не больше {INCLUDED_MAX} пунктов")
        return cleaned

    @field_validator("steps")
    @classmethod
    def _steps(cls, value: list[str]) -> list[str]:
        cleaned = _clean_list(value, STEP_ITEM_MAX, "Этап")
        if len(cleaned) > STEPS_MAX:
            raise ValueError(f"Этапов не больше {STEPS_MAX}")
        return cleaned

    @model_validator(mode="after")
    def _price_matches_type(self):
        priced = self.price_type in _PRICED
        if priced and self.price_rub is None:
            raise ValueError("Укажите цену или выберите «Бесплатно» / «Цена по запросу»")
        if not priced:
            # Число при «бесплатно» и «по запросу» — не ошибка формы, а
            # остаток от переключения типа: молча убираем.
            self.price_rub = None
            self.unit = None
        return self


class CompanyServiceResponse(BaseModel):
    id: int
    company_id: int
    kind: ServiceKind
    name: str
    description: str | None = None
    price_type: ServicePriceType
    price_rub: int | None = None
    unit: ServiceUnit | None = None
    price_note: str | None = None
    images: list[ServiceImage] = []
    duration: str | None = None
    lead_time: str | None = None
    area: str | None = None
    warranty_months: int | None = None
    included: list[str] = []
    steps: list[str] = []
    is_published: bool = False
    city_ids: list[int] | None = None
    is_online: bool = False
    position: int
    created_at: datetime.datetime
    updated_at: datetime.datetime

    # Из id, как у товара и видео: код не хранится и не меняется при правке.
    # Ссылка открывает `GET /company-services/{service_ref}` в приложении.
    @computed_field
    @property
    def share_code(self) -> str | None:
        return encode_id(self.id)

    @computed_field
    @property
    def share_url(self) -> str | None:
        return build_share_url("service", self.id)


class ServiceCompanyBrief(BaseModel):
    """Шапка «чья услуга» на экране, открытом по ссылке. Контакты и остальное —
    карточкой компании по `id`, второй копией их здесь не держим."""

    id: int
    name: str
    logo_thumbnail: str | None = None

    @computed_field
    @property
    def share_url(self) -> str | None:
        return build_share_url("company", self.id)


class CompanyServiceDetail(CompanyServiceResponse):
    """Одна услуга для приложения: `GET /company-services/{service_ref}`."""

    company: ServiceCompanyBrief


class ServiceImageUploaded(BaseModel):
    url: str
    thumbnail_url: str


class CompanyServicesMeta(BaseModel):
    """Справочники с подписями и лимиты — для кабинета, админки и приложения."""

    max_services: int = MAX_SERVICES
    name_max: int = NAME_MAX
    description_max: int = DESCRIPTION_MAX
    max_photos: int = MAX_PHOTOS
    price_note_max: int = PRICE_NOTE_MAX
    duration_max: int = DURATION_MAX
    lead_time_max: int = LEAD_TIME_MAX
    area_max: int = AREA_MAX
    warranty_max_months: int = WARRANTY_MAX_MONTHS
    included_max: int = INCLUDED_MAX
    included_item_max: int = INCLUDED_ITEM_MAX
    steps_max: int = STEPS_MAX
    step_item_max: int = STEP_ITEM_MAX
    max_cities: int = MAX_CITIES
    kinds: list[dict[str, str]]
    price_types: list[dict[str, str]]
    units: list[dict[str, str]]


def services_meta() -> CompanyServicesMeta:
    return CompanyServicesMeta(
        kinds=[
            {"value": k, "title": t, "hint": SERVICE_KIND_HINTS[k]}
            for k, t in SERVICE_KIND_TITLES.items()
        ],
        price_types=[{"value": k, "title": t} for k, t in SERVICE_PRICE_TYPE_TITLES.items()],
        units=[{"value": k, "title": t} for k, t in SERVICE_UNIT_TITLES.items()],
    )


def service_price_label(price_type: str, price_rub: int | None, unit: str | None) -> str:
    """«Бесплатно», «от 1 500 ₽ за выезд», «3 000 ₽», «Цена по запросу».

    Одна раскладка на сервер, кабинет и приложение — правило показа описано в
    docs/mobile-company-services-api.md и повторяется там словами, не кодом.
    """
    if price_type == ServicePriceType.FREE:
        return "Бесплатно"
    if price_type == ServicePriceType.ON_REQUEST or price_rub is None:
        return "Цена по запросу"
    number = f"{price_rub:,}".replace(",", " ")
    text = f"от {number} ₽" if price_type == ServicePriceType.FROM else f"{number} ₽"
    if unit:
        text += f" {SERVICE_UNIT_TITLES.get(unit, unit)}"
    return text
