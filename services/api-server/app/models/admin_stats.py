"""Pydantic-модели для admin-эндпоинтов статистики."""
from __future__ import annotations

from pydantic import BaseModel, Field


class RegistrationStats(BaseModel):
    """Статистика регистраций за период."""

    today: int
    week: int


class AdminRegistrationStatsResponse(BaseModel):
    """Ответ на запрос статистики новых регистраций."""

    specialists: RegistrationStats
    companies: RegistrationStats


class DadataUsageResponse(BaseModel):
    """Расход дневного лимита DaData (NEC-287).

    `used` и `date` — `null`, когда спросить не удалось, и тогда причину несёт
    `reason`. Ноль на этом месте был бы неправдой: «сегодня ещё не спрашивали
    адреса» и «мы не знаем, сколько спрашивали» — разные вещи, и вторая не
    повод успокоиться.

    `limit` и `warn_at` отдаются всегда: это наша настройка, а не ответ DaData.
    """

    date: str | None = None
    used: int | None = None
    left: int | None = None
    limit: int
    warn_at: int
    services: dict[str, int] = Field(default_factory=dict)
    reason: str | None = None


class YandexCloudBalanceResponse(BaseModel):
    """Баланс платёжного аккаунта Yandex Cloud.

    `balance` — `null`, когда спросить не удалось, и тогда причину несёт
    `reason`: ноль здесь читался бы как «деньги кончились».

    `warn_below` отдаётся всегда: это наша настройка, и тем же числом
    пользуется сторож, который шлёт push.
    """

    balance: float | None = None
    currency: str = "RUB"
    warn_below: float
    low: bool = False
    account_name: str | None = None
    active: bool | None = None
    reason: str | None = None
