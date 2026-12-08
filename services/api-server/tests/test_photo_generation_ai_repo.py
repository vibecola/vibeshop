from unittest.mock import AsyncMock

import pytest

from app.models.photo_generation import PhotoGenerationRequestCreate
from app.repositories.photo_generation import PhotoGenerationRepository


@pytest.mark.asyncio
async def test_get_job_product_image_urls_returns_relative_paths():
    pool = AsyncMock()
    pool.fetch = AsyncMock(return_value=[
        {"image_url": "/static/mediabucket/products/a.jpg"},
        {"image_url": "/static/mediabucket/products/b.jpg"},
    ])
    repo = PhotoGenerationRepository(pool)

    result = await repo.get_job_product_image_urls(55)

    assert result == [
        "/static/mediabucket/products/a.jpg",
        "/static/mediabucket/products/b.jpg",
    ]
    assert pool.fetch.await_args.args[1] == 55


@pytest.mark.asyncio
async def test_get_job_tryon_product_image_urls_one_picture_per_product_in_order():
    pool = AsyncMock()
    pool.fetch = AsyncMock(return_value=[
        {"product_id": 2, "image_url": "/static/p2.jpg"},
        {"product_id": 1, "image_url": "/static/p1.jpg"},
        {"product_id": 2, "image_url": "/static/p2.jpg"},  # тот же товар в третьей рамке
    ])
    repo = PhotoGenerationRepository(pool)

    result = await repo.get_job_tryon_product_image_urls(99)

    # Повтор товара не добавляет картинку: модель принимает их не больше десяти.
    assert result == ["/static/p2.jpg", "/static/p1.jpg"]
    sql = pool.fetch.await_args.args[0]
    assert "ORDER BY jp.id" in sql
    assert "box_x IS NOT NULL" in sql


class _AcquireCtx:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *a):
        return False


class _TxCtx:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *a):
        return False


@pytest.mark.asyncio
async def test_mark_job_processing_returns_provider_and_meta():
    pool = AsyncMock()
    pool.fetchrow = AsyncMock(return_value={
        "id": 99, "account_id": 42, "transaction_id": 7, "cost_amount": 20,
        "placeholder_source_url": "https://x/p.jpg", "provider": "gptunnel",
        "resolved_prompt": "prompt", "meta": "{}",
    })
    repo = PhotoGenerationRepository(pool)

    job = await repo.mark_job_processing(account_id=42, job_id=99)

    assert job["provider"] == "gptunnel"
    assert "resolved_prompt" in job and "meta" in job
    sql = pool.fetchrow.await_args.args[0]
    assert "provider" in sql and "resolved_prompt" in sql and "meta" in sql


@pytest.mark.asyncio
async def test_create_job_puts_source_into_meta_and_sets_provider():
    conn = AsyncMock()
    conn.transaction = lambda: _TxCtx()
    conn.fetchrow = AsyncMock(side_effect=[
        None,
        {"balance": 1000, "reserved_balance": 0},
        {"id": 1},
        {"id": 7},
        {"id": 99, "status": "pending"},
    ])
    conn.execute = AsyncMock()
    pool = AsyncMock()
    pool.acquire = lambda: _AcquireCtx(conn)
    repo = PhotoGenerationRepository(pool)

    data = PhotoGenerationRequestCreate(
        generation_type="redesign", mode="interior", room_id=1, style_id=2,
        product_ids=[], placements=[], idempotency_key="idem-key-1",
    )

    await repo.create_generation_job_with_reservation(
        account_id=42, data=data, product_ids=[], cost_amount=20,
        placeholder_source_url="https://x/p.jpg", idempotency_key="idem-key-1",
        resolved_prompt="prompt text", provider="gptunnel",
        source_image_url="/static/mediabucket/photo-generation/sources/s.jpg",
        markup_image_url="/static/mediabucket/photo-generation/markups/m.jpg",
    )

    insert_args = conn.fetchrow.await_args_list[-1].args
    assert "gptunnel" in insert_args
    meta_arg = next(a for a in insert_args if isinstance(a, dict) and "source_image_url" in a)
    assert meta_arg["source_image_url"] == "/static/mediabucket/photo-generation/sources/s.jpg"
    assert meta_arg["markup_image_url"] == "/static/mediabucket/photo-generation/markups/m.jpg"


@pytest.mark.asyncio
async def test_list_stuck_processing_jobs_selects_processing_with_age():
    pool = AsyncMock()
    pool.fetch = AsyncMock(return_value=[
        {"id": 99, "account_id": 42, "provider": "gptunnel",
         "provider_request_id": "task-1", "meta": "{}", "age_seconds": 700},
    ])
    repo = PhotoGenerationRepository(pool)

    rows = await repo.list_stuck_processing_jobs(stale_after_seconds=600, limit=20)

    assert rows[0]["provider_request_id"] == "task-1"
    sql = pool.fetch.await_args.args[0]
    assert "status = 'processing'" in sql
    assert "age_seconds" in sql
    assert "COALESCE(provider_polled_at, started_at)" in sql
    assert pool.fetch.await_args.args[1] == 600
    assert pool.fetch.await_args.args[2] == 20


@pytest.mark.asyncio
async def test_touch_job_provider_poll_updates_heartbeat():
    pool = AsyncMock()
    pool.execute = AsyncMock()
    repo = PhotoGenerationRepository(pool)

    await repo.touch_job_provider_poll(account_id=42, job_id=99)

    args = pool.execute.await_args.args
    assert "provider_polled_at = NOW()" in args[0]
    assert args[1:] == (99, 42)


@pytest.mark.asyncio
async def test_set_job_provider_request_id_writes_task_id():
    pool = AsyncMock()
    pool.execute = AsyncMock()
    repo = PhotoGenerationRepository(pool)

    await repo.set_job_provider_request_id(
        account_id=42, job_id=99, provider_request_id="task-1"
    )

    args = pool.execute.await_args.args
    assert "provider_request_id = $3" in args[0]
    assert args[1:] == (99, 42, "task-1")
