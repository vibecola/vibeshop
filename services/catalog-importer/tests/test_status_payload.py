"""Status payload exposes progress row-counts and the apply diff-preview."""
from types import SimpleNamespace

import pytest

from catalog_importer.services import intake
from catalog_importer.services import jobs as job_repo


def _deps(pool):
    return SimpleNamespace(pool=pool)


@pytest.mark.asyncio
async def test_status_payload_exposes_row_counts(
    pg_pool, insert_job, fresh_company_id
) -> None:
    job_id = await insert_job(company_id=fresh_company_id, phase="apply", status="running")
    await job_repo.update_progress(pg_pool, job_id=job_id, processed=30, total=120)

    payload = await intake.get_status(_deps(pg_pool), job_id)

    assert payload["progress"] == 25
    assert payload["processed_rows"] == 30
    assert payload["total_rows"] == 120


@pytest.mark.asyncio
async def test_status_payload_exposes_preview(
    pg_pool, insert_job, fresh_company_id
) -> None:
    job_id = await insert_job(
        company_id=fresh_company_id, phase="validate", status="awaiting_apply"
    )
    await pg_pool.execute(
        "UPDATE catalog_import.jobs SET stats = $2::jsonb WHERE id = $1",
        job_id,
        '{"preview": {"new": 3, "update": 5, "delete": 7}}',
    )

    payload = await intake.get_status(_deps(pg_pool), job_id)

    assert payload["preview"] == {"new": 3, "update": 5, "delete": 7}


@pytest.mark.asyncio
async def test_list_active_uploads_uses_batched_image_progress(
    pg_pool, insert_job, fresh_company_id, monkeypatch
) -> None:
    job_id = await insert_job(
        company_id=fresh_company_id, phase="apply", status="downloading_images"
    )
    await pg_pool.execute(
        """
        INSERT INTO catalog_import.image_tasks
            (job_id, company_id, source_url, status, uploaded_url)
        VALUES ($1, $2, 'http://x/a.jpg', 'done', 'http://cdn/a.jpg'),
               ($1, $2, 'http://x/b.jpg', 'pending', NULL)
        """,
        job_id, fresh_company_id,
    )

    # Per-row image progress must NOT be used by the listing path.
    async def _boom(*a, **k):
        raise AssertionError("listing must use the batched query, not per-row")

    monkeypatch.setattr(job_repo, "image_task_progress", _boom)

    try:
        rows = await intake.list_active_uploads(
            _deps(pg_pool), company_id=fresh_company_id, limit=50, offset=0
        )
        mine = [r for r in rows if r["job_id"] == str(job_id)]
        assert mine, "apply job not listed"
        assert mine[0]["image_tasks"]["total"] == 2
        assert mine[0]["image_tasks"]["uploaded"] == 1
        assert mine[0]["image_tasks"]["remaining"] == 1
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
        )


# --- Исходный файл на диске ------------------------------------------------
#
# Задача может месяцами стоять в `awaiting_apply`, а файл под ней исчезнуть:
# том пересоздали, каталог загрузок завели заново. Пульт при этом продолжал
# писать «файл проверен, ждёт вашего подтверждения» и предлагал кнопку, которая
# отвечала 410 «file expired» — по-английски и после нажатия. Судить об этом по
# статусу нельзя: статус про то, чем кончилась проверка, а не про то, что лежит
# на диске сейчас.


@pytest.mark.asyncio
async def test_status_payload_says_the_file_is_still_there(
    pg_pool, insert_job, fresh_company_id, tmp_path
) -> None:
    source = tmp_path / "feed.xlsx"
    source.write_bytes(b"x")
    job_id = await insert_job(
        company_id=fresh_company_id, phase="validate", status="awaiting_apply"
    )
    await pg_pool.execute(
        "UPDATE catalog_import.jobs SET file_path = $2 WHERE id = $1",
        job_id,
        str(source),
    )

    payload = await intake.get_status(_deps(pg_pool), job_id)

    assert payload["file_available"] is True


@pytest.mark.asyncio
async def test_status_payload_says_the_file_is_gone(
    pg_pool, insert_job, fresh_company_id, tmp_path
) -> None:
    """Ровно то, чего не хватало экрану: подтверждать уже нечего."""
    job_id = await insert_job(
        company_id=fresh_company_id, phase="validate", status="awaiting_apply"
    )
    await pg_pool.execute(
        "UPDATE catalog_import.jobs SET file_path = $2 WHERE id = $1",
        job_id,
        str(tmp_path / "которого-нет.xlsx"),
    )

    payload = await intake.get_status(_deps(pg_pool), job_id)

    assert payload["file_available"] is False


@pytest.mark.asyncio
async def test_a_job_without_a_file_path_is_not_a_lost_file(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """Пустой `file_path` — это не «файл потерялся», и пугать этим нечем."""
    job_id = await insert_job(company_id=fresh_company_id, phase="apply", status="running")
    await pg_pool.execute(
        "UPDATE catalog_import.jobs SET file_path = '' WHERE id = $1", job_id
    )

    payload = await intake.get_status(_deps(pg_pool), job_id)

    assert payload["file_available"] is True


@pytest.mark.asyncio
async def test_status_payload_names_the_feed_the_job_came_from(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """Из какой ленты задача — было в схеме и никогда не заполнялось (NEC-543).

    Экран выкручивался: искал ленту, у которой `last_job_id` совпал с задачей.
    Так узнаётся ровно ПОСЛЕДНИЙ прогон каждой ленты, а вся история до него
    подписывалась именем временного файла — `drive-manifest.json`,
    `getproductslist.json`. Своих источников компания в этих именах не узнавала.
    """
    from catalog_importer.services import feed_sources

    source = await feed_sources.create(
        pg_pool,
        company_id=fresh_company_id,
        url="https://shop.example/feed.yml",
        interval_hours=6,
    )
    job_id = await insert_job(company_id=fresh_company_id, feed_source_id=source["id"])

    payload = await intake.get_status(_deps(pg_pool), job_id)

    assert payload["feed_source_id"] == str(source["id"])
    await pg_pool.execute(
        "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", fresh_company_id
    )


@pytest.mark.asyncio
async def test_a_manual_upload_has_no_feed(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """`null` здесь означает «загружали файлом», и это не пропуск данных."""
    job_id = await insert_job(company_id=fresh_company_id)

    payload = await intake.get_status(_deps(pg_pool), job_id)

    assert payload["feed_source_id"] is None


@pytest.mark.asyncio
async def test_status_payload_explains_failed_images(
    pg_pool, insert_job, fresh_company_id
) -> None:
    job_id = await insert_job(
        company_id=fresh_company_id, phase="apply", status="done_with_warnings"
    )
    await pg_pool.execute(
        """
        INSERT INTO catalog_import.image_tasks
            (job_id, company_id, source_url, sort_order, status, uploaded_url, error_text)
        VALUES ($1, $2, 'https://cloud/a', 0, 'failed', NULL,
                'image download response must be an image'),
               ($1, $2, 'https://cloud/b', 1, 'failed', NULL,
                'image download response must be an image'),
               ($1, $2, 'https://x/c', 2, 'failed', NULL, 'image download returned 404'),
               ($1, $2, 'https://x/d.jpg', 3, 'done', 'https://cdn/d.jpg', NULL)
        """,
        job_id, fresh_company_id,
    )
    try:
        payload = await intake.get_status(_deps(pg_pool), job_id)
        assert payload["image_tasks"]["failed"] == 3
        assert [(f["code"], f["count"]) for f in payload["image_failures"]] == [
            ("not_an_image", 2),
            ("not_found", 1),
        ]
        assert payload["image_failures"][0]["samples"] == [
            "https://cloud/a",
            "https://cloud/b",
        ]
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
        )


@pytest.mark.asyncio
async def test_status_payload_has_no_failures_when_images_are_fine(
    pg_pool, insert_job, fresh_company_id
) -> None:
    job_id = await insert_job(company_id=fresh_company_id, phase="apply", status="done")
    payload = await intake.get_status(_deps(pg_pool), job_id)
    assert payload["image_failures"] is None
