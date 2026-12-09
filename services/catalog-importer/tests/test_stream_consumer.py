"""Integration tests for stream_consumer — skipped if Redis is unavailable."""

import pytest

from catalog_importer.workers.stream_consumer import (
    Message,
    claim_or_read,
    ensure_consumer_group,
    xack,
)


@pytest.mark.asyncio
async def test_ensure_consumer_group_idempotent(
    redis_client, fresh_stream
) -> None:
    await ensure_consumer_group(redis_client, stream=fresh_stream, group="grp")
    # Second call must not raise
    await ensure_consumer_group(redis_client, stream=fresh_stream, group="grp")


@pytest.mark.asyncio
async def test_read_picks_new_message(redis_client, fresh_stream) -> None:
    await ensure_consumer_group(redis_client, stream=fresh_stream, group="grp")
    await redis_client.xadd(fresh_stream, {"job_id": "abc-123", "phase": "validate"})

    msg = await claim_or_read(
        redis_client,
        stream=fresh_stream,
        group="grp",
        consumer="consumer-1",
        min_idle_ms=300_000,
        block_ms=500,
    )

    assert msg is not None
    assert isinstance(msg, Message)
    assert msg.fields["job_id"] == "abc-123"
    assert msg.fields["phase"] == "validate"


@pytest.mark.asyncio
async def test_xack_removes_from_pending(redis_client, fresh_stream) -> None:
    await ensure_consumer_group(redis_client, stream=fresh_stream, group="grp")
    await redis_client.xadd(fresh_stream, {"job_id": "ack-test"})

    msg = await claim_or_read(
        redis_client,
        stream=fresh_stream,
        group="grp",
        consumer="consumer-1",
        min_idle_ms=300_000,
        block_ms=500,
    )
    assert msg is not None

    await xack(redis_client, stream=fresh_stream, group="grp", message_id=msg.id)

    pending = await redis_client.xpending(fresh_stream, "grp")
    assert pending["pending"] == 0


@pytest.mark.asyncio
async def test_autoclaim_picks_up_idle_messages(redis_client, fresh_stream) -> None:
    await ensure_consumer_group(redis_client, stream=fresh_stream, group="grp")
    await redis_client.xadd(fresh_stream, {"job_id": "idle-test"})

    # consumer-1 reads the message but does NOT ack it
    msg1 = await claim_or_read(
        redis_client,
        stream=fresh_stream,
        group="grp",
        consumer="consumer-1",
        min_idle_ms=300_000,
        block_ms=500,
    )
    assert msg1 is not None

    # consumer-2 autoclaims with min_idle_ms=0 (immediately idle)
    msg2 = await claim_or_read(
        redis_client,
        stream=fresh_stream,
        group="grp",
        consumer="consumer-2",
        min_idle_ms=0,
        block_ms=500,
    )
    assert msg2 is not None
    assert msg2.fields["job_id"] == "idle-test"

    # Cleanup
    await xack(redis_client, stream=fresh_stream, group="grp", message_id=msg2.id)


@pytest.mark.asyncio
async def test_read_returns_none_when_empty(redis_client, fresh_stream) -> None:
    await ensure_consumer_group(redis_client, stream=fresh_stream, group="grp")

    msg = await claim_or_read(
        redis_client,
        stream=fresh_stream,
        group="grp",
        consumer="consumer-1",
        min_idle_ms=300_000,
        block_ms=100,  # short block to not hang the test
    )

    assert msg is None


@pytest.mark.asyncio
async def test_unacked_message_does_not_block_new_ones(
    redis_client, fresh_stream
) -> None:
    """Главная защита: застрявшее в pending не запирает очередь.

    Раньше `claim_or_read` всегда начинал с XAUTOCLAIM. Сообщение, которое по
    какой-то причине не подтверждается, возвращалось снова и снова, и до
    XREADGROUP дело не доходило вовсе: сто тысяч задач на фото простояли так
    двое суток за шестнадцатью штуками.
    """
    await ensure_consumer_group(redis_client, stream=fresh_stream, group="grp")
    await redis_client.xadd(fresh_stream, {"job_id": "stuck"})

    stuck = await claim_or_read(
        redis_client,
        stream=fresh_stream,
        group="grp",
        consumer="consumer-1",
        min_idle_ms=0,
        block_ms=100,
    )
    assert stuck is not None
    assert stuck.fields["job_id"] == "stuck"
    # Не подтверждаем — сообщение остаётся в pending-списке группы.

    await redis_client.xadd(fresh_stream, {"job_id": "fresh"})

    claimed = await claim_or_read(
        redis_client,
        stream=fresh_stream,
        group="grp",
        consumer="consumer-1",
        min_idle_ms=0,
        block_ms=100,
    )
    assert claimed is not None
    assert claimed.fields["job_id"] == "stuck"

    passed_over = await claim_or_read(
        redis_client,
        stream=fresh_stream,
        group="grp",
        consumer="consumer-1",
        min_idle_ms=0,
        block_ms=100,
        claim_first=False,
    )
    assert passed_over is not None
    assert passed_over.fields["job_id"] == "fresh"


@pytest.mark.asyncio
async def test_claim_first_false_still_drains_pending_when_nothing_is_new(
    redis_client, fresh_stream
) -> None:
    # Чередование не должно бросать pending: когда новых нет, разбираем его.
    await ensure_consumer_group(redis_client, stream=fresh_stream, group="grp")
    await redis_client.xadd(fresh_stream, {"job_id": "only"})

    first = await claim_or_read(
        redis_client,
        stream=fresh_stream,
        group="grp",
        consumer="consumer-1",
        min_idle_ms=0,
        block_ms=100,
    )
    assert first is not None

    again = await claim_or_read(
        redis_client,
        stream=fresh_stream,
        group="grp",
        consumer="consumer-1",
        min_idle_ms=0,
        block_ms=100,
        claim_first=False,
    )
    assert again is not None
    assert again.fields["job_id"] == "only"
