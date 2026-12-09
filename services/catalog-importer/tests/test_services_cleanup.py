import gzip
import os
import tarfile
import time
from decimal import Decimal
from functools import partial
from pathlib import Path

import pytest

from catalog_importer.importers.xlsx import ProductRow
from catalog_importer.services import feed_sources
from catalog_importer.services.cleanup import (
    _artifact_of,
    _compress_artifact,
    compress_finished_feed_sources,
    remove_stale_tmp,
    run_cleanup_once,
)
from catalog_importer.workers.pipeline.image_tasks import (
    delete_terminal_image_tasks,
    insert_image_tasks,
)


@pytest.mark.asyncio
async def test_remove_stale_tmp_removes_old_tmp_files(tmp_path: Path) -> None:
    stale = tmp_path / ".tmp.old.xlsx"
    fresh = tmp_path / ".tmp.fresh.xlsx"
    stale.write_bytes(b"x")
    fresh.write_bytes(b"x")
    old = time.time() - 7200
    os.utime(stale, (old, old))

    await remove_stale_tmp(tmp_path, older_than_seconds=3600)

    assert not stale.exists()
    assert fresh.exists()


def _image_row(sku: str, image_urls: tuple[str, ...]) -> ProductRow:
    return ProductRow(
        row_number=1,
        sku=sku,
        name="Товар",
        price=Decimal("100"),
        old_price=None,
        quantity=None,
        unit=None,
        group_key=None,
        category_source=None,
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


@pytest.mark.asyncio
async def test_delete_terminal_image_tasks_removes_only_old_terminal_rows(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    tasks = await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[
            _image_row(
                "SKU-1",
                image_urls=(
                    "https://x/old-done.jpg",
                    "https://x/old-cancelled.jpg",
                    "https://x/old-failed.jpg",
                    "https://x/fresh-done.jpg",
                    "https://x/old-pending.jpg",
                ),
            )
        ],
        upsert_results={"SKU-1": {"status": "created", "product_id": 9001}},
    )
    ids = [task["id"] for task in tasks]
    # старые терминальные (finished_at 40 дней назад)
    await pg_pool.execute(
        """
        UPDATE catalog_import.image_tasks
           SET status = CASE source_url
                            WHEN 'https://x/old-done.jpg' THEN 'done'
                            WHEN 'https://x/old-cancelled.jpg' THEN 'cancelled'
                            WHEN 'https://x/old-failed.jpg' THEN 'failed'
                        END,
               finished_at = now() - interval '40 days'
         WHERE id = ANY($1::uuid[])
           AND source_url IN (
               'https://x/old-done.jpg',
               'https://x/old-cancelled.jpg',
               'https://x/old-failed.jpg'
           )
        """,
        ids,
    )
    # свежий done — не трогаем (внутри окна)
    await pg_pool.execute(
        """
        UPDATE catalog_import.image_tasks
           SET status = 'done', finished_at = now()
         WHERE job_id = $1 AND source_url = 'https://x/fresh-done.jpg'
        """,
        job_id,
    )
    # old-pending остаётся pending — нетерминальный, не удаляем

    removed = await delete_terminal_image_tasks(pg_pool, older_than_days=30)

    assert removed == 3
    remaining = await pg_pool.fetch(
        "SELECT source_url FROM catalog_import.image_tasks WHERE job_id = $1",
        job_id,
    )
    assert {row["source_url"] for row in remaining} == {
        "https://x/fresh-done.jpg",
        "https://x/old-pending.jpg",
    }

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_delete_terminal_image_tasks_batches_until_drained(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    urls = tuple(f"https://x/batch-{i}.jpg" for i in range(5))
    await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[_image_row("SKU-1", image_urls=urls)],
        upsert_results={"SKU-1": {"status": "created", "product_id": 9201}},
    )
    await pg_pool.execute(
        """
        UPDATE catalog_import.image_tasks
           SET status = 'done', finished_at = now() - interval '40 days'
         WHERE job_id = $1
        """,
        job_id,
    )

    # batch_size=2 → потребуется 3 прохода (2 + 2 + 1), чтобы вычистить 5 строк
    removed = await delete_terminal_image_tasks(
        pg_pool, older_than_days=30, batch_size=2
    )

    assert removed == 5
    left = await pg_pool.fetchval(
        "SELECT count(*) FROM catalog_import.image_tasks WHERE job_id = $1",
        job_id,
    )
    assert left == 0


@pytest.mark.asyncio
async def test_run_cleanup_once_purges_old_image_tasks(
    pg_pool, insert_job, fresh_company_id, tmp_path: Path
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[_image_row("SKU-1", image_urls=("https://x/cleanup.jpg",))],
        upsert_results={"SKU-1": {"status": "created", "product_id": 9101}},
    )
    await pg_pool.execute(
        """
        UPDATE catalog_import.image_tasks
           SET status = 'cancelled', finished_at = now() - interval '40 days'
         WHERE job_id = $1
        """,
        job_id,
    )

    await run_cleanup_once(pg_pool, tmp_path, image_tasks_retention_days=30)

    left = await pg_pool.fetchval(
        "SELECT count(*) FROM catalog_import.image_tasks WHERE job_id = $1",
        job_id,
    )
    assert left == 0


def test_compress_artifact_packs_a_single_file(tmp_path: Path) -> None:
    source = tmp_path / "job.yml"
    source.write_bytes(b"<offer/>" * 1000)

    _compress_artifact(source)

    assert not source.exists()
    assert gzip.decompress((tmp_path / "job.yml.gz").read_bytes()) == b"<offer/>" * 1000
    assert not list(tmp_path.glob(".tmp.*"))


def test_compress_artifact_packs_a_job_folder(tmp_path: Path) -> None:
    folder = tmp_path / "job"
    folder.mkdir()
    (folder / "products.xml").write_bytes(b"<products/>")
    (folder / "groups.xml").write_bytes(b"<groups/>")

    _compress_artifact(folder)

    assert not folder.exists()
    with tarfile.open(tmp_path / "job.tar.gz") as archive:
        assert sorted(archive.getnames()) == [
            "job",
            "job/groups.xml",
            "job/products.xml",
        ]


def test_artifact_of_never_leaves_the_upload_dir(tmp_path: Path) -> None:
    root = tmp_path / "uploads"
    (root / "job").mkdir(parents=True)

    assert _artifact_of(root / "job.yml", root) == root / "job.yml"
    assert _artifact_of(root / "job" / "products.xml", root) == root / "job"
    assert _artifact_of(tmp_path / "elsewhere.yml", root) is None
    assert _artifact_of(root / "a" / "b" / "c.xml", root) is None


async def _finished_feed_job(pg_pool, insert_job, *, company_id, feed_id, path, **job):
    job_id = await insert_job(company_id=company_id, feed_source_id=feed_id, **job)
    await pg_pool.execute(
        """
        UPDATE catalog_import.jobs
           SET file_path = $2, finished_at = now() - interval '3 days',
               updated_at = now() - interval '3 days'
         WHERE id = $1
        """,
        job_id,
        str(path),
    )
    return job_id


@pytest.mark.asyncio
async def test_compress_finished_feed_sources_leaves_files_still_in_use(
    pg_pool, insert_job, fresh_company_id, tmp_path: Path
) -> None:
    company_id = fresh_company_id
    feed = await feed_sources.create(
        pg_pool, company_id=company_id, url="https://x/feed.yml", interval_hours=24
    )
    names = ("old", "auto", "waiting", "last", "upload")
    paths = {name: tmp_path / f"{name}.yml" for name in names}
    for path in paths.values():
        path.write_bytes(b"<yml_catalog/>")

    make = partial(_finished_feed_job, pg_pool, insert_job, company_id=company_id)
    # Отработавшая задача ленты — сжимается.
    await make(feed_id=feed["id"], path=paths["old"], status="done", phase="apply")
    # Validate автосинка стоит в awaiting_apply вечно; закрывает её apply-ребёнок.
    parent = await make(feed_id=feed["id"], path=paths["auto"], status="awaiting_apply")
    child = await make(feed_id=feed["id"], path=paths["auto"], status="done", phase="apply")
    await pg_pool.execute(
        "UPDATE catalog_import.jobs SET parent_job_id = $2 WHERE id = $1", child, parent
    )
    # Ждёт подтверждения человека — файл ещё прочитают.
    await make(feed_id=feed["id"], path=paths["waiting"], status="awaiting_apply")
    # Последняя задача ленты — по её файлу строятся подсказки правил.
    last = await make(feed_id=feed["id"], path=paths["last"], status="done", phase="apply")
    await pg_pool.execute(
        "UPDATE catalog_import.feed_sources SET last_job_id = $2 WHERE id = $1",
        feed["id"],
        last,
    )
    # Загрузка файлом — её перезапускают из завершённой задачи.
    await make(feed_id=None, path=paths["upload"], status="done", phase="apply")

    packed = await compress_finished_feed_sources(pg_pool, tmp_path, older_than_days=1)

    assert packed == 2
    assert {p.name for p in tmp_path.iterdir()} == {
        "old.yml.gz",
        "auto.yml.gz",
        "waiting.yml",
        "last.yml",
        "upload.yml",
    }
    # Второй проход ничего не находит: исходников уже нет.
    assert await compress_finished_feed_sources(pg_pool, tmp_path, older_than_days=1) == 0


@pytest.mark.asyncio
async def test_compress_finished_feed_sources_waits_for_the_age(
    pg_pool, insert_job, fresh_company_id, tmp_path: Path
) -> None:
    feed = await feed_sources.create(
        pg_pool, company_id=fresh_company_id, url="https://x/feed.yml", interval_hours=24
    )
    path = tmp_path / "fresh.yml"
    path.write_bytes(b"<yml_catalog/>")
    await _finished_feed_job(
        pg_pool,
        insert_job,
        company_id=fresh_company_id,
        feed_id=feed["id"],
        path=path,
        status="done",
        phase="apply",
    )

    assert await compress_finished_feed_sources(pg_pool, tmp_path, older_than_days=7) == 0
    assert path.exists()
