"""События комплектации в сокет кабинета (NEC-623): конверт и то, что в него не попадает."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.config import settings
from app.realtime import procurement_events
from app.realtime.procurement_events import ProcurementEvents


@pytest.fixture
def redis():
    r = MagicMock()
    r.publish = AsyncMock()
    return r


@pytest.fixture
def events(redis):
    return ProcurementEvents(redis)


async def _settle():
    while procurement_events._pending:
        await asyncio.gather(*list(procurement_events._pending))


@pytest.mark.asyncio
async def test_envelope_has_null_ticket_and_user_ids(events, redis):
    events.request_new(7, [1, 2])
    await _settle()
    channel, raw = redis.publish.await_args.args
    assert channel == settings.SUPPORT_WS_CHANNEL
    assert json.loads(raw) == {
        "event": "procurement.request.new",
        "ticket_id": None,
        "to": {"user_ids": [1, 2]},
        "unread_for": None,
        "author_id": None,
        "data": {"request_id": 7},
    }


@pytest.mark.asyncio
async def test_changed_carries_reason(events, redis):
    events.request_changed(7, "offer_sent", [3])
    await _settle()
    envelope = json.loads(redis.publish.await_args.args[1])
    assert envelope["event"] == "procurement.request.changed"
    assert envelope["data"] == {"request_id": 7, "reason": "offer_sent"}


@pytest.mark.asyncio
async def test_data_carries_only_ids_and_reason(events, redis):
    events.request_new(1, [1])
    events.request_changed(1, "request_closed", [1])
    await _settle()
    assert redis.publish.await_count == 2
    for call in redis.publish.await_args_list:
        assert set(json.loads(call.args[1])["data"]) <= {"request_id", "reason", "offer_id"}


@pytest.mark.asyncio
async def test_empty_recipients_publish_nothing(events, redis):
    events.request_new(7, [])
    events.request_changed(7, "offer_sent", [])
    await _settle()
    redis.publish.assert_not_awaited()


@pytest.mark.asyncio
async def test_recipients_are_deduplicated_keeping_order(events, redis):
    events.request_new(7, [2, 1, 2])
    await _settle()
    assert json.loads(redis.publish.await_args.args[1])["to"]["user_ids"] == [2, 1]


def test_without_redis_is_noop():
    ProcurementEvents(None).request_new(1, [1])
    ProcurementEvents(None).request_changed(1, "x", [1])


@pytest.mark.asyncio
async def test_publish_failure_is_swallowed(events, redis):
    redis.publish.side_effect = RuntimeError("redis down")
    events.request_new(7, [1])
    await _settle()


def test_no_running_loop_is_silent(redis, recwarn):
    ProcurementEvents(redis).request_new(7, [1])
    redis.publish.assert_not_called()
    assert not [w for w in recwarn.list if issubclass(w.category, RuntimeWarning)]


@pytest.mark.asyncio
async def test_offer_signal_may_carry_the_offer_id(events, redis):
    events.request_changed(7, "offer_sent", [3], offer_id=9)
    await _settle()
    envelope = json.loads(redis.publish.await_args.args[1])
    assert envelope["data"] == {"request_id": 7, "reason": "offer_sent", "offer_id": 9}


@pytest.mark.asyncio
async def test_typing_signal_names_the_thread_and_who_types(events, redis):
    events.typing(5, 7, "company", [10])
    await _settle()
    envelope = json.loads(redis.publish.await_args.args[1])
    assert envelope["event"] == "procurement.typing"
    assert envelope["to"] == {"user_ids": [10]}
    assert envelope["data"] == {"request_id": 5, "company_id": 7, "role": "company"}
