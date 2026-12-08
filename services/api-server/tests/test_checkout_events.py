"""Юнит-тесты воронки оформления заказа (POST /analytics/checkout).

Ключевое, что проверяется: сумма и состав заказа берутся ИЗ БД, событие
принимается только на свой заказ, а начатое оформление привязывается к
компании, потому что заказа ещё нет.
"""

import json
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.config import settings
from app.models.checkout_events import CheckoutEvent, CheckoutEventBatch
from app.services.checkout_events import _STREAM, CheckoutTracker

DEVICE_ID = "11111111-1111-1111-1111-111111111111"
EVENT_ID = "22222222-2222-2222-2222-222222222222"
CHECKOUT_ID = "33333333-3333-3333-3333-333333333333"
ACCOUNT_ID = 555

ORDER_ROW = {
    "id": 4001,
    "company_id": 77,
    "type": "delivery",
    "total_amount": 12500.50,
    "items_count": 3,
}


class FakeRedis:
    def __init__(self) -> None:
        self.records: list[dict[str, str]] = []

    async def xadd_many(self, name, records, maxlen=None, approximate=True) -> int:
        assert name == _STREAM
        self.records.extend(records)
        return len(records)


class FakePool:
    """Отдаёт заказы только тем, у кого совпал customer_id — как настоящий запрос."""

    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows
        self.queries: list[tuple] = []

    async def fetch(self, sql, *args):
        self.queries.append(args)
        order_ids, account_id = args
        return [
            r for r in self.rows
            if r["id"] in order_ids and account_id == ACCOUNT_ID
        ]


def order_event(**overrides) -> CheckoutEvent:
    data = {
        "event_id": EVENT_ID,
        "action": "order_created",
        "order_id": 4001,
        "occurred_at": datetime.now(UTC),
        "source": "cart",
    }
    data.update(overrides)
    return CheckoutEvent(**data)


def started_event(**overrides) -> CheckoutEvent:
    data = {
        "event_id": EVENT_ID,
        "action": "checkout_started",
        "company_id": 77,
        "items_count": 3,
        "occurred_at": datetime.now(UTC),
        "source": "cart",
    }
    data.update(overrides)
    return CheckoutEvent(**data)


def batch(*events: CheckoutEvent) -> CheckoutEventBatch:
    return CheckoutEventBatch(device_id=DEVICE_ID, events=list(events))


def tracker(rows=None) -> tuple[CheckoutTracker, FakeRedis]:
    redis = FakeRedis()
    return CheckoutTracker(redis, FakePool(rows if rows is not None else [ORDER_ROW])), redis


# --- созданный заказ ---------------------------------------------------------


@pytest.mark.asyncio
async def test_order_facts_come_from_db_not_client():
    """Клиент прислал только order_id — сумма, состав и компания из БД."""
    t, redis = tracker()
    await t.track(batch(order_event()), user_id=None, account_id=ACCOUNT_ID)

    fields = redis.records[0]
    assert fields["entity_type"] == "order"
    assert fields["entity_id"] == "4001"
    assert fields["action"] == "order_created"

    attributes = json.loads(fields["attributes"])
    assert attributes["company_id"] == 77
    assert attributes["items_count"] == 3
    assert attributes["order_type"] == "delivery"
    # Копейки целым числом: дробное в JSONB копило бы погрешность при сложении.
    assert attributes["total_kopecks"] == 1250050
    assert attributes["account_id"] == ACCOUNT_ID


@pytest.mark.asyncio
async def test_event_on_someone_elses_order_is_dropped():
    """Иначе ручка была бы способом рисовать выручку перебором order_id."""
    t, redis = tracker()
    result = await t.track(batch(order_event()), user_id=None, account_id=999)

    assert result == {"received": 1, "stored": 0}
    assert redis.records == []


@pytest.mark.asyncio
async def test_unknown_order_is_dropped():
    t, redis = tracker(rows=[])
    result = await t.track(batch(order_event()), user_id=None, account_id=ACCOUNT_ID)

    assert result["stored"] == 0


@pytest.mark.asyncio
async def test_anonymous_order_event_is_dropped():
    """Заказ создаёт только авторизованный покупатель — сверить нечем."""
    t, redis = tracker()
    result = await t.track(batch(order_event()), user_id=None, account_id=None)

    assert result["stored"] == 0


# --- начатое оформление ------------------------------------------------------


@pytest.mark.asyncio
async def test_checkout_started_is_attached_to_company():
    """Заказа ещё нет — привязывать событие больше не к чему.

    Корзина принадлежит компании, и это даёт нужную дробь: начали оформление
    у компании X столько-то раз, довели столько-то.
    """
    t, redis = tracker()
    await t.track(
        batch(started_event(checkout_id=CHECKOUT_ID)),
        user_id=None, account_id=ACCOUNT_ID,
    )

    fields = redis.records[0]
    assert fields["entity_type"] == "company"
    assert fields["entity_id"] == "77"
    assert fields["action"] == "checkout_started"

    attributes = json.loads(fields["attributes"])
    assert attributes["items_count"] == 3
    assert attributes["checkout_id"] == CHECKOUT_ID


@pytest.mark.asyncio
async def test_checkout_started_does_not_touch_db():
    """Резолвить нечего: заказа не существует."""
    t, redis = tracker()
    await t.track(batch(started_event()), user_id=None, account_id=ACCOUNT_ID)

    assert t.pool.queries == []
    assert len(redis.records) == 1


@pytest.mark.asyncio
async def test_checkout_started_works_without_session():
    """Оформление можно начать до логина — событие всё равно ценно."""
    t, redis = tracker()
    result = await t.track(batch(started_event()), user_id=None, account_id=None)

    assert result["stored"] == 1


# --- общее -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stale_event_is_dropped_but_unknown_source_is_not():
    """Протухшее событие теряется, событие с незнакомым источником — нет.

    Разница по смыслу: день, в который попало бы протухшее, уже отчитан, а
    незнакомая поверхность — это всего лишь сборка приложения, обогнавшая
    бэкенд. Потерять из-за неё созданный заказ значило бы выбросить самый низ
    воронки; источник заменяется на `other`, оригинал остаётся в сырье.
    """
    t, redis = tracker()
    stale = started_event(
        occurred_at=datetime.now(UTC)
        - timedelta(seconds=settings.CHECKOUT_EVENT_MAX_AGE_SECONDS + 60)
    )
    result = await t.track(
        batch(stale, started_event(source="telepathy")),
        user_id=None, account_id=ACCOUNT_ID,
    )

    assert result == {"received": 2, "stored": 1}
    fields = redis.records[0]
    assert fields["source"] == "other"
    assert json.loads(fields["attributes"])["source_raw"] == "telepathy"


def test_required_ids_per_action():
    """order_created без order_id и checkout_started без company_id бессмысленны."""
    with pytest.raises(ValidationError):
        CheckoutEvent(
            event_id=EVENT_ID, action="order_created", occurred_at=datetime.now(UTC)
        )
    with pytest.raises(ValidationError):
        CheckoutEvent(
            event_id=EVENT_ID, action="checkout_started", occurred_at=datetime.now(UTC)
        )
