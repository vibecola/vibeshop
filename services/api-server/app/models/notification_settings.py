"""Матрица уведомлений аккаунта: событие × канал.

Отсутствие строки в `mydb.notification_settings` читается как значение события
по умолчанию (`DEFAULT_ENABLED`): все события включены. Заявка, предложение и выбор —
то, ради чего человек пришёл в раздел, и молчание по умолчанию оставляло компанию
без заявок, а дизайнера без ответов. Отключить можно в аккаунте, ссылка есть в каждом письме.
"""

from enum import StrEnum

from pydantic import BaseModel


class NotificationEvent(StrEnum):
    NEW_ORDER = "new_order"
    PROCUREMENT_NEW_REQUEST = "procurement_new_request"
    PROCUREMENT_WON = "procurement_won"
    PROCUREMENT_NEW_OFFER = "procurement_new_offer"


class NotificationChannel(StrEnum):
    PUSH = "push"
    EMAIL = "email"


# Какие события показываются и принимаются роли аккаунта.
EVENTS_BY_ROLE: dict[str, tuple[NotificationEvent, ...]] = {
    "company": (
        NotificationEvent.NEW_ORDER,
        NotificationEvent.PROCUREMENT_NEW_REQUEST,
        NotificationEvent.PROCUREMENT_WON,
    ),
    "specialist": (NotificationEvent.PROCUREMENT_NEW_OFFER,),
}

EVENT_TITLES: dict[NotificationEvent, str] = {
    NotificationEvent.NEW_ORDER: "Новый заказ",
    NotificationEvent.PROCUREMENT_NEW_REQUEST: "Новая заявка по моим категориям",
    NotificationEvent.PROCUREMENT_WON: "Дизайнер выбрал моё предложение",
    NotificationEvent.PROCUREMENT_NEW_OFFER: "Новое предложение по заявке",
}

# Значение, когда строки нет; одинаково для обоих каналов.
DEFAULT_ENABLED: dict[NotificationEvent, bool] = {
    NotificationEvent.NEW_ORDER: True,
    NotificationEvent.PROCUREMENT_NEW_REQUEST: True,
    NotificationEvent.PROCUREMENT_WON: True,
    NotificationEvent.PROCUREMENT_NEW_OFFER: True,
}


class NotificationSettingUpdate(BaseModel):
    event: NotificationEvent
    channel: NotificationChannel
    enabled: bool


class NotificationEventState(BaseModel):
    event: NotificationEvent
    title: str
    push: bool
    email: bool


class NotificationSettingsResponse(BaseModel):
    events: list[NotificationEventState]
    devices_count: int
    push_available: bool
