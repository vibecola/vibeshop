"""Почта в админке: отказы доставки по адресам."""

from datetime import datetime
from enum import IntEnum

from pydantic import BaseModel


class MailPeriod(IntEnum):
    """Период в днях. Не `Literal[7, 30, 90]`: из строки запроса число приходит строкой,
    а Literal в pydantic 2 «30» к 30 не приводит — любой период отвечал 422."""

    WEEK = 7
    MONTH = 30
    QUARTER = 90


class AdminMailAccount(BaseModel):
    """Чей это адрес сейчас: аккаунт, у которого он указан почтой."""

    user_id: int
    user_type: str
    company_id: int | None = None
    specialist_id: int | None = None
    name: str
    # Человек нажал «Адрес верный» после последнего отказа.
    dismissed: bool = False


class AdminMailBounce(BaseModel):
    address: str
    # null — адрес сейчас ничей: сменили или ошиблись при регистрации.
    account: AdminMailAccount | None = None
    reason: str
    status: str | None = None
    diagnostic: str | None = None
    bounced_at: datetime
    bounces_count: int
