"""Словари журнала действий: что произошло, с чем и от чьего имени.

Закрытые списки, но по другой причине, чем у аналитики
(`analytics_sources.py`): там значение присылает клиент, и незнакомое нельзя
ронять — потеряется событие. Здесь значение пишет НАШ код, и незнакомое
значит опечатку. Поэтому это `StrEnum`, а не `frozenset` с проверкой: опечатка
в `ActivityAction.UPDATEDD` падает на месте вызова, а не всплывает через месяц
строкой `"updatedd"` в ленте, по которой никто не отфильтрует.

Поэтому же `action` и `entity_type` не валидируются на запись: валидировать
нечего, туда приходит член перечисления. Тест (`tests/test_activity.py`)
стережёт, что строковых литералов в вызовах не осталось.

`ACTION_TITLES` живёт здесь, а не в React: подпись к событию — часть смысла
события. Второй набор формулировок на фронте разъехался бы с этим при первом же
новом действии, и «что именно сделал админ» читалось бы по-разному в ленте и в
истории компании.
"""
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class ActivityAction(StrEnum):
    """Что сделали. Общий набор для всех сущностей: ровно поэтому лента
    фильтруется по действию, не зная про тип объекта."""

    # Жизненный цикл объекта
    CREATED = "created"
    UPDATED = "updated"
    DELETED = "deleted"
    RESTORED = "restored"
    # Публикация и модерация — отдельно от UPDATED: «сняли с витрины» это не то
    # же, что «поправили описание», и в ленте их надо различать без чтения
    # metadata.
    PUBLISHED = "published"
    UNPUBLISHED = "unpublished"
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    # Смена владельца (статья, видео)
    TRANSFERRED = "transferred"
    # Картинки и порядок — объект тот же, меняется его медиа
    IMAGE_ADDED = "image_added"
    IMAGE_REMOVED = "image_removed"
    REORDERED = "reordered"
    # Заказы и заявки
    STATUS_CHANGED = "status_changed"
    # Настройки без деплоя: kill switch пополнений, порог visual-search, пресеты
    SETTINGS_CHANGED = "settings_changed"
    # Импорт прайс-листа и синхронизации
    IMPORT_STARTED = "import_started"
    IMPORT_FINISHED = "import_finished"
    # Категории
    APPROVED = "approved"
    REJECTED = "rejected"
    MERGED = "merged"
    # Аккаунт и безопасность
    REGISTERED = "registered"
    LOGGED_IN = "logged_in"
    LOGIN_FAILED = "login_failed"
    LOGGED_OUT = "logged_out"
    PASSWORD_CHANGED = "password_changed"
    # Выдана ссылка на сброс: пароль ещё прежний. Отдельно от PASSWORD_CHANGED,
    # иначе ссылка, по которой никто не перешёл, читалась бы в ленте как смена.
    PASSWORD_RESET_REQUESTED = "password_reset_requested"
    EMAIL_CHANGED = "email_changed"
    # Отзыв семейства refresh-токенов при повторном использовании
    REVOKED = "revoked"
    # Физическое удаление без возврата (hard delete пользователя)
    PURGED = "purged"
    # Комплектация: заявка отменена, ход предложений, категория заявки
    CANCELLED = "cancelled"
    OFFER_SENT = "offer_sent"
    OFFER_WITHDRAWN = "offer_withdrawn"
    OFFER_REJECTED = "offer_rejected"
    OFFER_ACCEPTED = "offer_accepted"
    CATEGORY_SET = "category_set"


class ActivityEntity(StrEnum):
    """С чем это сделали. `entity_id` указывает в таблицу этой сущности —
    кроме ACCOUNT и SETTINGS, где объектом является сам актор или синглтон."""

    ACCOUNT = "account"
    USER = "user"
    COMPANY = "company"
    COMPANY_CONTACT = "company_contact"
    COMPANY_BRANCH = "company_branch"
    COMPANY_SERVICE = "company_service"
    COMPANY_DISCOUNT = "company_discount"
    SPECIALIST = "specialist"
    PRODUCT = "product"
    PRODUCT_GROUP = "product_group"
    PROJECT = "project"
    ARTICLE = "article"
    VIDEO_POST = "video_post"
    CATEGORY = "category"
    ROOM = "room"
    ORDER = "order"
    IMPORT = "import"
    INVITE_CODE = "invite_code"
    SUPPORT_TICKET = "support_ticket"
    APP_FEEDBACK = "app_feedback"
    SETTINGS = "settings"
    TYPESENSE = "typesense"
    PROCUREMENT_PROJECT = "procurement_project"
    PROCUREMENT_REQUEST = "procurement_request"
    PROCUREMENT_OFFER = "procurement_offer"


class ActivityActorKind(StrEnum):
    """Чьё это действие. Для человека подставляется из `mydb.users.user_type` на
    записи, машинные значения приходят от вызывающего кода."""

    COMPANY = "company"
    SPECIALIST = "specialist"
    ADMIN = "admin"
    # Запрос по машинному токену извне (X-Admin-Token, X-Service-Token)
    SERVICE = "service"
    # Колбэк другого нашего сервиса на /internal
    INTERNAL = "internal"
    # Фоновый цикл или скрипт: запроса не было вовсе
    SYSTEM = "system"
    # Запрос человека без сессии: неудачный вход с несуществующим логином.
    # Отдельно от SYSTEM, иначе в фильтре по роли попытки взлома лежали бы
    # вперемешку с работой фоновых циклов.
    ANONYMOUS = "anonymous"


class ActivitySource(StrEnum):
    """Откуда пришло действие. Не дубль `actor_kind`: компания может править
    товар руками в кабинете (`company`) или тем же кодом через импорт
    (`import`), и в истории это разные события."""

    WEB = "web"
    # Каналы регистрации. Лежат в том же поле исторически: у регистрации нет
    # сессии, а значит и роли, из которой источник можно было бы вывести, —
    # канал тут единственное, что про неё известно. Накопленные строки с этими
    # значениями переписывать нечем, миграции вперёд-только.
    EMAIL = "email"
    INVITE = "invite"
    COMPANY = "company"
    SPECIALIST = "specialist"
    ADMIN = "admin"
    IMPORT = "import"
    INTERNAL = "internal"
    SYSTEM = "system"


# Человеческая подпись к действию для ленты. Без объекта: тип объекта в ленте
# стоит рядом отдельной колонкой, и склеивать их в одну фразу пришлось бы по
# падежам — это работа фронта по готовым частям, а не сервера.
ACTION_TITLES: dict[str, str] = {
    ActivityAction.CREATED: "Создано",
    ActivityAction.UPDATED: "Изменено",
    ActivityAction.DELETED: "Удалено",
    ActivityAction.RESTORED: "Восстановлено",
    ActivityAction.PUBLISHED: "Опубликовано",
    ActivityAction.UNPUBLISHED: "Снято с публикации",
    ActivityAction.VERIFIED: "Проверено",
    ActivityAction.UNVERIFIED: "Снята проверка",
    ActivityAction.TRANSFERRED: "Передано другому автору",
    ActivityAction.IMAGE_ADDED: "Добавлено изображение",
    ActivityAction.IMAGE_REMOVED: "Удалено изображение",
    ActivityAction.REORDERED: "Изменён порядок",
    ActivityAction.STATUS_CHANGED: "Изменён статус",
    ActivityAction.SETTINGS_CHANGED: "Изменены настройки",
    ActivityAction.IMPORT_STARTED: "Импорт запущен",
    ActivityAction.IMPORT_FINISHED: "Импорт завершён",
    ActivityAction.APPROVED: "Подтверждено",
    ActivityAction.REJECTED: "Отклонено",
    ActivityAction.MERGED: "Объединено",
    ActivityAction.REGISTERED: "Регистрация",
    ActivityAction.LOGGED_IN: "Вход",
    ActivityAction.LOGIN_FAILED: "Неудачный вход",
    ActivityAction.LOGGED_OUT: "Выход",
    ActivityAction.PASSWORD_CHANGED: "Пароль изменён",
    ActivityAction.PASSWORD_RESET_REQUESTED: "Запрошен сброс пароля",
    ActivityAction.EMAIL_CHANGED: "E-mail изменён",
    ActivityAction.REVOKED: "Сессии отозваны",
    ActivityAction.PURGED: "Удалено безвозвратно",
    ActivityAction.CANCELLED: "Отменено",
    ActivityAction.OFFER_SENT: "Предложение отправлено",
    ActivityAction.OFFER_WITHDRAWN: "Предложение отозвано",
    ActivityAction.OFFER_REJECTED: "Предложение отклонено",
    ActivityAction.OFFER_ACCEPTED: "Предложение принято",
    ActivityAction.CATEGORY_SET: "Категория назначена",
}

# Группы действий для фильтра экрана. Здесь, а не во фронте, по той же причине,
# что и подписи: новое действие без группы пропало бы из списка, и сторожит
# это тест, а не глаз на ревью.
ACTION_GROUP_ORDER: tuple[str, ...] = (
    "Объект",
    "Публикация и проверка",
    "Фото и порядок",
    "Заказы и настройки",
    "Импорт",
    "Аккаунт и вход",
)

ACTION_GROUPS: dict[str, str] = {
    ActivityAction.CREATED: "Объект",
    ActivityAction.UPDATED: "Объект",
    ActivityAction.DELETED: "Объект",
    ActivityAction.RESTORED: "Объект",
    ActivityAction.TRANSFERRED: "Объект",
    ActivityAction.PURGED: "Объект",
    ActivityAction.CANCELLED: "Объект",
    ActivityAction.OFFER_SENT: "Объект",
    ActivityAction.OFFER_WITHDRAWN: "Объект",
    ActivityAction.OFFER_REJECTED: "Объект",
    ActivityAction.OFFER_ACCEPTED: "Объект",
    ActivityAction.CATEGORY_SET: "Объект",
    ActivityAction.PUBLISHED: "Публикация и проверка",
    ActivityAction.UNPUBLISHED: "Публикация и проверка",
    ActivityAction.VERIFIED: "Публикация и проверка",
    ActivityAction.UNVERIFIED: "Публикация и проверка",
    ActivityAction.APPROVED: "Публикация и проверка",
    ActivityAction.REJECTED: "Публикация и проверка",
    ActivityAction.MERGED: "Публикация и проверка",
    ActivityAction.IMAGE_ADDED: "Фото и порядок",
    ActivityAction.IMAGE_REMOVED: "Фото и порядок",
    ActivityAction.REORDERED: "Фото и порядок",
    ActivityAction.STATUS_CHANGED: "Заказы и настройки",
    ActivityAction.SETTINGS_CHANGED: "Заказы и настройки",
    ActivityAction.IMPORT_STARTED: "Импорт",
    ActivityAction.IMPORT_FINISHED: "Импорт",
    ActivityAction.REGISTERED: "Аккаунт и вход",
    ActivityAction.LOGGED_IN: "Аккаунт и вход",
    ActivityAction.LOGIN_FAILED: "Аккаунт и вход",
    ActivityAction.LOGGED_OUT: "Аккаунт и вход",
    ActivityAction.PASSWORD_CHANGED: "Аккаунт и вход",
    ActivityAction.PASSWORD_RESET_REQUESTED: "Аккаунт и вход",
    ActivityAction.EMAIL_CHANGED: "Аккаунт и вход",
    ActivityAction.REVOKED: "Аккаунт и вход",
}

ENTITY_TITLES: dict[str, str] = {
    ActivityEntity.ACCOUNT: "Аккаунт",
    ActivityEntity.USER: "Пользователь",
    ActivityEntity.COMPANY: "Компания",
    ActivityEntity.COMPANY_CONTACT: "Контакт компании",
    ActivityEntity.COMPANY_BRANCH: "Филиал",
    ActivityEntity.COMPANY_SERVICE: "Услуга компании",
    ActivityEntity.COMPANY_DISCOUNT: "Скидка компании",
    ActivityEntity.SPECIALIST: "Специалист",
    ActivityEntity.PRODUCT: "Товар",
    ActivityEntity.PRODUCT_GROUP: "Группа товаров",
    ActivityEntity.PROJECT: "Проект",
    ActivityEntity.ARTICLE: "Статья",
    ActivityEntity.VIDEO_POST: "Видео",
    ActivityEntity.CATEGORY: "Категория",
    ActivityEntity.ROOM: "Комната",
    ActivityEntity.ORDER: "Заказ",
    ActivityEntity.IMPORT: "Импорт",
    ActivityEntity.INVITE_CODE: "Инвайт-код",
    ActivityEntity.SUPPORT_TICKET: "Обращение",
    ActivityEntity.APP_FEEDBACK: "Жалоба из приложения",
    ActivityEntity.SETTINGS: "Настройки",
    ActivityEntity.TYPESENSE: "Поиск",
    ActivityEntity.PROCUREMENT_PROJECT: "Проект комплектации",
    ActivityEntity.PROCUREMENT_REQUEST: "Заявка комплектации",
    ActivityEntity.PROCUREMENT_OFFER: "Предложение по заявке",
}


class ActivityActor(BaseModel):
    """Кто. `name` подставляется на чтении из `mydb.users`, `label` — имя сервиса
    или фонового цикла для машинного актора, у которого строки в users нет."""

    id: int | None = None
    kind: str
    label: str | None = None
    name: str | None = None


class ActivityOwner(BaseModel):
    """Владелец объекта — компания или специалист. Имя резолвится на чтении и
    живёт дольше самого профиля: событие про удалённую компанию всё равно должно
    читаться, поэтому удалённые не отфильтровываются."""

    id: int
    name: str | None = None


class ActivityEntityRef(BaseModel):
    type: str
    type_title: str
    id: int | None = None
    title: str | None = None


class ActivityEventResponse(BaseModel):
    id: int
    created_at: datetime
    actor: ActivityActor
    source: str
    action: str
    action_title: str
    entity: ActivityEntityRef
    company: ActivityOwner | None = None
    specialist: ActivityOwner | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    ip: str | None = None
    user_agent: str | None = None


class ActivityEventsResponse(BaseModel):
    """`next_cursor` — keyset по `(created_at, id)`, а не offset: таблица растёт
    вечно, и на сотне тысяч строк offset начинает перечитывать их все."""

    items: list[ActivityEventResponse]
    next_cursor: str | None = None


class ActivityActorSummary(BaseModel):
    actor: ActivityActor
    events: int
    last_event_at: datetime


class ActivityActorsResponse(BaseModel):
    items: list[ActivityActorSummary]


class ActivitySubject(BaseModel):
    """Кого смотреть: результат поиска на экране журнала.

    `kind` решает, какой фильтр ставит выбор: компания и специалист — владелец
    объекта (что происходило с их объектами), администратор — автор действия
    (что он делал сам). `last_event_at` пуст, если действий не было вовсе.
    """

    kind: Literal["company", "specialist", "admin"]
    id: int
    name: str
    deleted: bool = False
    events_30d: int = 0
    last_event_at: datetime | None = None


class ActivitySubjectsResponse(BaseModel):
    companies: list[ActivitySubject] = Field(default_factory=list)
    specialists: list[ActivitySubject] = Field(default_factory=list)
    admins: list[ActivitySubject] = Field(default_factory=list)


class ActivityActionCount(BaseModel):
    action: str
    title: str
    group: str
    count: int


class ActivityEntityCount(BaseModel):
    type: str
    title: str
    count: int


class ActivitySummaryOwner(BaseModel):
    """Про кого отбор: для карточки над лентой. `actor` — отбор по автору."""

    kind: Literal["company", "specialist", "actor"]
    id: int
    name: str | None = None


class ActivitySummaryResponse(BaseModel):
    """Числа к текущему отбору ленты.

    `actions` считаются без фильтра по действию: отметив одно, человек должен
    видеть, что ещё есть в этом отборе. Остальное — с полным отбором.
    """

    total: int
    last_event_at: datetime | None = None
    actions: list[ActivityActionCount] = Field(default_factory=list)
    actors: list[ActivityActorSummary] = Field(default_factory=list)
    entities: list[ActivityEntityCount] = Field(default_factory=list)
    owner: ActivitySummaryOwner | None = None
