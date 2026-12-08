from datetime import date, datetime, time, timedelta
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.models.master_works import PRICE_MAX, PRICING_NOTE_MAX, MasterWorkGroup
from app.models.mixins import AbsoluteUrlsMixin
from app.utils.availability import BUSY_UNTIL_MAX_DAYS, moscow_today


class SpecialistProjectItem(AbsoluteUrlsMixin, BaseModel):
    """Краткая карточка проекта специалиста в детальном ответе"""
    id: int
    name: str
    type: str
    is_idea: bool
    thumbnail_url: str | None = None
    created_at: datetime


class SpecialistVideoItem(BaseModel):
    """Ролик специалиста в публичной карточке.

    hls_master_url здесь нет: плеер открывается через
    GET /video-posts/{id}/playlist.
    """
    id: int
    title: str | None = None
    description: str | None = None
    poster_url: str | None = None
    duration_seconds: int | None = None
    width: int | None = None
    height: int | None = None
    share_url: str | None = None
    created_at: datetime


# --- City Schemas ---

class CityResponse(BaseModel):
    id: int
    name: str


class CitiesSetRequest(BaseModel):
    city_ids: list[int] = Field(..., description="Список ID городов")


# --- Segment Schemas ---

class SegmentResponse(BaseModel):
    id: int
    slug: str
    name: str
    sort_order: int = 0


class SegmentCreate(BaseModel):
    """Тело запроса для создания сегмента (премиум/бизнес/стандарт и т.п.)"""
    name: str = Field(..., min_length=1, max_length=120, description="Название сегмента")
    sort_order: int | None = Field(None, ge=0)


class SegmentUpdate(BaseModel):
    """Тело запроса для переименования сегмента."""

    name: str = Field(..., min_length=1, max_length=120, description="Новое название сегмента")


class SegmentReorderItem(BaseModel):
    id: int = Field(..., ge=1)
    sort_order: int = Field(..., ge=0)


class SegmentIdsSetRequest(BaseModel):
    segment_ids: list[int] = Field(..., description="Список ID сегментов")


class PriorityRankSetRequest(BaseModel):
    """Кураторский порядок выдачи: порядок id в массиве = порядок выдачи (ранг = index+1)"""
    ids: list[int] = Field(..., description="ID в желаемом порядке выдачи (первый — самый верх)")


# --- Enums ---

class SpecialistRole(str, Enum):
    EXPERT = "expert"
    MASTER = "master"


class AvailabilityStatus(str, Enum):
    """Что мастер поставил сам. Что видит клиент — `AvailabilityState`."""
    AVAILABLE = "available"
    BUSY = "busy"
    NOT_ACCEPTING = "not_accepting"


class AvailabilityState(str, Enum):
    """Состояние занятости, вычисленное из статуса, даты и давности подтверждения."""
    AVAILABLE = "available"
    BUSY_SOON = "busy_soon"
    UNCONFIRMED = "unconfirmed"
    BUSY = "busy"
    NOT_ACCEPTING = "not_accepting"


# --- Availability Schemas ---

class AvailabilityResponse(BaseModel):
    """Занятость мастера. У эксперта в карточке стоит `null`."""
    state: AvailabilityState
    status: AvailabilityStatus
    busy_until: date | None = None
    # Когда мастер нажимал кнопку и до какого дня это действует — только ему
    # самому и админу: клиенту важно состояние, а не дисциплина мастера.
    confirmed_at: datetime | None = None
    confirm_by: date | None = None


class AvailabilityUpdate(BaseModel):
    """Запись статуса. Повтор того же статуса — это и есть подтверждение."""
    status: AvailabilityStatus
    busy_until: date | None = Field(None, description="Обязательна при status=busy")

    @model_validator(mode="after")
    def _date_matches_status(self) -> "AvailabilityUpdate":
        if self.status != AvailabilityStatus.BUSY:
            # Дата у «свободен» — не ошибка формы, а хвост от прежнего выбора:
            # молча отбрасываем, а не отказываем человеку в смене статуса.
            self.busy_until = None
            return self
        if self.busy_until is None:
            raise ValueError("Укажите, до какого числа вы заняты")
        today = moscow_today()
        if self.busy_until < today:
            raise ValueError("Дата уже прошла")
        if self.busy_until > today + timedelta(days=BUSY_UNTIL_MAX_DAYS):
            raise ValueError("Дата слишком далеко: не дальше года")
        return self


# --- Specialization Schemas ---

class SpecializationResponse(BaseModel):
    id: int
    name: str
    role: SpecialistRole
    description: str | None = None


class SpecializationListItem(BaseModel):
    id: int
    name: str
    role: SpecialistRole
    description: str | None = None


class SpecializationCreate(BaseModel):
    """Тело запроса для создания специализации"""
    name: str = Field(..., min_length=1, max_length=200, description="Название специализации")
    role: SpecialistRole = Field(..., description="Роль специализации (expert / master)")
    description: str | None = Field(None, max_length=1000, description="Описание специализации")


class SpecializationUpdate(BaseModel):
    """Тело запроса для обновления специализации (все поля опциональные)"""
    name: str | None = Field(None, min_length=1, max_length=200, description="Новое название")
    role: SpecialistRole | None = Field(None, description="Новая роль")
    description: str | None = Field(None, max_length=1000, description="Новое описание")


# --- Contacts Schemas ---

class ContactItem(BaseModel):
    """Один контакт в теле запроса"""
    name: str = Field(..., min_length=1, max_length=100, description="Название/метка контакта (например 'Телефон')")
    value: str = Field(..., min_length=1, max_length=255, description="Значение контакта")


class ContactsBatchCreate(BaseModel):
    """Тело запроса для пакетного добавления контактов"""
    contacts: list[ContactItem] = Field(..., min_length=1, description="Список контактов для добавления")


class ContactsReplace(BaseModel):
    """Тело запроса для полной замены контактов (старые удаляются, новые вставляются)"""
    contacts: list[ContactItem] = Field(default_factory=list, description="Новый список контактов (может быть пустым)")


class ContactResponse(BaseModel):
    """Ответ с данными контакта"""
    id: int
    specialist_id: int
    name: str
    value: str
    created_at: datetime


# --- Education Schemas ---

class DegreeType(str, Enum):
    SECONDARY_PROFESSIONAL = "среднее_профессиональное"
    BACHELOR = "бакалавр"
    SPECIALIST = "специалист"
    MASTER = "магистр"
    POSTGRADUATE = "аспирантура"
    COURSES = "курсы"


class EducationItem(BaseModel):
    """Одна запись об образовании в теле запроса"""
    institution: str = Field(..., min_length=1, max_length=255, description="Название учебного заведения")
    degree: DegreeType | None = Field(None, description="Уровень образования")
    graduation_year: int | None = Field(None, ge=1900, le=2100, description="Год окончания (например, 2018)")


class EducationBatchCreate(BaseModel):
    """Тело запроса для пакетного добавления образований"""
    education: list[EducationItem] = Field(..., min_length=1, description="Список записей об образовании")


class EducationReplace(BaseModel):
    """Тело запроса для полной замены списка образований (старые удаляются, новые вставляются)"""
    education: list[EducationItem] = Field(default_factory=list, description="Новый список образований (может быть пустым)")


class EducationResponse(BaseModel):
    """Ответ с данными об образовании"""
    id: int
    specialist_id: int
    institution: str
    degree: DegreeType | None = None
    graduation_year: int | None = None
    created_at: datetime


# --- Specialist Schemas ---

class SpecialistListItem(AbsoluteUrlsMixin, BaseModel):
    """Элемент списка специалистов (для GET /specialists)"""
    id: int
    role: SpecialistRole
    full_name: str
    about: str | None = None
    experience_years: int
    avatar: str | None = None
    avatar_thumbnail: str | None = None
    is_verified: bool
    is_published: bool = True
    is_nationwide: bool = False
    call_time_from: time | None = None
    call_time_to: time | None = None
    created_at: datetime
    specializations: list[str] = Field(default_factory=list)
    segments: list[str] = Field(default_factory=list)
    priority_rank: int | None = None


class SpecialistDetailResponse(AbsoluteUrlsMixin, BaseModel):
    """Полная карточка специалиста (для GET /specialists/{id})"""
    id: int
    share_url: str | None = None
    user_id: int | None = None
    login: str | None = None  # Логин связанного пользователя — только в ответе админу
    login_email: str | None = None  # Email для входа связанного пользователя — только админу
    company_id: int | None = None
    role: SpecialistRole
    full_name: str
    about: str | None = None
    experience_years: int
    phone_number: str | None = None
    email: str | None = None
    avatar: str | None = None
    avatar_thumbnail: str | None = None
    is_active: bool
    is_verified: bool
    is_published: bool = True
    is_nationwide: bool = False
    call_time_from: time | None = None
    call_time_to: time | None = None
    specializations: list[SpecializationResponse] = Field(default_factory=list)
    segments: list[SegmentResponse] = Field(default_factory=list)
    priority_rank: int | None = None
    # Занятость — только у мастера; у эксперта null.
    availability: AvailabilityResponse | None = None
    # Прайс мастера по специализациям; у эксперта пусто. Клиенту — без пустых
    # групп и без типичных цен, самому мастеру прайс отдаёт GET /me/works.
    works: list[MasterWorkGroup] = Field(default_factory=list)
    min_order_rub: int | None = None
    pricing_note: str | None = None
    cities: list[CityResponse] = Field(default_factory=list)
    projects_count: int = 0
    contacts: list[ContactResponse] = Field(default_factory=list)
    education: list[EducationResponse] = Field(default_factory=list)
    projects: list[SpecialistProjectItem] = Field(default_factory=list)
    # Заполняется только в публичной карточке GET /specialists/{ref}: кабинет
    # читает свои ролики из индекса по ключу /search/key/video-author.
    videos: list[SpecialistVideoItem] = Field(default_factory=list)
    # Разрешил ли специалист показ профиля в поисковиках (152-ФЗ ст. 10.1).
    # Сайт ставит на страницу профиля `index` только при true.
    search_indexing: bool = False
    updated_at: datetime | None = None


class AvatarUploadResponse(AbsoluteUrlsMixin, BaseModel):
    """Ответ после загрузки аватара специалиста"""
    avatar_url: str
    thumbnail_url: str | None = None


class AvatarFile(BaseModel):
    """Портрет, загруженный в бакет, но ещё не поставленный специалисту.

    Форма грузит файл и кружок от обрезки сразу при выборе
    (`POST .../avatar/upload`) и присылает эти адреса при сохранении
    (`PUT .../avatar`): «Отмена» не должна оставлять новый портрет на сайте.
    Превью необязательно, как и у старой ручки загрузки.
    """
    avatar_url: str = Field(..., max_length=255)
    thumbnail_url: str | None = Field(None, max_length=255)


class SpecialistListResponse(BaseModel):
    """Ответ с пагинацией для списка специалистов"""
    items: list[SpecialistListItem]
    total: int
    page: int
    page_size: int


class SpecialistCreate(BaseModel):
    """Тело запроса для создания специалиста"""
    full_name: str = Field(..., min_length=1, max_length=255, description="Полное имя специалиста")
    role: SpecialistRole = Field(..., description="Роль (expert / master)")
    about: str | None = Field(None, max_length=1000, description="О специалисте")
    experience_years: int = Field(0, ge=0, le=100, description="Лет опыта")
    phone_number: str | None = Field(None, max_length=30, description="Номер телефона")
    email: str | None = Field(None, max_length=320, description="Email")
    user_id: int | None = Field(None, ge=1, description="ID связанного пользователя")
    company_id: int | None = Field(None, ge=1, description="ID связанной компании")
    is_nationwide: bool = Field(False, description="Работает по всей России")
    call_time_from: time | None = Field(None, description="Начало приема звонков (HH:MM)")
    call_time_to: time | None = Field(None, description="Конец приема звонков (HH:MM)")


class SpecialistUpdate(BaseModel):
    """Тело запроса для частичного обновления специалиста (все поля опциональные)"""
    full_name: str | None = Field(None, min_length=1, max_length=255, description="Полное имя")
    role: SpecialistRole | None = Field(None, description="Роль")
    about: str | None = Field(None, max_length=1000, description="О специалисте")
    experience_years: int | None = Field(None, ge=0, le=100, description="Лет опыта")
    phone_number: str | None = Field(None, max_length=30, description="Номер телефона")
    email: str | None = Field(None, max_length=320, description="Email")
    user_id: int | None = Field(None, ge=1, description="ID связанного пользователя")
    company_id: int | None = Field(None, ge=1, description="ID связанной компании")
    is_active: bool | None = Field(None, description="Активен ли специалист")
    is_verified: bool | None = Field(None, description="Верифицирован ли специалист")
    is_nationwide: bool | None = Field(None, description="Работает по всей России")
    call_time_from: time | None = Field(None, description="Начало приема звонков (HH:MM)")
    call_time_to: time | None = Field(None, description="Конец приема звонков (HH:MM)")


class SpecialistSelfCreate(BaseModel):
    """Тело запроса для первичного заполнения профиля специалиста"""
    full_name: str = Field(..., min_length=1, max_length=255, description="Полное имя")
    about: str | None = Field(None, max_length=1000, description="О специалисте")
    experience_years: int = Field(0, ge=0, le=100, description="Лет опыта")
    phone_number: str | None = Field(None, max_length=30, description="Номер телефона")
    email: str | None = Field(None, max_length=320, description="Email")
    is_nationwide: bool = Field(False, description="Работает по всей России")
    call_time_from: time | None = Field(None, description="Начало приема звонков (HH:MM)")
    call_time_to: time | None = Field(None, description="Конец приема звонков (HH:MM)")


class SpecialistSelfUpdate(BaseModel):
    """Тело запроса для самостоятельного обновления собственного профиля"""
    full_name: str | None = Field(None, min_length=1, max_length=255, description="Полное имя")
    about: str | None = Field(None, max_length=1000, description="О специалисте")
    experience_years: int | None = Field(None, ge=0, le=100, description="Лет опыта")
    phone_number: str | None = Field(None, max_length=30, description="Номер телефона")
    email: str | None = Field(None, max_length=320, description="Email")
    is_nationwide: bool | None = Field(None, description="Работает по всей России")
    is_published: bool | None = Field(None, description="Показывать ли профиль публично")
    publication_consent_version: Literal["2026-11-23"] | None = None
    call_time_from: time | None = Field(None, description="Начало приема звонков (HH:MM)")
    call_time_to: time | None = Field(None, description="Конец приема звонков (HH:MM)")
    # Условия прайса — только у мастера; у эксперта сервис их отбрасывает.
    min_order_rub: int | None = Field(None, ge=0, le=PRICE_MAX, description="Минимальный заказ, ₽")
    pricing_note: str | None = Field(None, max_length=PRICING_NOTE_MAX, description="Комментарий к ценам")


# --- Показ профиля в поисковиках («паутина», этап 0) ---

# Версия меняется вместе с текстом: согласие дано на конкретный текст, и
# журнал хранит, на какой. Кабинет присылает версию, которую показал; при
# расхождении запрос отклоняется — значит, человек видел старый текст.
SEARCH_INDEXING_CONSENT_VERSION = "2026-11-26"

SEARCH_INDEXING_CONSENT_TEXT = (
    "Я даю согласие индивидуальному предпринимателю Скориковой Светлане "
    "Сергеевне (ИНН 616843421207, ОГРНИП 321619600130782) на распространение моих "
    "персональных данных. Это фамилия, имя, фото, города работы, специализации, "
    "опыт, образование, текст «О себе», фотографии и описания моих проектов. "
    "Они публикуются на открытой странице моего профиля на сайте erablaga.ru. "
    "Эту страницу показывают поисковые системы: Яндекс, Google и другие. "
    "Согласие дано по статье 10.1 Федерального закона № 152-ФЗ «О персональных данных». "
    "Условий и запретов на дальнейшую обработку я не устанавливаю. "
    "Я могу отозвать согласие в любой момент, выключив этот переключатель. "
    "Тогда страница закроется от поисковых систем и пропадёт из карты сайта."
)


class SearchIndexingUpdate(BaseModel):
    """Включить или выключить показ профиля в поисковиках."""
    enabled: bool = Field(..., description="true — разрешить показ, false — отозвать согласие")
    consent_version: str = Field(
        ..., min_length=1, max_length=32, description="Версия текста согласия, который видел специалист"
    )


class SearchIndexingResponse(BaseModel):
    """Состояние согласия и текст, который нужно показать рядом с переключателем."""
    enabled: bool
    since: datetime | None = Field(None, description="Когда согласие дано (null — выключено)")
    consent_version: str
    consent_text: str
