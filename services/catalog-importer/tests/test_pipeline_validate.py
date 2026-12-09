"""Integration tests for run_validate pipeline."""

import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio

from catalog_importer.importers.common.category_path import normalize_path
from catalog_importer.importers.xlsx import ProductRow
from catalog_importer.importers.xlsx.product_row import ParseIssue
from catalog_importer.services import category_mappings, feed_sources
from catalog_importer.services.jobs import get_job
from catalog_importer.workers.pipeline.validate import run_validate


def _make_row(sku: str = "A-1", category: str | None = "Стулья") -> ProductRow:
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
    existing_skus=None,
):
    if parse_errors is None:
        parse_errors = []
    if upsert_results is None:
        upsert_results = {"A-1": {"status": "ok"}}
    if existing_skus is None:
        existing_skus = set()

    async def mock_upsert_products(company_id, products, *, mode):
        return {p["sku"]: upsert_results.get(p["sku"], {"status": "ok"}) for p in products}

    class MockApi:
        async def upsert_products_batch(self, company_id, products, *, mode):
            return await mock_upsert_products(company_id, products, mode=mode)

        async def existing_skus_with_deletable(self, company_id, skus):
            return set(existing_skus), 0

    return SimpleNamespace(
        pool=pool,
        api=MockApi(),
        get_parser=lambda slug: SimpleNamespace(parse_file=lambda path, **_: (rows, parse_errors)),
        batch_size=100,
    )


@pytest.mark.asyncio
async def test_validate_happy_path_sets_awaiting_apply(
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
    }
    rows = [_make_row()]
    deps = _make_deps(pg_pool, rows)

    await run_validate(deps, job)

    result = await get_job(pg_pool, job_id)
    assert result["status"] == "awaiting_apply"
    assert result["progress"] == 100
    assert result["stats"]["parsed_rows"] == 1
    assert result["stats"]["created"] == 1
    assert result["stats"]["updated"] == 0
    assert result["stats"]["skipped_pending_category"] == 0
    assert result["stats"]["no_category"] == 0


@pytest.mark.asyncio
async def test_validate_counts_existing_skus_as_updates(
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
    }
    deps = _make_deps(
        pg_pool,
        [_make_row("A-1"), _make_row("A-2")],
        upsert_results={
            "A-1": {"status": "ok"},
            "A-2": {"status": "ok"},
        },
        existing_skus={"A-2"},
    )

    await run_validate(deps, job)

    result = await get_job(pg_pool, job_id)
    assert result["stats"]["created"] == 1
    assert result["stats"]["updated"] == 1


@pytest.mark.asyncio
async def test_validate_pending_category_sent_without_category_and_seeded(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    # Без засеянного маппинга категория "Стулья" — pending: строка уходит в
    # upsert БЕЗ категории (category_id=None), путь засевается, статус остаётся
    # awaiting_apply (pending — не ошибка).
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
    }
    products_seen: list[dict] = []

    async def mock_upsert(company_id, products, *, mode):
        products_seen.extend(products)
        return {p["sku"]: {"status": "ok"} for p in products}

    class MockApi:
        async def upsert_products_batch(self, company_id, products, *, mode):
            return await mock_upsert(company_id, products, mode=mode)

        async def existing_skus_with_deletable(self, company_id, skus):
            return set(), 0

    deps = SimpleNamespace(
        pool=pg_pool,
        api=MockApi(),
        get_parser=lambda slug: SimpleNamespace(parse_file=lambda path, **_: ([_make_row()], [])),
        batch_size=100,
    )

    await run_validate(deps, job)

    result = await get_job(pg_pool, job_id)
    assert result["status"] == "awaiting_apply"
    assert len(products_seen) == 1
    assert products_seen[0]["category_id"] is None
    assert result["stats"]["skipped_pending_category"] == 1
    assert result["stats"]["created"] == 1
    assert result["stats"]["error_count"] == 0
    # путь засеян как pending
    pending = await category_mappings.list_mappings(
        pg_pool, company_id, unmapped=True, limit=10, offset=0
    )
    assert [p["source_path_norm"] for p in pending] == ["стулья"]


@pytest.mark.asyncio
async def test_validate_only_parse_errors_marks_failed(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
    }
    deps = _make_deps(pg_pool, rows=[], parse_errors=["row 2: пустой sku"])

    await run_validate(deps, job)

    result = await get_job(pg_pool, job_id)
    assert result["status"] == "failed"
    assert "распарсить" in result["error_text"]


@pytest.mark.asyncio
async def test_validate_calls_upsert_in_validate_mode(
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
    }
    rows = [_make_row()]

    modes_seen: list[str] = []

    class TrackingApi:
        async def upsert_products_batch(self, company_id, products, *, mode):
            modes_seen.append(f"prod:{mode}")
            return {p["sku"]: {"status": "ok"} for p in products}

        async def existing_skus_with_deletable(self, company_id, skus):
            modes_seen.append("lookup")
            return set(), 0

    deps = SimpleNamespace(
        pool=pg_pool,
        api=TrackingApi(),
        get_parser=lambda slug: SimpleNamespace(parse_file=lambda path, **_: (rows, [])),
        batch_size=100,
    )

    await run_validate(deps, job)

    assert "prod:validate" in modes_seen
    assert "lookup" in modes_seen


@pytest.mark.asyncio
async def test_validate_auto_apply_enqueues_apply(
    pg_pool, insert_job, fresh_company_id, seed_category, monkeypatch
) -> None:
    import catalog_importer.workers.pipeline.validate as validate_mod

    await seed_category("Стулья")
    calls = []

    async def spy_enqueue_apply(deps, validate_job):
        calls.append(validate_job["id"])

    monkeypatch.setattr(validate_mod, "enqueue_apply", spy_enqueue_apply)

    job_id = await insert_job(company_id=fresh_company_id)
    job = {
        "id": job_id,
        "company_id": fresh_company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "auto_apply": True,
    }
    await run_validate(_make_deps(pg_pool, [_make_row()]), job)

    result = await get_job(pg_pool, job_id)
    assert result["status"] == "awaiting_apply"
    assert calls == [job_id]


@pytest.mark.asyncio
async def test_validate_no_auto_apply_skips_enqueue(
    pg_pool, insert_job, fresh_company_id, seed_category, monkeypatch
) -> None:
    import catalog_importer.workers.pipeline.validate as validate_mod

    await seed_category("Стулья")
    calls = []

    async def spy_enqueue_apply(deps, validate_job):
        calls.append(validate_job["id"])

    monkeypatch.setattr(validate_mod, "enqueue_apply", spy_enqueue_apply)

    job_id = await insert_job(company_id=fresh_company_id)
    job = {
        "id": job_id,
        "company_id": fresh_company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "auto_apply": False,
    }
    await run_validate(_make_deps(pg_pool, [_make_row()]), job)

    assert calls == []


@pytest.mark.asyncio
async def test_validate_failed_does_not_auto_apply(
    pg_pool, insert_job, fresh_company_id, monkeypatch
) -> None:
    import catalog_importer.workers.pipeline.validate as validate_mod

    calls = []

    async def spy_enqueue_apply(deps, validate_job):
        calls.append(validate_job["id"])

    monkeypatch.setattr(validate_mod, "enqueue_apply", spy_enqueue_apply)

    job_id = await insert_job(company_id=fresh_company_id)
    job = {
        "id": job_id,
        "company_id": fresh_company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
        "auto_apply": True,
    }
    # пустой парсинг → failed, apply не ставится даже при auto_apply
    await run_validate(_make_deps(pg_pool, rows=[], parse_errors=["row 2: bad"]), job)

    result = await get_job(pg_pool, job_id)
    assert result["status"] == "failed"
    assert calls == []


# ─────────────────────────────────────────────────────────
# Освобождение лизинга источника на терминальных выходах validate
# ─────────────────────────────────────────────────────────


async def _feed_in_running(pool, company_id):
    """Источник в состоянии, которое ставит планировщик, поставив validate."""
    fs = await feed_sources.create(
        pool, company_id=company_id, url="https://x/feed.yml", interval_hours=6
    )
    await feed_sources.mark_synced(
        pool, fs["id"], status="running", feed_hash="abc", interval_hours=6
    )
    return fs["id"]


@pytest.mark.asyncio
async def test_failed_validate_releases_the_feed_source(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """Провал validate обязан снять «Синхронизация…» с карточки.

    Планировщик ставит источнику status='running', снимал его только конец
    apply — а провалившийся validate до apply не доходит. Источник залипал в
    'running' навсегда: кнопка «Синхронизировать сейчас» в этом состоянии
    disabled, то есть выйти через интерфейс было нельзя вообще, и настоящая
    причина («не удалось распарсить ни одной строки») до компании не доезжала.
    """
    company_id = fresh_company_id
    feed_source_id = await _feed_in_running(pg_pool, company_id)
    try:
        job_id = await insert_job(company_id=company_id)
        job = {
            "id": job_id,
            "company_id": company_id,
            "file_path": "/tmp/x.xlsx",
            "importer_slug": "xlsx",
            "feed_source_id": feed_source_id,
            "auto_apply": True,
        }
        deps = _make_deps(pg_pool, rows=[], parse_errors=["Товар 1: цена — цена пуста"])

        await run_validate(deps, job)

        assert (await get_job(pg_pool, job_id))["status"] == "failed"
        source = await feed_sources.get(pg_pool, feed_source_id)
        assert source["last_sync_status"] == "failed"
        assert "распарсить" in (source["last_sync_error"] or "")
        assert source["last_job_id"] == job_id
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
        )


@pytest.mark.asyncio
async def test_validation_failure_also_releases_the_feed_source(
    pg_pool, insert_job, fresh_company_id, seed_category
) -> None:
    """Второй терминальный выход validate — «Валидация не прошла»."""
    await seed_category("Стулья")
    company_id = fresh_company_id
    feed_source_id = await _feed_in_running(pg_pool, company_id)
    try:
        job_id = await insert_job(company_id=company_id)
        job = {
            "id": job_id,
            "company_id": company_id,
            "file_path": "/tmp/x.xlsx",
            "importer_slug": "xlsx",
            "feed_source_id": feed_source_id,
            "auto_apply": True,
        }
        # строка разобралась, но api-server забраковал её целиком
        deps = _make_deps(
            pg_pool,
            [_make_row()],
            upsert_results={"A-1": {"status": "error", "errors": ["нет категории"]}},
        )

        await run_validate(deps, job)

        assert (await get_job(pg_pool, job_id))["status"] == "failed"
        source = await feed_sources.get(pg_pool, feed_source_id)
        assert source["last_sync_status"] == "failed"
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
        )


@pytest.mark.asyncio
async def test_successful_validate_leaves_the_lease_to_apply(
    pg_pool, insert_job, fresh_company_id, seed_category, monkeypatch
) -> None:
    """Успех НЕ трогает источник: apply ещё идёт, и 'ok' здесь был бы враньём."""
    import catalog_importer.workers.pipeline.validate as validate_mod

    await seed_category("Стулья")
    monkeypatch.setattr(validate_mod, "enqueue_apply", _noop_enqueue_apply)

    company_id = fresh_company_id
    feed_source_id = await _feed_in_running(pg_pool, company_id)
    try:
        job_id = await insert_job(company_id=company_id)
        job = {
            "id": job_id,
            "company_id": company_id,
            "file_path": "/tmp/x.xlsx",
            "importer_slug": "xlsx",
            "feed_source_id": feed_source_id,
            "auto_apply": True,
        }

        await run_validate(_make_deps(pg_pool, [_make_row()]), job)

        assert (await get_job(pg_pool, job_id))["status"] == "awaiting_apply"
        source = await feed_sources.get(pg_pool, feed_source_id)
        assert source["last_sync_status"] == "running"
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
        )


async def _noop_enqueue_apply(deps, validate_job):
    return None


@pytest.mark.asyncio
async def test_nothing_parsed_still_writes_string_errors_and_coded_reasons(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """Ветка «не разобралось ничего» собирает stats в обход build_*_summary.

    Значит её надо проверять отдельно: без этого объекты ParseIssue уехали бы
    в JSON задачи, а оба фронта читают `parse_errors` как список строк.
    """
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
    }
    deps = _make_deps(
        pg_pool,
        rows=[],
        parse_errors=[
            ParseIssue(code="price_missing", subject="Товар 1", text="цена — цена пуста"),
            ParseIssue(code="price_missing", subject="Товар 2", text="цена — цена пуста"),
        ],
    )

    await run_validate(deps, job)

    stats = (await get_job(pg_pool, job_id))["stats"]
    if isinstance(stats, str):
        stats = json.loads(stats)
    assert stats["parse_errors"] == ["Товар 1: цена — цена пуста", "Товар 2: цена — цена пуста"]
    [reason] = stats["parse_reasons"]
    assert reason["code"] == "price_missing"
    assert reason["count"] == 2
