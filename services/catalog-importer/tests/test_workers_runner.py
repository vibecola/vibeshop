"""Integration tests for process_message runner."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from catalog_importer.services.jobs import get_job
from catalog_importer.workers.errors import RetriableError
from catalog_importer.workers.runner import process_message
from catalog_importer.workers.stream_consumer import Message


def _make_message(job_id, phase="validate") -> Message:
    return Message(id="1234567890-0", fields={"job_id": str(job_id), "phase": phase})


def _make_deps(pool, redis, *, stream_name="test:stream", consumer_group="grp"):
    return SimpleNamespace(
        pool=pool,
        redis=redis,
        stream_name=stream_name,
        consumer_group=consumer_group,
        lease_ttl_s=120,
        heartbeat_s=40,
        max_attempts=3,
        batch_size=100,
        parse=lambda path: ([], []),
        api=None,
    )


@pytest.mark.asyncio
async def test_process_validate_calls_run_validate_and_acks(
    pg_pool, redis_client, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, status="queued")
    deps = _make_deps(pg_pool, redis_client)

    # Setup redis stream/group
    from catalog_importer.workers.stream_consumer import ensure_consumer_group
    stream = deps.stream_name
    await redis_client.delete(stream)
    await ensure_consumer_group(redis_client, stream=stream, group=deps.consumer_group)
    await redis_client.xadd(stream, {"job_id": str(job_id), "phase": "validate"})

    validate_called = []

    async def fake_validate(d, j):
        validate_called.append(j["id"])
        from catalog_importer.services import jobs as job_repo
        await job_repo.finish_job(d.pool, job_id=j["id"], status="awaiting_apply", progress=100)

    with patch("catalog_importer.workers.runner.run_validate", side_effect=fake_validate):
        # Read the message from stream
        from catalog_importer.workers.stream_consumer import claim_or_read
        real_msg = await claim_or_read(
            redis_client, stream=stream, group=deps.consumer_group,
            consumer="w1", min_idle_ms=300_000, block_ms=500,
        )
        assert real_msg is not None

        await process_message(deps, consumer_id="w1", message=real_msg)

    assert len(validate_called) == 1
    # Message should be acked — no pending
    pending = await redis_client.xpending(stream, deps.consumer_group)
    assert pending["pending"] == 0

    await redis_client.delete(stream)


@pytest.mark.asyncio
async def test_process_acks_when_job_not_acquirable(
    pg_pool, redis_client, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    # Insert a job already in terminal state
    job_id = await insert_job(company_id=company_id, status="done", attempt=1)
    deps = _make_deps(pg_pool, redis_client)

    stream = deps.stream_name
    await redis_client.delete(stream)
    from catalog_importer.workers.stream_consumer import claim_or_read, ensure_consumer_group
    await ensure_consumer_group(redis_client, stream=stream, group=deps.consumer_group)
    await redis_client.xadd(stream, {"job_id": str(job_id), "phase": "validate"})

    real_msg = await claim_or_read(
        redis_client, stream=stream, group=deps.consumer_group,
        consumer="w1", min_idle_ms=300_000, block_ms=500,
    )
    assert real_msg is not None

    await process_message(deps, consumer_id="w1", message=real_msg)

    pending = await redis_client.xpending(stream, deps.consumer_group)
    assert pending["pending"] == 0

    await redis_client.delete(stream)


@pytest.mark.asyncio
async def test_process_does_not_ack_on_retriable(
    pg_pool, redis_client, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, status="queued")
    deps = _make_deps(pg_pool, redis_client)

    stream = deps.stream_name
    await redis_client.delete(stream)
    from catalog_importer.workers.stream_consumer import claim_or_read, ensure_consumer_group
    await ensure_consumer_group(redis_client, stream=stream, group=deps.consumer_group)
    await redis_client.xadd(stream, {"job_id": str(job_id), "phase": "validate"})

    real_msg = await claim_or_read(
        redis_client, stream=stream, group=deps.consumer_group,
        consumer="w1", min_idle_ms=300_000, block_ms=500,
    )

    async def raise_retriable(d, j):
        raise RetriableError("service down")

    with patch("catalog_importer.workers.runner.run_validate", side_effect=raise_retriable):
        await process_message(deps, consumer_id="w1", message=real_msg)

    # Message must still be pending (not acked)
    pending = await redis_client.xpending(stream, deps.consumer_group)
    assert pending["pending"] == 1

    await redis_client.delete(stream)


@pytest.mark.asyncio
async def test_process_marks_failed_on_unexpected_exception(
    pg_pool, redis_client, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, status="queued")
    deps = _make_deps(pg_pool, redis_client)

    stream = deps.stream_name
    await redis_client.delete(stream)
    from catalog_importer.workers.stream_consumer import claim_or_read, ensure_consumer_group
    await ensure_consumer_group(redis_client, stream=stream, group=deps.consumer_group)
    await redis_client.xadd(stream, {"job_id": str(job_id), "phase": "validate"})

    real_msg = await claim_or_read(
        redis_client, stream=stream, group=deps.consumer_group,
        consumer="w1", min_idle_ms=300_000, block_ms=500,
    )

    async def raise_unexpected(d, j):
        raise ValueError("unexpected crash")

    with patch("catalog_importer.workers.runner.run_validate", side_effect=raise_unexpected):
        await process_message(deps, consumer_id="w1", message=real_msg)

    # Message should be acked (we mark failed and ack)
    pending = await redis_client.xpending(stream, deps.consumer_group)
    assert pending["pending"] == 0

    job = await get_job(pg_pool, job_id)
    assert job["status"] == "failed"
    assert "unexpected crash" in job["error_text"]

    await redis_client.delete(stream)


# ─────────────────────────────────────────────────────────
# Освобождение лизинга источника на путях, которых фазы не видят
# ─────────────────────────────────────────────────────────


async def _feed_in_running(pool, company_id, url="https://x/feed.yml"):
    from catalog_importer.services import feed_sources

    fs = await feed_sources.create(
        pool, company_id=company_id, url=url, interval_hours=6
    )
    await feed_sources.mark_synced(
        pool, fs["id"], status="running", feed_hash="abc", interval_hours=6
    )
    return fs["id"]


@pytest.mark.asyncio
async def test_non_retriable_exception_releases_the_feed_source(
    pg_pool, redis_client, insert_job, fresh_company_id
) -> None:
    """Поставщик отдал HTML вместо каталога → ImportValidationError.

    Фаза при этом не доходит ни до одного своего выхода, а раньше только они и
    снимали лизинг — источник висел в 'running' навсегда.
    """
    from catalog_importer.importers.xlsx.product_row import ImportValidationError
    from catalog_importer.services import feed_sources

    company_id = fresh_company_id
    feed_source_id = await _feed_in_running(pg_pool, company_id)
    try:
        job_id = await insert_job(
            company_id=company_id, status="queued", feed_source_id=feed_source_id
        )
        deps = _make_deps(pg_pool, redis_client)

        async def boom(d, j):
            raise ImportValidationError("Некорректный JSON: ожидался объект ответа Tilda")

        with patch("catalog_importer.workers.runner.run_validate", side_effect=boom):
            await process_message(deps, consumer_id="c1", message=_make_message(job_id))

        assert (await get_job(pg_pool, job_id))["status"] == "failed"
        source = await feed_sources.get(pg_pool, feed_source_id)
        assert source["last_sync_status"] == "failed"
        assert "Некорректный JSON" in (source["last_sync_error"] or "")
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
        )


@pytest.mark.asyncio
async def test_attempts_exhausted_releases_the_feed_source(
    pg_pool, redis_client, insert_job, fresh_company_id
) -> None:
    """acquire сам помечает задачу failed и возвращает None — фаза не стартует."""
    from catalog_importer.services import feed_sources

    company_id = fresh_company_id
    feed_source_id = await _feed_in_running(pg_pool, company_id)
    try:
        job_id = await insert_job(
            company_id=company_id,
            status="queued",
            feed_source_id=feed_source_id,
            attempt=3,
        )
        deps = _make_deps(pg_pool, redis_client)

        await process_message(deps, consumer_id="c1", message=_make_message(job_id))

        assert (await get_job(pg_pool, job_id))["status"] == "failed"
        source = await feed_sources.get(pg_pool, feed_source_id)
        assert source["last_sync_status"] == "failed"
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
        )


@pytest.mark.asyncio
async def test_release_does_not_overwrite_a_successful_sync(
    pg_pool, redis_client, insert_job, fresh_company_id
) -> None:
    """Страховка идемпотентна: 'ok', проставленный apply, затирать нельзя."""
    from catalog_importer.services import feed_sources
    from catalog_importer.workers.runner import release_feed_source_if_stuck

    company_id = fresh_company_id
    feed_source_id = await _feed_in_running(pg_pool, company_id)
    try:
        job_id = await insert_job(
            company_id=company_id, status="queued", feed_source_id=feed_source_id
        )
        from catalog_importer.services import jobs as job_repo

        await job_repo.finish_job(pg_pool, job_id=job_id, status="failed", progress=100)
        await feed_sources.mark_synced(
            pg_pool, feed_source_id, status="ok", interval_hours=6
        )

        await release_feed_source_if_stuck(_make_deps(pg_pool, redis_client), job_id)

        source = await feed_sources.get(pg_pool, feed_source_id)
        assert source["last_sync_status"] == "ok"
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
        )


@pytest.mark.asyncio
async def test_unrecognized_format_leaves_its_code_on_the_job(
    pg_pool, redis_client, insert_job, fresh_company_id
) -> None:
    """Падение целиком тоже обязано оставить код причины (NEC-549).

    Без него экран видит только текст и не может предложить заявку на разбор —
    а ради этого предложения задача и существует.
    """
    import json

    from catalog_importer.importers.xlsx.product_row import FormatNotRecognized
    from catalog_importer.workers.stream_consumer import (
        claim_or_read,
        ensure_consumer_group,
    )

    job_id = await insert_job(company_id=fresh_company_id, status="queued")
    deps = _make_deps(pg_pool, redis_client)
    stream = deps.stream_name
    await redis_client.delete(stream)
    await ensure_consumer_group(redis_client, stream=stream, group=deps.consumer_group)
    await redis_client.xadd(stream, {"job_id": str(job_id), "phase": "validate"})

    async def boom(d, j):
        raise FormatNotRecognized("Мы такой формат ещё не знаем")

    with patch("catalog_importer.workers.runner.run_validate", side_effect=boom):
        message = await claim_or_read(
            redis_client,
            stream=stream,
            group=deps.consumer_group,
            consumer="w1",
            min_idle_ms=300_000,
            block_ms=500,
        )
        await process_message(deps, consumer_id="w1", message=message)

    job = await get_job(pg_pool, job_id)
    assert job["status"] == "failed"
    stats = job["stats"]
    if isinstance(stats, str):
        stats = json.loads(stats)
    assert stats["error_code"] == "format_unknown"

    await redis_client.delete(stream)
