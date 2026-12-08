"""Сводка по мобильным аккаунтам — ответ `GET /admin/analytics/accounts`.

Счёт идёт по `customer.oauth_accounts` и `customer.sessions` — собственной
БД api-server, а не по сервису аналитики: сколько людей зарегистрировалось в
приложении, через кого вошли и кто они, знает только эта сторона. Рядом с
аудиторией по устройствам (routers/admin_analytics_online.py) это второй ответ
на «сколько людей пользуется приложением»: там — устройства по активности,
здесь — аккаунты по регистрации и входам.

Пол и возраст из профилей провайдеров здесь намеренно не считаются: такие
данные решено не хранить.
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class AccountsTotals(BaseModel):
    """Числа без периода — состояние на сейчас — и числа за период."""

    # Живые аккаунты (не удалённые) на сейчас.
    accounts: int
    # Удалённые или обезличенные — справочно, чтобы «всего» сходилось с БД.
    deleted: int
    # Зарегистрировались за период и за такой же период до него.
    new_period: int
    new_previous_period: int
    # Заходили за период: есть строка customer.sessions (вход или обновление
    # токена) с created_at внутри периода. Косвенный признак — токен
    # обновляется раз в час, пока приложением пользуются.
    active_period: int
    active_previous_period: int


class AccountsBucket(BaseModel):
    value: str
    accounts: int


class AccountsDay(BaseModel):
    day: str
    accounts: int


class AccountsReport(BaseModel):
    date_from: str
    date_to: str
    totals: AccountsTotals
    by_provider: list[AccountsBucket] = Field(default_factory=list)
    # Платформа ПОСЛЕДНЕГО входа аккаунта: ios / android / local (почта).
    by_platform: list[AccountsBucket] = Field(default_factory=list)
    new_per_day: list[AccountsDay] = Field(default_factory=list)
