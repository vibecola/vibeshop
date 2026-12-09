from decimal import Decimal

import httpx
import pytest

from catalog_importer.clients.api_server import ApiServerClient
from catalog_importer.importers.common.category_path import normalize_path
from catalog_importer.importers.xlsx import ProductRow
from catalog_importer.queue.stream import enqueue_import
from catalog_importer.services import category_mappings
from catalog_importer.workers.runner import process_message
from catalog_importer.workers.stream_consumer import (
    claim_or_read,
    ensure_consumer_group,
)


def _row(sku):
    return ProductRow(
        row_number=2,
        sku=sku,
        name=sku,
        price=Decimal("1"),
        old_price=None,
        quantity=None,
        unit=None,
        group_key=sku,
        category_source="X",
        brand=None,
        image_urls=(),
        about_product=None,
        equipment=None,
        warranty=None,
        extra_info=None,
        description=None,
        is_custom=False,
        is_published=False,
        characteristics=(),
    )


@pytest.mark.asyncio
async def test_e2e_validate_then_apply(
    pg_pool,
    redis_client,
    fresh_stream,
    fresh_company_id,
    insert_job,
    tmp_path,
):
    file_path = tmp_path / "x.xlsx"
    file_path.write_bytes(b"fake")  # парсер мы тоже мокаем

    # Категория резолвится локально: засеваем маппинг для пути "X" (norm "x").
    await category_mappings.set_target(
        pg_pool,
        fresh_company_id,
        source_path_raw="X",
        source_path_norm=normalize_path("X"),
        target_category_id=7,
    )

    job_id = await insert_job(company_id=fresh_company_id, status="queued", phase="validate")
    await pg_pool.execute(
        "UPDATE catalog_import.jobs SET file_path=$2 WHERE id=$1",
        job_id,
        str(file_path),
    )

    await enqueue_import(
        redis_client,
        stream=fresh_stream,
        job_id=str(job_id),
        phase="validate",
        company_id=fresh_company_id,
    )
    await ensure_consumer_group(redis_client, stream=fresh_stream, group="g1")

    transport = httpx.MockTransport(
        lambda r: httpx.Response(
            200,
            json={"mapping": {"X": {"category_id": 7, "status": "matched"}}}
            if "categories" in r.url.path
            else {"results": {"A-1": {"product_id": 11, "status": "ok", "errors": []}}}
            if "upsert" in r.url.path
            else {},
        )
    )
    http = httpx.AsyncClient(base_url="http://api", transport=transport)
    api = ApiServerClient(http)

    from types import SimpleNamespace

    deps = SimpleNamespace(
        pool=pg_pool,
        redis=redis_client,
        api=api,
        get_parser=lambda slug: SimpleNamespace(parse_file=lambda p, **_: ([_row("A-1")], [])),
        batch_size=200,
        stream_name=fresh_stream,
        consumer_group="g1",
        lease_ttl_s=120,
        heartbeat_s=40,
        max_attempts=3,
    )

    msg = await claim_or_read(
        redis_client,
        stream=fresh_stream,
        group="g1",
        consumer="c1",
        min_idle_ms=300_000,
        block_ms=200,
    )
    assert msg is not None
    await process_message(deps, consumer_id="c1", message=msg)

    row = await pg_pool.fetchrow(
        "SELECT status FROM catalog_import.jobs WHERE id=$1",
        job_id,
    )
    assert row["status"] == "awaiting_apply"

    # apply phase
    apply_id = await insert_job(
        company_id=fresh_company_id,
        status="queued",
        phase="apply",
    )
    await pg_pool.execute(
        "UPDATE catalog_import.jobs SET file_path=$2, parent_job_id=$3 WHERE id=$1",
        apply_id,
        str(file_path),
        job_id,
    )
    await enqueue_import(
        redis_client,
        stream=fresh_stream,
        job_id=str(apply_id),
        phase="apply",
        company_id=fresh_company_id,
    )

    # update mock transport to also handle upsert apply + finalize
    transport2 = httpx.MockTransport(
        lambda r: httpx.Response(
            200,
            json={"mapping": {"X": {"category_id": 7, "status": "matched"}}}
            if "categories" in r.url.path
            else {"results": {"A-1": {"product_id": 11, "status": "created", "errors": []}}}
            if "upsert" in r.url.path
            else {"deleted_products": 0, "deleted_groups": 0, "resync_queued": True},
        )
    )
    deps.api = ApiServerClient(httpx.AsyncClient(base_url="http://api", transport=transport2))

    msg2 = await claim_or_read(
        redis_client,
        stream=fresh_stream,
        group="g1",
        consumer="c1",
        min_idle_ms=300_000,
        block_ms=200,
    )
    assert msg2 is not None
    await process_message(deps, consumer_id="c1", message=msg2)

    row = await pg_pool.fetchrow(
        "SELECT status FROM catalog_import.jobs WHERE id=$1",
        apply_id,
    )
    assert row["status"] == "done"

    await pg_pool.execute(
        "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
        fresh_company_id,
    )
