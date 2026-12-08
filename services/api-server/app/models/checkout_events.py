"""DTO событий оформления заказа для аналитики.

Два события, потому что мерить надо разрыв между ними: сколько начатых
оформлений не стало заказами. Успешный заказ и так лежит в `orders.orders` —
аналитике он нужен ровно ради того, чего в БД нет: `source`, устройства и
версии приложения.

**Сумму и состав заказа клиент не шлёт.** Он сообщает `order_id`, остальное
сервер добирает сам (см. app/services/checkout_events.py) — тот же приём, что с
длительностью ролика и картой длины статьи. Приняв сумму от клиента, мы дали бы
приложению возможность рисовать выручку.
"""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

CheckoutAction = Literal["checkout_started", "order_created"]


class CheckoutEvent(BaseModel):
    """Одно событие воронки оформления."""

    # Генерит клиент — ключ дедупликации ретраев на стороне воркера.
    event_id: UUID
    action: CheckoutAction
    occurred_at: datetime

    # Заказ. Обязателен для order_created, у начатого оформления его ещё нет.
    order_id: int | None = Field(default=None, gt=0)
    # Компания, чья корзина оформляется. Обязательна для checkout_started —
    # привязать событие больше не к чему; у order_created сервер берёт её из
    # самого заказа.
    company_id: int | None = Field(default=None, gt=0)

    # Сколько позиций в корзине на момент начала оформления. Только для
    # checkout_started и только со слов клиента: заказа ещё нет, сверить не с
    # чем. Для order_created состав берётся из order_items.
    items_count: int | None = Field(default=None, ge=0, le=1000)

    # Связывает начатое оформление с получившимся заказом. Нужен только для
    # «сколько времени занимает оформление»: сама конверсия считается
    # отношением счётчиков и связи не требует, поэтому поле необязательное.
    checkout_id: UUID | None = None

    source: str = "cart"

    @model_validator(mode="after")
    def _check_required_ids(self) -> "CheckoutEvent":
        if self.action == "order_created" and self.order_id is None:
            raise ValueError("order_created требует order_id")
        if self.action == "checkout_started" and self.company_id is None:
            raise ValueError("checkout_started требует company_id")
        return self


class CheckoutEventBatch(BaseModel):
    device_id: UUID
    events: list[CheckoutEvent] = Field(min_length=1)
