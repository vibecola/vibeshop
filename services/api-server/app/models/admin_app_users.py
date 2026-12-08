"""Ответы экрана «Пользователи» админки (/admin/app-users во frontend-next).

Суммы — целые копейки, как везде в балансе. «Сколько генераций» отдаётся рядом
готовым числом по текущей цене, чтобы экран не повторял формулу; сама цена
тоже в ответе — на ней экран считает, сколько станет после начисления.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

Provider = Literal["local", "vk", "yandex"]

# Сколько генераций за раз можно выдать. Не про недоверие к админу: опечатка
# «1000» вместо «10» должна упереться в 422, а не уйти в баланс.
# Потолок одного начисления, копейки (25 000 ₽): опечатка в лишний ноль не должна пройти.
MAX_GRANT_AMOUNT = 2_500_000


class AppUserListItem(BaseModel):
    id: int
    provider: str
    email: str | None = None
    full_name: str | None = None
    phone: str | None = None
    balance: int
    reserved_balance: int
    generations: int
    created_at: datetime
    deleted: bool


class AppUserListResponse(BaseModel):
    items: list[AppUserListItem]
    total: int
    # `null` — цена не задана, и пересчитать копейки в генерации не на чем.
    generation_price: int | None = None


class AppUserAccount(BaseModel):
    id: int
    provider: str
    email: str | None = None
    full_name: str | None = None
    phone: str | None = None
    created_at: datetime
    deleted: bool
    last_seen_at: datetime | None = None
    last_platform: str | None = None


class AppUserBalance(BaseModel):
    balance: int
    reserved_balance: int
    available: int
    generation_price: int | None = None
    generations_left: int | None = None


class AppUserStats(BaseModel):
    total: int
    completed: int
    failed: int
    in_progress: int
    first_at: datetime | None = None
    last_at: datetime | None = None
    avg_duration_seconds: float | None = None
    spent: int
    # Час по Москве, в который аккаунт запускает генерации чаще всего; `null` — ни одной.
    peak_hour: int | None = None


class AppUserDay(BaseModel):
    day: date
    total: int
    failed: int


class AppUserJob(BaseModel):
    id: int
    # Колонка nullable: генерации до появления режима его не записали, и одна
    # такая строка роняла всю карточку.
    mode: str | None = None
    status: str
    title: str | None = None
    # Короткая причина по-русски; сырой ответ провайдера — в `error_detail`.
    error_message: str | None = None
    error_detail: str | None = None
    cost_amount: int
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_seconds: float | None = None
    thumbnail_url: str | None = None
    image_url: str | None = None


class AppUserTransaction(BaseModel):
    id: int
    type: Literal["credit", "debit"]
    # Всегда положительная: знак несёт `type`.
    amount: int
    status: str
    description: str | None = None
    operation: str | None = None
    reason: str | None = None
    admin_name: str | None = None
    created_at: datetime


class AppUserCard(BaseModel):
    account: AppUserAccount
    balance: AppUserBalance
    stats: AppUserStats
    days: int
    daily: list[AppUserDay]
    jobs: list[AppUserJob]
    transactions: list[AppUserTransaction]


class AppUserGrantRequest(BaseModel):
    # Копейки. Выдают деньги, а не генерации: цена генерации меняется, сумма в проводке — нет.
    amount: int = Field(..., ge=100, le=MAX_GRANT_AMOUNT)
    reason: str = Field(..., min_length=1, max_length=500)
    # Ключ формы: повтор той же отправки не начисляет второй раз.
    request_key: str = Field(..., min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class AppUserGrantResponse(BaseModel):
    balance: AppUserBalance
    amount: int
    transaction_id: int
    # True — та же форма уже начисляла, второй раз ничего не прибавлено.
    repeated: bool
