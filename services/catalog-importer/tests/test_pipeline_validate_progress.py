"""Progress reporting during the validate phase."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio

from catalog_importer.importers.common.category_path import normalize_path
from catalog_importer.importers.xlsx import ProductRow
from catalog_importer.services import category_mappings
from catalog_importer.workers.pipeline.validate import run_validate


def _row(sku: str) -> ProductRow:
    return ProductRow(
        row_number=2,
        sku=sku,
        name="Стул",
        price=Decimal("100"),
        old_price=None,
        quantity=Decimal("5"),
        unit="шт",
        group_key=None,
        category_source="Стулья",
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


def _validate_deps(pool, rows):
    class MockApi:
        async def upsert_products_batch(self, company_id, products, *, mode):
            return {p["sku"]: {"status": "ok"} for p in products}

        async def existing_skus_with_deletable(self, company_id, skus):
            return set(), 0

    return SimpleNamespace(
        pool=pool,
        api=MockApi(),
        get_parser=lambda slug: SimpleNamespace(parse_file=lambda path, **_: (rows, [])),
        batch_size=1,
    )


@pytest.mark.asyncio
async def test_validate_reports_incremental_progress(
    pg_pool, insert_job, fresh_company_id, seed_category, monkeypatch
) -> None:
    from catalog_importer.services import jobs as jobs_module

    await seed_category("Стулья")

    snapshots: list[tuple[int, int]] = []

    async def fake_update_progress(pool, *, job_id, processed, total, step=None):
        snapshots.append((processed, total))

    monkeypatch.setattr(jobs_module, "update_progress", fake_update_progress)

    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, phase="validate")
    job = {
        "id": job_id,
        "company_id": company_id,
        "file_path": "/tmp/x.xlsx",
        "importer_slug": "xlsx",
    }
    rows = [_row("A-1"), _row("A-2"), _row("A-3")]
    deps = _validate_deps(pg_pool, rows)

    await run_validate(deps, job)

    assert snapshots, "validate reported no progress"
    assert [p for p, _ in snapshots] == [1, 2, 3]
    assert all(total == 3 for _, total in snapshots)
