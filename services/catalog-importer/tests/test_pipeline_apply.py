"""Integration tests for run_apply pipeline."""

import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio

from catalog_importer.importers.common.category_path import normalize_path
from catalog_importer.importers.xlsx import ProductRow
from catalog_importer.importers.xlsx.product_row import ParseIssue
from catalog_importer.services import category_mappings, feed_source_skus, feed_sources
from catalog_importer.services.jobs import get_job
from catalog_importer.workers.pipeline.apply import (
    _zero_written_reason,
    finalize_unsafe_reason,
    run_apply,
)


def _make_row(
    sku: str = "A-1",
    category: str | None = "Стулья",
    image_urls: tuple = (),
) -> ProductRow:
    return ProductRow(
        row_number=2,
        sku=sku,
        name="Стул",
        price=Decimal("100"),
        old_price=None,
        quantity=Decimal("5"),
        unit="шт",
        group_key=None,
        category_source=category,
        brand=None,
        image_urls=image_urls,
        about_product=None,
        equipment=None,
        warranty=None,
        extra_info=None,
        description=None,
        is_custom=False,
        is_published=False,
        characteristics=(),
    )


@pytest_asyncio.fixture
async def seed_category(pg_pool, fresh_company_id):
    """Засеять сопоставленную категорию и вычистить маппинги после теста."""

    async def _seed(raw: str, target_category_id: int = 1):
        await category_mappings.set_target(
            pg_pool,
            fresh_company_id,
            source_path_raw=raw,
            source_path_norm=normalize_path(raw),
            target_category_id=target_category_id,
        )

    yield _seed
    await pg_pool.execute(
        "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
        fresh_company_id,
    )


def _make_deps(
    pool,
    rows,
    parse_errors=None,
    upsert_results=None,
    finalize_called=None,
    products_seen=None,
    finalize_result=None,
    finalize_skus_seen=None,
    reindex_calls=None,
    cancel_after_batches=None,
):
    if parse_errors is None:
        parse_errors = []
    if upsert_results is None:
        upsert_results = {
            r.sku: {"status": "created", "product_id": 1000 + i} for i, r in enumerate(rows)
        }

    class MockApi:
        # **_ — номер задачи и источник для журнала действий api-server.
        async def upsert_products_batch(self, company_id, products, *, mode, **_):
            if products_seen is not None:
                products_seen.extend(products)
            return {
                p["sku"]: upsert_results.get(p["sku"], {"status": "error", "errors": ["err"]})
                for p in products
            }

        async def finalize_products(self, company_id, all_skus, *, delete_missing, **_):
            if finalize_called is not None:
                finalize_called.append(True)
            if finalize_skus_seen is not None:
                finalize_skus_seen.append(list(all_skus))
            return finalize_result or {}

        async def reindex_products(self, company_id, product_ids, *, full=False, **_):
            if reindex_calls is not None:
                reindex_calls.append((company_id, list(product_ids), full))
            return {"mode": "targeted", "products": len(product_ids)}

    deps = SimpleNamespace(
        pool=pool,
        api=MockApi(),
        get_parser=lambda slug: SimpleNamespace(parse_file=lambda path, **_: (rows, parse_errors)),
        batch_size=100,
    )
    if cancel_after_batches is not None:
        # Отмена посреди apply: флаг в Redis поднимается после N батчей.
        deps.batch_size = 1
        calls = {"n": 0}
        send = MockApi.upsert_products_batch

        async def counting(self, company_id, products, *, mode, **kw):
            calls["n"] += 1
            return await send(self, company_id, products, mode=mode, **kw)

        MockApi.upsert_products_batch = counting

        class _Redis:
            async def get(self, key):
                return b"1" if calls["n"] >= cancel_after_batches else None

            async def exists(self, key):
                return 1 if calls["n"] >= cancel_after_batches else 0

            async def delete(self, *keys):
                return 0

        deps.redis = _Redis()
    return deps


async def _changed_rows(pg_pool, job_id) -> list[int]:
    rows = await pg_pool.fetch(
        "SELECT product_id FROM catalog_import.job_changed_products"
        " WHERE job_id = $1 ORDER BY product_id",
        job_id,
    )
    return [r["product_id"] for r in rows]


@pytest.mark.asyncio
async def test_apply_done_when_all_ok_no_images(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row()]
    upsert_results = {"A-1": {"status": "created", "product_id": 2001}}
    deps = _make_deps(pg_pool, rows, upsert_results=upsert_results)

    await run_apply(deps, job)

    result = await get_job(pg_pool, job_id)
    assert result["status"] == "done"
    assert result["stats"]["created"] == 1


@pytest.mark.asyncio
async def test_apply_cancelled_records_stage_in_stats(
    pg_pool, insert_job, fresh_company_id, seed_category, monkeypatch
) -> None:
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row()]
    deps = _make_deps(pg_pool, rows)
    deps.redis = AsyncMock()

    # Имитируем выставленный флаг отмены — apply должен остановиться.
    monkeypatch.setattr(
        "catalog_importer.workers.pipeline.apply.check_cancel_flag",
        AsyncMock(return_value=True),
    )

    await run_apply(deps, job)

    result = await get_job(pg_pool, job_id)
    assert result["status"] == "cancelled"
    assert result["stats"]["cancellation"]["stage"] == "apply"


@pytest.mark.asyncio
async def test_apply_downloading_images_when_images_present(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row(image_urls=("https://x/1.jpg",))]
    upsert_results = {"A-1": {"status": "created", "product_id": 3001}}
    deps = _make_deps(pg_pool, rows, upsert_results=upsert_results)

    await run_apply(deps, job)

    result = await get_job(pg_pool, job_id)
    assert result["status"] == "downloading_images"

    await pg_pool.execute("DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id)


@pytest.mark.asyncio
async def test_apply_enqueues_pending_image_tasks_after_insert(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row(image_urls=("https://x/1.jpg", "https://x/2.jpg"))]
    upsert_results = {"A-1": {"status": "created", "product_id": 3101}}
    deps = _make_deps(pg_pool, rows, upsert_results=upsert_results)
    deps.redis = AsyncMock()
    # Флаг отмены не выставлен: exists → 0, иначе check_cancel_flag на голом
    # AsyncMock вернул бы truthy и apply отменился бы до вставки картинок.
    deps.redis.exists = AsyncMock(return_value=0)
    deps.image_stream_name = "catalog_import:images"

    await run_apply(deps, job)

    assert deps.redis.xadd.await_count == 2
    for call in deps.redis.xadd.await_args_list:
        args, kwargs = call
        assert args[0] == "catalog_import:images"
        assert set(args[1]) == {"image_task_id", "job_id", "company_id"}
        assert args[1]["job_id"] == str(job_id)
        assert args[1]["company_id"] == str(company_id)
        assert kwargs == {"maxlen": 100_000, "approximate": True}

    result = await get_job(pg_pool, job_id)
    assert result["stats"]["image_tasks"] == {"inserted": 2, "enqueued": 2}

    await pg_pool.execute("DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id)


@pytest.mark.asyncio
async def test_apply_done_with_warnings_when_partial_errors_no_images(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row("A-1"), _make_row("A-2")]
    upsert_results = {
        "A-1": {"status": "created", "product_id": 4001},
        "A-2": {"status": "error", "errors": ["validation failed"]},
    }
    deps = _make_deps(pg_pool, rows, upsert_results=upsert_results)

    await run_apply(deps, job)

    result = await get_job(pg_pool, job_id)
    assert result["status"] == "done_with_warnings"


@pytest.mark.asyncio
async def test_apply_failed_when_zero_successful_upsert_error(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    # Строка сопоставлена (категория есть), но api-server вернул ошибку апсерта:
    # 0 загружено, 0 pending → genuine failure.
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row()]
    upsert_results = {"A-1": {"status": "error", "errors": ["validation failed"]}}
    deps = _make_deps(pg_pool, rows, upsert_results=upsert_results)

    await run_apply(deps, job)

    result = await get_job(pg_pool, job_id)
    assert result["status"] == "failed"
    assert "Ни один товар" in result["error_text"]
    assert result["stats"]["product_issues"][0]["sku"] == "A-1"


@pytest.mark.asyncio
async def test_apply_skips_finalize_when_delete_missing_false(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, phase="apply")
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row()]
    upsert_results = {"A-1": {"status": "created", "product_id": 5001}}

    finalize_called: list = []
    reindex_calls: list = []

    class MockApiNoFinalize:
        async def upsert_products_batch(self, company_id, products, *, mode, **_):
            return {p["sku"]: upsert_results.get(p["sku"], {"status": "error"}) for p in products}

        async def finalize_products(self, company_id, all_skus, *, delete_missing, **_):
            finalize_called.append(True)
            return {}

        async def reindex_products(self, company_id, product_ids, *, full=False, **_):
            reindex_calls.append((company_id, list(product_ids), full))
            return {"mode": "targeted", "products": len(product_ids)}

    deps = SimpleNamespace(
        pool=pg_pool,
        api=MockApiNoFinalize(),
        get_parser=lambda slug: SimpleNamespace(parse_file=lambda path, **_: (rows, [])),
        batch_size=100,
    )

    await run_apply(deps, job)

    result = await get_job(pg_pool, job_id)
    assert finalize_called == [], "finalize_products should NOT be called when delete_missing=False"
    assert result["stats"]["finalize"] == {
        "delete_missing": False,
        "all_skus_count": 0,
        "called": False,
    }
    # Фото нет — задача закончилась здесь, и поиск обновляется по записанному.
    assert reindex_calls == [(company_id, [5001], False)]
    assert result["stats"]["reindex"] == {
        "called": True, "mode": "targeted", "products": 1,
        # Товар создан — позиции в ленте компании сдвинулись.
        "rerank": True,
    }
    # Принятый список больше не нужен.
    assert await _changed_rows(pg_pool, job_id) == []


@pytest.mark.asyncio
async def test_apply_writes_finalize_summary_when_delete_missing_true(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": True,
    }
    rows = [_make_row("A-1"), _make_row("A-2")]
    upsert_results = {
        "A-1": {"status": "created", "product_id": 5001},
        "A-2": {"status": "updated", "product_id": 5002},
    }
    deps = _make_deps(
        pg_pool,
        rows,
        upsert_results=upsert_results,
        finalize_result={
            "deleted_products": 3,
            "deleted_groups": 1,
            "resync_queued": True,
        },
    )

    await run_apply(deps, job)

    result = await get_job(pg_pool, job_id)
    assert result["status"] == "done"
    assert result["stats"]["finalize"] == {
        "delete_missing": True,
        "all_skus_count": 2,
        "called": True,
        "deleted_products": 3,
        "deleted_groups": 1,
        "resync_queued": True,
    }


@pytest.mark.asyncio
async def test_apply_records_deleted_products_for_audit(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": True,
    }
    rows = [_make_row("A-1")]
    deps = _make_deps(
        pg_pool,
        rows,
        upsert_results={"A-1": {"status": "created", "product_id": 6001}},
        finalize_result={
            "deleted_products": 2,
            "deleted_groups": 0,
            "resync_queued": True,
            "deleted": [
                {"product_id": 7001, "sku": "OLD-1"},
                {"product_id": 7002, "sku": None},
            ],
        },
    )

    await run_apply(deps, job)

    deletions = await pg_pool.fetch(
        "SELECT product_id, sku FROM catalog_import.import_deletions "
        "WHERE job_id = $1 ORDER BY product_id",
        job_id,
    )
    assert [(d["product_id"], d["sku"]) for d in deletions] == [
        (7001, "OLD-1"),
        (7002, None),
    ]

    # Сам список не должен попадать в stats (только агрегаты).
    result = await get_job(pg_pool, job_id)
    assert "deleted" not in result["stats"]["finalize"]
    assert result["stats"]["finalize"]["deleted_products"] == 2

    await pg_pool.execute("DELETE FROM catalog_import.import_deletions WHERE job_id = $1", job_id)


@pytest.mark.asyncio
async def test_apply_finalize_uses_parsed_row_skus_not_only_upsertable_products(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    # ГЛАВНЫЙ инвариант delete_missing: строка с ОЖИДАЮЩЕЙ маппинга категорией
    # не грузится в товары, но её SKU ОБЯЗАН попасть в finalize — иначе
    # следующий синк удалит ранее загруженные товары этой категории.
    #
    # Сценарий смешанный намеренно. Инвариант — про СОСТАВ набора, и проверять
    # его нужно там, где finalize вообще выполняется. В вырожденном варианте
    # («ожидающая строка единственная») записанных ноль, и удаление теперь
    # пропускается целиком — см. test_finalize_skipped_when_nothing_was_written:
    # набор из строк, ни одна из которых не поехала в каталог, ничего не
    # подтверждает, и именно на нём потеряли каталоги компании 41 и 2.
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": True,
    }
    await seed_category("Стулья")
    rows = [_make_row("A-1", category="Стулья"), _make_row("A-2", category="Missing")]
    products_seen: list[dict] = []
    finalize_skus_seen: list[list[str]] = []
    deps = _make_deps(
        pg_pool,
        rows,
        upsert_results={
            "A-1": {"status": "created", "product_id": 2001},
            "A-2": {"status": "created", "product_id": 2002},
        },
        products_seen=products_seen,
        finalize_skus_seen=finalize_skus_seen,
    )

    try:
        await run_apply(deps, job)

        result = await get_job(pg_pool, job_id)
        # в upsert поехали обе: A-2 — без категории
        assert [p["sku"] for p in products_seen] == ["A-1", "A-2"]
        # ...а в finalize — ОБЕ, иначе A-2 удалили бы как пропавший
        assert finalize_skus_seen == [["A-1", "A-2"]]
        assert result["stats"]["finalize"]["called"] is True
        assert result["stats"]["finalize"]["all_skus_count"] == 2
        assert result["stats"]["skipped_pending_category"] == 1
        # часть загружена + часть pending → не failed, а done_with_warnings.
        assert result["status"] == "done_with_warnings"
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
            company_id,
        )


@pytest.mark.asyncio
async def test_apply_pending_category_written_without_category_and_seeded(
    pg_pool, insert_job, fresh_company_id
) -> None:
    # Строка с pending-категорией (маппинг не засеян): товар пишется БЕЗ категории
    # (category_id=None, source_category_norm — путь папки), путь засевается в
    # category_mappings как pending, статус done_with_warnings.
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row(category="Missing")]
    products_seen: list[dict] = []
    deps = _make_deps(pg_pool, rows, products_seen=products_seen)

    try:
        await run_apply(deps, job)

        result = await get_job(pg_pool, job_id)
        assert [p["sku"] for p in products_seen] == ["A-1"]
        assert products_seen[0]["category_id"] is None
        assert products_seen[0]["source_category_norm"] == "missing"
        assert result["status"] == "done_with_warnings"
        assert result["stats"]["created"] == 1
        assert result["stats"]["skipped_pending_category"] == 1
        assert result["stats"]["error_count"] == 0
        assert result.get("error_text") in (None, "")

        pending = await category_mappings.list_mappings(
            pg_pool, company_id, unmapped=True, limit=10, offset=0
        )
        assert [p["source_path_norm"] for p in pending] == ["missing"]
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
            company_id,
        )


@pytest.mark.asyncio
async def test_apply_mapped_and_pending_mix(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    # Смешанный файл: одна строка сопоставлена, другая pending. Сопоставленная
    # грузится, pending пропускается и засевается, статус done_with_warnings.
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row("A-1", category="Стулья"), _make_row("A-2", category="Столы")]
    products_seen: list[dict] = []
    upsert_results = {
        "A-1": {"status": "created", "product_id": 8001},
        "A-2": {"status": "created", "product_id": 8002},
    }
    deps = _make_deps(pg_pool, rows, upsert_results=upsert_results, products_seen=products_seen)

    await run_apply(deps, job)

    result = await get_job(pg_pool, job_id)
    assert [p["sku"] for p in products_seen] == ["A-1", "A-2"]
    assert result["status"] == "done_with_warnings"
    assert result["stats"]["created"] == 2
    assert result["stats"]["skipped_pending_category"] == 1
    assert result["stats"]["error_count"] == 0
    # pending "Столы" засеян
    pending = await category_mappings.list_mappings(
        pg_pool, company_id, unmapped=True, limit=10, offset=0
    )
    assert [p["source_path_norm"] for p in pending] == ["столы"]


@pytest.mark.asyncio
async def test_apply_no_category_row_skipped_and_failed(
    pg_pool, insert_job, fresh_company_id
) -> None:
    # Строка без пути категории (category_source=None): пропускается, считается
    # в no_category, НЕ пишется в pending. 0 загружено, 0 pending → failed.
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row(category=None)]
    products_seen: list[dict] = []
    deps = _make_deps(pg_pool, rows, products_seen=products_seen)

    try:
        await run_apply(deps, job)

        result = await get_job(pg_pool, job_id)
        assert products_seen == []
        assert result["status"] == "failed"
        assert "Ни один товар" in result["error_text"]
        assert result["stats"]["no_category"] == 1
        assert result["stats"]["skipped_pending_category"] == 0
        # ничего не засеяно
        pending = await category_mappings.list_mappings(
            pg_pool, company_id, unmapped=True, limit=10, offset=0
        )
        assert pending == []
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
            company_id,
        )


@pytest.mark.asyncio
async def test_apply_reruns_seed_pending_idempotently(
    pg_pool, insert_job, fresh_company_id
) -> None:
    # Повторный apply с той же pending-категорией не плодит дублей; last_seen
    # обновляется.
    company_id = fresh_company_id
    job = {
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row(category="Missing")]

    try:
        job_id_1 = await insert_job(company_id=company_id)
        await run_apply(_make_deps(pg_pool, rows), {**job, "id": job_id_1})
        first = await category_mappings.list_mappings(
            pg_pool, company_id, unmapped=True, limit=10, offset=0
        )
        assert len(first) == 1
        first_seen = first[0]["last_seen_at"]

        job_id_2 = await insert_job(company_id=company_id)
        await run_apply(_make_deps(pg_pool, rows), {**job, "id": job_id_2})
        second = await category_mappings.list_mappings(
            pg_pool, company_id, unmapped=True, limit=10, offset=0
        )
        assert len(second) == 1
        assert second[0]["last_seen_at"] >= first_seen
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
            company_id,
        )


@pytest.mark.asyncio
async def test_apply_seeds_pending_with_product_count(
    pg_pool, insert_job, fresh_company_id
) -> None:
    # Число товаров на каждую ожидающую категорию засевается в product_count.
    company_id = fresh_company_id
    job = {
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    # 3 строки под "Missing", 1 под "Other" — обе категории ожидают маппинга.
    rows = [
        _make_row(sku="M-1", category="Missing"),
        _make_row(sku="M-2", category="Missing"),
        _make_row(sku="M-3", category="Missing"),
        _make_row(sku="O-1", category="Other"),
    ]
    try:
        job_id = await insert_job(company_id=company_id)
        await run_apply(_make_deps(pg_pool, rows), {**job, "id": job_id})

        pending = await category_mappings.list_mappings(
            pg_pool, company_id, unmapped=True, limit=10, offset=0
        )
        counts = {r["source_path_raw"]: r["product_count"] for r in pending}
        assert counts == {"Missing": 3, "Other": 1}
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
            company_id,
        )


@pytest.mark.asyncio
async def test_apply_error_count_excludes_pending_and_no_category(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    # error_count = parse_errors + product_issues; pending и no_category в него
    # не входят.
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [
        _make_row("A-1", category="Стулья"),
        _make_row("A-2", category="Столы"),  # pending — уходит в upsert без категории
        _make_row("A-3", category=None),  # no_category — не уходит вовсе
    ]
    # A-2 api-server принимает (пишет без категории) — pending сам по себе не
    # ошибка, поэтому и попадает в успешные, а не в product_issues.
    upsert_results = {
        "A-1": {"status": "created", "product_id": 9001},
        "A-2": {"status": "created", "product_id": 9002},
    }
    deps = _make_deps(pg_pool, rows, upsert_results=upsert_results)

    await run_apply(deps, job)

    result = await get_job(pg_pool, job_id)
    stats = result["stats"]
    assert stats["error_count"] == 0
    assert stats["skipped_pending_category"] == 1
    assert stats["no_category"] == 1
    assert stats["created"] == 2
    assert result["status"] == "done_with_warnings"


@pytest.mark.asyncio
async def test_apply_reports_incremental_progress(
    pg_pool, insert_job, fresh_company_id, seed_category, monkeypatch
) -> None:
    from catalog_importer.services import jobs as jobs_module

    await seed_category("Стулья")

    snapshots: list[tuple[int, int]] = []

    async def fake_update_progress(pool, *, job_id, processed, total, step=None):
        snapshots.append((processed, total))

    monkeypatch.setattr(jobs_module, "update_progress", fake_update_progress)

    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row("A-1"), _make_row("A-2"), _make_row("A-3")]
    upsert_results = {
        "A-1": {"status": "created", "product_id": 6001},
        "A-2": {"status": "created", "product_id": 6002},
        "A-3": {"status": "created", "product_id": 6003},
    }
    deps = _make_deps(pg_pool, rows, upsert_results=upsert_results)
    deps.batch_size = 1

    await run_apply(deps, job)

    assert snapshots, "apply reported no progress"
    assert [p for p, _ in snapshots] == [1, 2, 3]
    assert all(total == 3 for _, total in snapshots)


@pytest.mark.asyncio
async def test_feed_apply_finalizes_with_union_of_company_feeds(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    # Каталог компании с несколькими фидами размазан по источникам: синк одного
    # фида ОБЯЗАН видеть SKU остальных, иначе finalize удалит их товары как
    # «пропавшие», и два фида будут затирать друг друга по очереди.
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)

    mine = await feed_sources.create(
        pg_pool, company_id=company_id, url="https://a.test/f.yml", interval_hours=6
    )
    neighbour = await feed_sources.create(
        pg_pool, company_id=company_id, url="https://b.test/f.yml", interval_hours=6
    )
    await feed_source_skus.replace(pg_pool, neighbour["id"], ["B-1", "B-2"])

    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": True,
        "feed_source_id": mine["id"],
    }
    rows = [_make_row("A-1")]
    finalize_skus_seen: list[list[str]] = []
    deps = _make_deps(pg_pool, rows, finalize_skus_seen=finalize_skus_seen)

    try:
        await run_apply(deps, job)

        assert sorted(finalize_skus_seen[0]) == ["A-1", "B-1", "B-2"]
        # набор собственного источника перезаписан свежим импортом
        assert await feed_source_skus.list_for_company(pg_pool, company_id) != []
    finally:
        await feed_sources.delete(pg_pool, mine["id"])
        await feed_sources.delete(pg_pool, neighbour["id"])


@pytest.mark.asyncio
async def test_manual_apply_keeps_own_skus_only(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    # Ручная загрузка остаётся при прежней семантике «в файле весь каталог»:
    # объединение по фидам к ней не применяется.
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)

    feed = await feed_sources.create(
        pg_pool, company_id=company_id, url="https://c.test/f.yml", interval_hours=6
    )
    await feed_source_skus.replace(pg_pool, feed["id"], ["B-1"])

    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": True,
    }
    finalize_skus_seen: list[list[str]] = []
    deps = _make_deps(pg_pool, [_make_row("A-1")], finalize_skus_seen=finalize_skus_seen)

    try:
        await run_apply(deps, job)
        assert finalize_skus_seen == [["A-1"]]
    finally:
        await feed_sources.delete(pg_pool, feed["id"])


@pytest.mark.asyncio
async def test_zero_written_reason_names_the_cause() -> None:
    # Глухое «Ни один товар не записан» не давало понять, что чинить: причина
    # лежит в stats рядом.
    no_category, code = _zero_written_reason(
        {"parsed_rows": 33, "no_category": 33, "error_count": 0}
    )
    assert "33 из 33" in no_category
    assert "категор" in no_category
    # Кодом, а не подстрокой: экран строит выход по коду, и поиск слова
    # «категор» в тексте ломался бы от любой правки формулировки.
    assert code == "no_category"

    errors, code = _zero_written_reason(
        {"parsed_rows": 5, "no_category": 0, "error_count": 5}
    )
    assert "5 строк отклонено" in errors
    assert code == "rows_rejected"

    fallback, code = _zero_written_reason(
        {"parsed_rows": 2, "no_category": 0, "error_count": 0}
    )
    assert "api-server" in fallback
    assert code == "nothing_written"


@pytest.mark.asyncio
async def test_failed_apply_does_not_overwrite_feed_sku_set(
    pg_pool, insert_job, fresh_company_id
) -> None:
    # Поставщик отдал обрезанный каталог, apply упал с нулём записанных. Если бы
    # обрезанный набор стал сохранённым, следующий синк соседнего фида объединил
    # бы его и удалил недостающие товары как «пропавшие».
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    feed = await feed_sources.create(
        pg_pool, company_id=company_id, url="https://truncated.test/f.yml", interval_hours=6
    )
    await feed_source_skus.replace(pg_pool, feed["id"], ["OLD-1", "OLD-2", "OLD-3"])

    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
        "feed_source_id": feed["id"],
    }
    # категория не засеяна, но строка теперь ВСЁ РАВНО уходит в upsert без
    # категории — здесь api-server её отклоняет (эмулируем пустым
    # upsert_results), чтобы created+updated остался 0 для сценария теста.
    rows = [_make_row("TRUNCATED-1", category="Missing")]
    deps = _make_deps(pg_pool, rows, upsert_results={})

    try:
        await run_apply(deps, job)

        result = await get_job(pg_pool, job_id)
        assert result["stats"]["created"] + result["stats"]["updated"] == 0
        # набор остался с прошлого успешного синка
        assert sorted(await feed_source_skus.list_for_company(pg_pool, company_id)) == [
            "OLD-1",
            "OLD-2",
            "OLD-3",
        ]
    finally:
        await feed_sources.delete(pg_pool, feed["id"])
        await pg_pool.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1", company_id
        )


# ─────────────────────────────────────────────────────────
# finalize = удаление. Два инцидента, оба воспроизведены буквально.
# ─────────────────────────────────────────────────────────


def test_finalize_unsafe_reason_manual_vs_feed() -> None:
    """Автосинк фида закрыт fail-closed; ручная загрузка с подтверждённым
    чекбоксом «Удалить остальное» не блокируется."""
    # Автосинк фида
    assert (
        finalize_unsafe_reason(
            feed_source_id="feed-1",
            written_with_category=0,
            parse_errors_count=0,
        )
        == "nothing_written"
    )
    assert (
        finalize_unsafe_reason(
            feed_source_id="feed-1",
            written_with_category=1,
            parse_errors_count=2,
        )
        == "incomplete_read"
    )
    assert (
        finalize_unsafe_reason(
            feed_source_id="feed-1",
            written_with_category=1,
            parse_errors_count=0,
        )
        is None
    )
    # Ручной импорт файла (feed_source_id=None)
    assert (
        finalize_unsafe_reason(
            feed_source_id=None,
            written_with_category=0,
            parse_errors_count=0,
        )
        is None
    )
    assert (
        finalize_unsafe_reason(
            feed_source_id=None,
            written_with_category=0,
            parse_errors_count=3,
        )
        is None
    )


@pytest.mark.asyncio
async def test_finalize_skipped_when_nothing_was_written(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """Компания 41 (38 товаров) и компания 2 (7399 товаров), июль и сентябрь.

    Категория не сопоставлена → записано ноль → набор SKU ничем не подтверждён.
    Раньше finalize всё равно звался и сносил каталог по списку товаров,
    которых в каталоге нет.

    С Task 6 строка с ожидающей категорией сама по себе уже не значит «записано
    ноль» — она уходит в upsert без категории и обычно пишется. Ноль здесь
    получаем тем, что api-server отклоняет строку (пустой upsert_results) —
    инвариант «ничего не записано → finalize пропускается» должен защищать и
    такой случай, а не только «категория ещё не сопоставлена».
    """
    company_id = fresh_company_id
    feed = await feed_sources.create(
        pg_pool, company_id=company_id, url="https://x/zero.yml", interval_hours=6
    )
    try:
        job_id = await insert_job(company_id=company_id, feed_source_id=feed["id"])
        job = {
            "id": job_id,
            "company_id": company_id,
            "file_path": "/tmp/x.xlsx",
            "importer_slug": "xlsx",
            "delete_missing": True,
            "feed_source_id": feed["id"],
        }
        finalize_called: list = []
        # категорию намеренно НЕ сопоставляем — строка уйдёт в pending; api-server
        # её всё равно отклоняет (upsert_results={}), чтобы имитировать «ничего не
        # записано».
        deps = _make_deps(
            pg_pool, [_make_row()], upsert_results={}, finalize_called=finalize_called
        )

        await run_apply(deps, job)

        result = await get_job(pg_pool, job_id)
        assert result["stats"]["created"] == 0
        assert result["stats"]["skipped_pending_category"] == 1
        assert finalize_called == [], "нулевая запись не может подтверждать удаление"
        assert result["stats"]["finalize"]["called"] is False
        assert result["stats"]["finalize"]["skipped_reason"] == "nothing_written"
        # сама задача по-прежнему не считается провалом — категорию просто ждут
        assert result["status"] == "done_with_warnings"
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
        )


@pytest.mark.asyncio
async def test_finalize_skipped_when_every_row_was_written_without_category(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """Все папки фида ждут сопоставления — товары записаны, но БЕЗ категории.

    С Task 6 такие строки уходят в upsert и api-server их создаёт, так что
    `successful` больше не ноль. Удаление же по-прежнему обязано пропуститься:
    это ровно фид компании 2 (7399 товаров по файлу с несопоставленной
    категорией), и то, что строки теперь лежат в каталоге без категории, набор
    SKU ничем не подтверждает. Иначе finalize снёс бы всё, чего нет в
    объединении наборов, — например, товары, загруженные файлом.
    """
    company_id = fresh_company_id
    feed = await feed_sources.create(
        pg_pool, company_id=company_id, url="https://x/nocat.yml", interval_hours=6
    )
    job_id = await insert_job(company_id=company_id, feed_source_id=feed["id"])
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": True,
        "feed_source_id": feed["id"],
    }
    rows = [_make_row("A-1", category="Паркет"), _make_row("A-2", category="Доска")]
    products_seen: list[dict] = []
    finalize_called: list = []
    deps = _make_deps(
        pg_pool,
        rows,
        upsert_results={
            "A-1": {"status": "created", "product_id": 3001},
            "A-2": {"status": "updated", "product_id": 3002},
        },
        products_seen=products_seen,
        finalize_called=finalize_called,
    )

    try:
        await run_apply(deps, job)

        result = await get_job(pg_pool, job_id)
        # строки поехали и записались — без категории, с ключом папки
        assert [p["sku"] for p in products_seen] == ["A-1", "A-2"]
        assert all(p["category_id"] is None for p in products_seen)
        assert result["stats"]["created"] == 1
        assert result["stats"]["updated"] == 1
        # ...но подтверждением для удаления это не служит
        assert finalize_called == [], "товары без категории не подтверждают удаление"
        assert result["stats"]["finalize"]["called"] is False
        assert result["stats"]["finalize"]["skipped_reason"] == "nothing_written"
        assert result["status"] == "done_with_warnings"
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
            company_id,
        )
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
        )


@pytest.mark.asyncio
async def test_finalize_skipped_when_feed_was_read_incompletely(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    """У товара, упавшего на разборе, SKU не существует — строка не построена.

    Значит его нет и в наборе, и от «поставщик снял с продажи» он неотличим.
    Читать неполно и удалять по этому чтению нельзя.
    """
    await seed_category("Стулья")
    company_id = fresh_company_id
    feed = await feed_sources.create(
        pg_pool, company_id=company_id, url="https://x/partial.yml", interval_hours=6
    )
    try:
        job_id = await insert_job(company_id=company_id, feed_source_id=feed["id"])
        job = {
            "id": job_id,
            "company_id": company_id,
            "file_path": "/tmp/x.xlsx",
            "importer_slug": "xlsx",
            "delete_missing": True,
            "feed_source_id": feed["id"],
        }
        finalize_called: list = []
        deps = _make_deps(
            pg_pool,
            [_make_row()],
            parse_errors=["Товар 178375301304: цена — цена пуста"],
            finalize_called=finalize_called,
        )

        await run_apply(deps, job)

        result = await get_job(pg_pool, job_id)
        assert result["stats"]["created"] == 1, "успешные строки всё равно записываются"
        assert finalize_called == []
        assert result["stats"]["finalize"]["skipped_reason"] == "incomplete_read"
        assert result["stats"]["finalize"]["parse_errors"] == 1
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
        )


@pytest.mark.asyncio
async def test_manual_apply_runs_finalize_without_category(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """Ручной импорт файла с товаром без категории и явно включённой галочкой
    «Удалить товары, которых нет в файле» должен вызвать finalize и завершиться
    с предупреждением, а не упасть."""
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": True,
    }
    finalize_called: list = []
    finalize_skus: list = []
    deps = _make_deps(
        pg_pool,
        [_make_row("A-1", category=None)],
        upsert_results={},
        finalize_called=finalize_called,
        finalize_skus_seen=finalize_skus,
        finalize_result={
            "deleted_products": 5,
            "deleted_groups": 1,
            "deleted": [{"product_id": 10, "sku": "OLD-1"}],
        },
    )

    await run_apply(deps, job)

    result = await get_job(pg_pool, job_id)
    assert finalize_called == [True]
    assert finalize_skus == [["A-1"]]
    assert result["stats"]["finalize"]["called"] is True
    assert result["stats"]["finalize"]["deleted_products"] == 5
    assert "skipped_reason" not in result["stats"]["finalize"]
    assert result["status"] == "done_with_warnings"


@pytest.mark.asyncio
async def test_manual_apply_runs_finalize_with_parse_errors_and_blind_sibling(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """Ручной импорт не блокируется ни замечаниями парсинга, ни несинкнутым фидом."""
    company_id = fresh_company_id
    await feed_sources.create(
        pg_pool, company_id=company_id, url="https://x/blind.yml", interval_hours=6
    )
    try:
        job_id = await insert_job(company_id=company_id)
        job = {
            "id": job_id,
            "company_id": company_id,
            "file_path": "/tmp/x.xlsx",
            "importer_slug": "xlsx",
            "delete_missing": True,
        }
        finalize_called: list = []
        deps = _make_deps(
            pg_pool,
            [_make_row("A-1", category="Новая папка")],
            parse_errors=["Строка 3: цена пуста"],
            upsert_results={"A-1": {"status": "created", "product_id": 4001}},
            finalize_called=finalize_called,
            finalize_result={"deleted_products": 3, "deleted_groups": 0},
        )

        await run_apply(deps, job)

        result = await get_job(pg_pool, job_id)
        assert finalize_called == [True]
        assert result["stats"]["finalize"]["called"] is True
        assert result["stats"]["finalize"]["deleted_products"] == 3
        assert "skipped_reason" not in result["stats"]["finalize"]
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
            company_id,
        )
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
        )


@pytest.mark.asyncio
async def test_finalize_still_runs_on_a_clean_apply(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    """Защиты не должны выключить удаление там, где оно и задумано."""
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": True,
    }
    finalize_called: list = []
    finalize_skus: list = []
    deps = _make_deps(
        pg_pool,
        [_make_row()],
        finalize_called=finalize_called,
        finalize_skus_seen=finalize_skus,
        finalize_result={"deleted_products": 0, "deleted_groups": 0},
    )

    await run_apply(deps, job)

    result = await get_job(pg_pool, job_id)
    assert finalize_called == [True]
    assert finalize_skus == [["A-1"]]
    assert result["stats"]["finalize"]["called"] is True
    assert "skipped_reason" not in result["stats"]["finalize"]


@pytest.mark.asyncio
async def test_incomplete_read_still_stores_the_sku_set(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    """Ошибка разбора не должна оставлять фид БЕЗ набора SKU.

    Гейт finalize и гейт replace защищают от разного. Если ошибка разбора
    отменяет ещё и сохранение набора, товары этого фида не защищены ничем — и
    финализация СОСЕДНЕГО фида, отработавшего чисто, снесёт их по объединению,
    в котором этого набора нет. Ровно тот механизм, ради которого гейт и писался.
    """
    await seed_category("Стулья")
    company_id = fresh_company_id
    feed_a = await feed_sources.create(
        pg_pool, company_id=company_id, url="https://x/a.yml", interval_hours=6
    )
    try:
        job_id = await insert_job(company_id=company_id)
        job = {
            "id": job_id,
            "company_id": company_id,
            "file_path": "/tmp/x.xlsx",
            "importer_slug": "xlsx",
            "delete_missing": True,
            "feed_source_id": feed_a["id"],
        }
        finalize_called: list = []
        deps = _make_deps(
            pg_pool,
            [_make_row("A-1"), _make_row("A-2")],
            parse_errors=["Категория 42: родитель не найден в дереве, путь усечён"],
            upsert_results={
                "A-1": {"status": "created", "product_id": 1},
                "A-2": {"status": "created", "product_id": 2},
            },
            finalize_called=finalize_called,
        )

        await run_apply(deps, job)

        # удалять по недочитанному фиду не стали...
        assert finalize_called == []
        result = await get_job(pg_pool, job_id)
        assert result["stats"]["finalize"]["skipped_reason"] == "incomplete_read"
        # ...но записанные товары обязаны быть защищены от соседей
        stored = await feed_source_skus.list_for_company(pg_pool, company_id)
        assert sorted(stored) == ["A-1", "A-2"]
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
        )


@pytest.mark.asyncio
async def test_finalize_skipped_while_a_sibling_feed_has_no_sku_set(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    """Объединение полно настолько, насколько полон худший набор компании."""
    await seed_category("Стулья")
    company_id = fresh_company_id
    feed_a = await feed_sources.create(
        pg_pool, company_id=company_id, url="https://x/a.yml", interval_hours=6
    )
    # сосед, который ни разу не синхронизировался успешно — набора у него нет
    await feed_sources.create(
        pg_pool, company_id=company_id, url="https://x/b.yml", interval_hours=6,
        title="Второй фид",
    )
    try:
        job_id = await insert_job(company_id=company_id)
        job = {
            "id": job_id,
            "company_id": company_id,
            "file_path": "/tmp/x.xlsx",
            "importer_slug": "xlsx",
            "delete_missing": True,
            "feed_source_id": feed_a["id"],
        }
        finalize_called: list = []
        deps = _make_deps(pg_pool, [_make_row("A-1")], finalize_called=finalize_called)

        await run_apply(deps, job)

        result = await get_job(pg_pool, job_id)
        assert finalize_called == [], "нельзя удалять, пока сосед не защищён набором"
        assert result["stats"]["finalize"]["skipped_reason"] == "sibling_without_skus"
        assert result["stats"]["finalize"]["blind_sources"] == ["Второй фид"]
        # свой набор при этом записан
        assert await feed_source_skus.list_for_company(pg_pool, company_id) == ["A-1"]
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
        )


@pytest.mark.asyncio
async def test_nothing_parsed_writes_string_errors_and_coded_reasons(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """У apply своя ветка «не разобралось ничего», отдельная от build_apply_summary."""
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": True,
    }
    deps = _make_deps(
        pg_pool,
        [],
        parse_errors=[
            ParseIssue(code="sku_missing", subject="Offer 7", text="нет vendorCode и id"),
        ],
    )

    await run_apply(deps, job)

    stats = (await get_job(pg_pool, job_id))["stats"]
    if isinstance(stats, str):
        stats = json.loads(stats)
    assert stats["parse_errors"] == ["Offer 7: нет vendorCode и id"]
    assert stats["parse_reasons"][0]["code"] == "sku_missing"


@pytest.mark.asyncio
async def test_apply_reindexes_when_finalize_was_skipped(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """Все папки ждут сопоставления — товары записаны, но finalize пропущен.

    Ровно случай первого импорта: единственная папка «Диван» не сопоставлена,
    товар уходит в upsert без категории, `written_with_category == 0` и
    finalize не зовётся. Поиск тогда не обновлялся вовсе: кабинет рисуется из
    него (list-эндпоинтов нет), и вкладка «Ждут категории» — это запрос
    `category_id:=0`. Компания видела папку в очереди и не видела товара.
    """
    company_id = fresh_company_id
    feed = await feed_sources.create(
        pg_pool, company_id=company_id, url="https://x/first.yml", interval_hours=6
    )
    job_id = await insert_job(
        company_id=company_id, phase="apply", feed_source_id=feed["id"]
    )
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": True,
        "feed_source_id": feed["id"],
    }
    rows = [_make_row("P-100/101", category="Диван")]
    finalize_called: list = []
    reindex_calls: list = []
    deps = _make_deps(
        pg_pool,
        rows,
        upsert_results={"P-100/101": {"status": "created", "product_id": 91300}},
        finalize_called=finalize_called,
        reindex_calls=reindex_calls,
    )

    try:
        await run_apply(deps, job)

        result = await get_job(pg_pool, job_id)
        assert finalize_called == [], "удаление по несопоставленным папкам по-прежнему запрещено"
        assert result["stats"]["finalize"]["skipped_reason"] == "nothing_written"
        assert reindex_calls == [(company_id, [91300], False)]
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
            company_id,
        )
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
        )


@pytest.mark.asyncio
async def test_apply_reindexes_once_with_the_products_finalize_removed(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    """finalize больше не переиндексирует сам — удалённые им товары едут в тот же запрос."""
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, phase="apply")
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": True,
    }
    rows = [_make_row()]
    finalize_called: list = []
    reindex_calls: list = []
    deps = _make_deps(
        pg_pool,
        rows,
        upsert_results={"A-1": {"status": "created", "product_id": 6001}},
        finalize_called=finalize_called,
        finalize_result={
            "deleted_products": 1,
            "deleted": [{"product_id": 77, "sku": "OLD"}],
        },
        reindex_calls=reindex_calls,
    )

    await run_apply(deps, job)

    assert finalize_called == [True]
    assert reindex_calls == [(company_id, [77, 6001], False)]


@pytest.mark.asyncio
async def test_apply_does_not_reindex_when_nothing_was_written(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    """Ни одной строки api-server не принял — задача закончилась, но менять нечего."""
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, phase="apply")
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": True,
    }
    rows = [_make_row()]
    reindex_calls: list = []
    deps = _make_deps(
        pg_pool,
        rows,
        upsert_results={"A-1": {"status": "error", "errors": ["нет цены"]}},
        reindex_calls=reindex_calls,
    )

    await run_apply(deps, job)

    result = await get_job(pg_pool, job_id)
    assert result["status"] == "failed"
    assert reindex_calls == []
    assert result["stats"]["reindex"] == {"called": False, "reason": "no_changes"}


@pytest.mark.asyncio
async def test_apply_does_not_reindex_products_the_import_did_not_change(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    """Тот же файл второй раз: api-server отвечает `updated`, но `changed: false`."""
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, phase="apply")
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row("A-1"), _make_row("A-2")]
    reindex_calls: list = []
    deps = _make_deps(
        pg_pool,
        rows,
        upsert_results={
            "A-1": {"status": "updated", "product_id": 8001, "changed": False},
            "A-2": {"status": "updated", "product_id": 8002, "changed": True},
        },
        reindex_calls=reindex_calls,
    )

    await run_apply(deps, job)

    assert reindex_calls == [(company_id, [8002], False)]


@pytest.mark.asyncio
async def test_apply_reindexes_what_was_written_before_a_cancel(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    """Отмена посреди apply — записанные батчи уже в каталоге и тоже изменения."""
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, phase="apply")
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row("A-1"), _make_row("A-2"), _make_row("A-3")]
    reindex_calls: list = []
    deps = _make_deps(
        pg_pool,
        rows,
        upsert_results={
            f"A-{i}": {"status": "created", "product_id": 9000 + i} for i in (1, 2, 3)
        },
        reindex_calls=reindex_calls,
        cancel_after_batches=1,
    )

    await run_apply(deps, job)

    result = await get_job(pg_pool, job_id)
    assert result["status"] == "cancelled"
    assert reindex_calls == [(company_id, [9001], False)]


@pytest.mark.asyncio
async def test_apply_leaves_reindex_to_image_completion_when_photos_are_queued(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """Фото ещё качаются — задача не закончилась, поиск обновит конец фото.

    Список изменённых товаров остаётся в базе: его заберёт `image_runner`
    вместе с товарами, которым фото прикрепятся.
    """
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, phase="apply")
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row("P-1", category="Диван", image_urls=("https://example.com/1.jpg",))]
    reindex_calls: list = []
    deps = _make_deps(
        pg_pool,
        rows,
        upsert_results={"P-1": {"status": "created", "product_id": 7001}},
        reindex_calls=reindex_calls,
    )

    try:
        await run_apply(deps, job)

        result = await get_job(pg_pool, job_id)
        assert result["status"] == "downloading_images"
        assert reindex_calls == []
        assert "reindex" not in result["stats"]
        assert await _changed_rows(pg_pool, job_id) == [7001]
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
            company_id,
        )



@pytest.mark.asyncio
async def test_apply_closes_the_job_if_photos_finished_before_its_status(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """Фото успели закончиться до записи `downloading_images` — задачу закрывает apply."""
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, phase="apply")
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    rows = [_make_row("P-1", category="Диван", image_urls=("https://example.com/1.jpg",))]
    deps = _make_deps(
        pg_pool,
        rows,
        upsert_results={"P-1": {"status": "created", "product_id": 7101}},
    )

    try:
        with patch(
            "catalog_importer.workers.pipeline.apply.finish_job_if_images_complete",
            new_callable=AsyncMock,
        ) as finish:
            await run_apply(deps, job)

        finish.assert_awaited_once_with(
            deps, {"job_id": job_id, "company_id": company_id}
        )
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
            company_id,
        )


@pytest.mark.asyncio
async def test_a_failing_reindex_does_not_turn_a_finished_apply_into_a_failure(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    """Сбой базы в переиндексации не доходит до раннера: итог и отчёт остаются."""
    await seed_category("Стулья")
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, phase="apply")
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    deps = _make_deps(
        pg_pool,
        [_make_row()],
        upsert_results={"A-1": {"status": "created", "product_id": 7201}},
    )

    with (
        patch(
            "catalog_importer.workers.pipeline.apply.job_reindex.reindex_if_finished",
            new=AsyncMock(side_effect=RuntimeError("БД недоступна")),
        ),
        patch(
            "catalog_importer.workers.pipeline.apply._report_job", new_callable=AsyncMock
        ) as report,
    ):
        await run_apply(deps, job)

    assert (await get_job(pg_pool, job_id))["status"] == "done"
    report.assert_awaited_once()



@pytest.mark.asyncio
async def test_apply_reports_drafts_and_real_changes(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """Файл пользователя: один товар без фото, папка «Диван» не сопоставлена.

    Экран писал «Всё прошло гладко» и «Обновлено: 1», хотя товар остался
    черновиком и ничего в нём не поменялось.
    """
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, phase="apply")
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "delete_missing": False,
    }
    from dataclasses import replace

    rows = [replace(_make_row("P-100/101", category="Диван"), is_published=True)]
    deps = _make_deps(
        pg_pool,
        rows,
        upsert_results={
            "P-100/101": {
                "status": "updated", "product_id": 91300,
                "changed": False, "published": False,
            },
        },
    )

    try:
        await run_apply(deps, job)

        stats = (await get_job(pg_pool, job_id))["stats"]
        assert stats["updated"] == 1
        assert stats["changed"] == 0
        assert stats["drafts"] == {"no_photos": 1, "publish_off": 0, "categorized": 0}
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.category_mappings WHERE company_id = $1",
            company_id,
        )
