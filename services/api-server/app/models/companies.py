
import datetime
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.company_services import CompanyServiceResponse
from app.models.mixins import AbsoluteUrlsMixin

# Разрешённые символы форматирования в номере: цифры, пробел, +, -, (), точка
_PHONE_ALLOWED_RE = re.compile(r"^[\d\s()+\-.]+$")


class WorkHours(BaseModel):
    """График работы компании"""
    model_config = ConfigDict(populate_by_name=True)

    days: list[int] = Field(..., description="Рабочие дни (0=Пн, 1=Вт, ..., 6=Вс)")
    from_: str | None = Field(None, alias="from", description="Начало рабочего дня (HH:MM)")
    to: str | None = Field(None, description="Конец рабочего дня (HH:MM)")


# --- Company Schemas ---
class CompanyCreate(BaseModel):
    """Модель для создания компании"""
    name: str = Field(..., min_length=3, max_length=50, description="Название компании")
    is_nationwide: bool = Field(False, description="Работает ли по всей России")


class AddressUpdate(BaseModel):
    """Адрес с координатами. Используется для филиалов.

    Координаты обычно из подсказки DaData, но у адреса без них (qc_geo 5 —
    придорожные «км», дома вне ФИАС) кабинет даёт ввести точку руками, поэтому
    границы проверяются здесь: NaN/inf или широта 200 дошли бы до PostGIS.
    """
    value: str = Field(..., max_length=500, description="Строка адреса")
    lat: float = Field(..., ge=-90, le=90, description="Широта")
    lon: float = Field(..., ge=-180, le=180, description="Долгота")


class CompanyUpdate(BaseModel):
    """Модель для обновления компании"""
    name: str | None = Field(None, min_length=3, max_length=50, description="Название компании")
    description: str | None = Field(None, max_length=1000, description="Описание компании")
    about: str | None = Field(
        None, max_length=500, description="Краткое описание для секции «О компании» (до 500 символов)"
    )
    logo: str | None = Field(None, max_length=255, description="URL логотипа")
    logo_thumbnail: str | None = Field(None, max_length=255, description="URL миниатюры логотипа")
    is_nationwide: bool | None = Field(None, description="Работает ли по всей России")
    is_published: bool | None = Field(None, description="Показывать ли компанию публично")
    work_hours: WorkHours | None = Field(None, description="График работы")
    city_ids: list[int] | None = Field(None, description="Список ID городов")
    order_email_notifications: bool | None = Field(
        None, description="Присылать письмо о новом заказе на почту владельца компании"
    )


class CompanyAdminUpdate(CompanyUpdate):
    """Обновление компании администратором.

    `is_verified` и `is_active` живут только здесь: это флаги доверия, их
    выставляет площадка, а не владелец компании. В пользовательской
    `CompanyUpdate` их нет вовсе, чтобы поле не могло доехать до SQL —
    раньше сервис обнулял их через `model_copy`, а `exclude_unset` всё равно
    отдавал их в UPDATE как NULL (отсюда 500 вместо 403).
    """
    is_active: bool | None = Field(None, description="Активна ли компания")
    is_verified: bool | None = Field(None, description="Верифицирована ли компания (только для администратора)")


class CompanyLogoFile(BaseModel):
    """Логотип, загруженный в бакет, но ещё не поставленный компании.

    Форма грузит файл сразу при выборе (`POST .../logo/upload`) и присылает эти
    адреса при сохранении (`PUT .../logo`): «Отмена» не должна оставлять новый
    логотип на сайте.
    """
    logo_url: str = Field(..., max_length=255)
    logo_thumbnail: str = Field(..., max_length=255)


class CompanyContactResponse(BaseModel):
    """Ответ с данными контакта компании"""
    id: int
    company_id: int
    name: str
    value: str
    created_at: datetime.datetime


# --- Branch (точка/филиал) Schemas ---
class CompanyBranchCreate(BaseModel):
    """Модель создания филиала (точки) компании.

    Город не указывается: сервер выводит его из координат адреса.
    """
    name: str | None = Field(None, max_length=100, description="Название точки (например «Главный офис»)")
    address: AddressUpdate = Field(..., description="Адрес точки с координатами")


class CompanyBranchUpdate(BaseModel):
    """Модель обновления филиала (частичное). Смена адреса пересчитывает город."""
    name: str | None = Field(None, max_length=100, description="Название точки")
    address: AddressUpdate | None = Field(None, description="Адрес точки с координатами")


class CompanyBranchResponse(BaseModel):
    """Ответ с данными филиала"""
    id: int
    company_id: int
    city_id: int | None = Field(None, description="Город точки (вычислен по координатам, NULL — вне городов)")
    city_name: str | None = None
    name: str | None = None
    address: str | None = None
    address_lat: float | None = None
    address_lon: float | None = None
    created_at: datetime.datetime


class CompanyBranchNearbyResponse(CompanyBranchResponse):
    """Филиал с расстоянием до точки отсчёта (для выдачи ближайших точек).

    `distance_km` заполнено, когда переданы координаты пользователя (расстояние
    до него) либо `city_id` (расстояние до центра города). Без того и другого
    отдаём все филиалы компании и расстояние остаётся null.
    """
    distance_km: float | None = Field(
        None, description="Расстояние до пользователя или центра города, км (округлено до сотых)"
    )


# --- Phone Schemas ---
class CompanyPhoneItem(BaseModel):
    """Один телефон в теле запроса. Заполнено максимум одно из branch_id / city_id.

    branch_id → номер конкретной точки; city_id → общий номер на город;
    оба пусты → общий номер компании (в т.ч. для «по всей России»).
    """
    value: str = Field(..., min_length=1, max_length=30, description="Номер телефона")
    name: str | None = Field(None, max_length=100, description="Подпись номера (например «Отдел продаж»)")
    branch_id: int | None = Field(None, description="ID филиала (уровень «филиал»)")
    city_id: int | None = Field(None, description="ID города (уровень «город»)")

    @field_validator("value")
    @classmethod
    def _validate_phone(cls, v: str) -> str:
        v = v.strip()
        if not _PHONE_ALLOWED_RE.match(v):
            raise ValueError("Номер телефона содержит недопустимые символы")
        digits = re.sub(r"\D", "", v)
        if not (10 <= len(digits) <= 15):
            raise ValueError("Некорректный номер телефона")
        return v


class CompanyPhonesReplace(BaseModel):
    """Тело запроса для полной замены телефонов компании"""
    phones: list[CompanyPhoneItem] = Field(default_factory=list, description="Новый список телефонов")


class CompanyFeedFeatured(BaseModel):
    """Товары, которые компания выбрала для первого показа в ленте каталога.

    Порядок не важен: из выбранных лента берёт случайный, попавший в открытый
    раздел. Пустой список снимает выбор — тогда берётся случайный товар компании.
    """
    product_ids: list[int] = Field(default_factory=list, description="ID товаров компании")


class CompanyPhoneResponse(BaseModel):
    """Ответ с данными телефона"""
    id: int
    company_id: int
    value: str
    name: str | None = None
    branch_id: int | None = None
    city_id: int | None = None
    city_name: str | None = None
    created_at: datetime.datetime


class CompanyResponse(AbsoluteUrlsMixin, BaseModel):
    """Модель ответа компании с абсолютными URL"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    share_url: str | None = None
    login: str | None = None  # Логин связанного пользователя — только в ответе админу
    login_email: str | None = None  # Email для входа связанного пользователя — только админу
    # Аккаунт владельца удалён (грейс) и удалён окончательно — только админу:
    # по ним карточка показывает «Восстановить» вместо «Удалить».
    account_deleted_at: datetime.datetime | None = None
    account_anonymized_at: datetime.datetime | None = None
    # Токен партнёрской ссылки AppMetrica (?ref=) — тоже только в ответе
    # админу: см. get_by_id в repositories/companies.py. У публичных ручек
    # колонка не выбирается вовсе, поэтому здесь приезжает None.
    ref_token: str | None = None
    description: str | None = None
    about: str | None = None
    logo: str | None = None
    logo_thumbnail: str | None = None
    is_active: bool
    is_nationwide: bool
    is_published: bool
    is_verified: bool
    priority_rank: int | None = None
    # Умолчание true повторяет DEFAULT колонки (миграция 153): пока миграция не
    # применена, кабинет должен видеть уведомления включёнными, а не выключенными.
    order_email_notifications: bool = True
    user_id: int
    work_days: list[int] | None = None
    work_hours_from: datetime.time | str | None = None
    work_hours_to: datetime.time | str | None = None
    cities: list[dict] = []
    contacts: list[CompanyContactResponse] = []
    branches: list[CompanyBranchResponse] = []
    phones: list[CompanyPhoneResponse] = []
    # Услуги (выезд дизайнера, замер, ремонт): app/models/company_services.py.
    services: list[CompanyServiceResponse] = []
