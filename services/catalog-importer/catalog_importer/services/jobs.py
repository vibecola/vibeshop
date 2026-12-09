from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import UUID

import asyncpg

_JOB_COLS = (
    "id, company_id, phase, status, step, importer_slug, file_path, source_filename, "
    "parent_job_id, delete_missing, request_ip, feed_source_id, auto_apply, progress, "
    "stats, error_text, worker_id, lease_expires_at, attempt, queued_at, created_at, "
    "started_at, finished_at, updated_at, archived_at"
)


def _normalize_job(row) -> dict | None:
    if row is None:
        return None

    job = dict(row)
    if isinstance(job.get("stats"), str):
        job["stats"] = json.loads(job["stats"])
    return job


def _normalize_jobs(rows) -> list[dict]:
    return [job for row in rows if (job := _normalize_job(row)) is not None]


async def insert_job(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    company_id: int,
    phase: str,
    importer_slug: str,
    file_path: str,
    source_filename: str | None,
    parent_job_id: UUID | None = None,
    delete_missing: bool = True,
    request_ip: str | None = None,
    feed_source_id: UUID | None = None,
    auto_apply: bool = False,
) -> None:
    await pool.execute(
        """
        INSERT INTO catalog_import.jobs
            (id, company_id, phase, status, importer_slug, file_path,
             source_filename, parent_job_id, delete_missing, request_ip,
             feed_source_id, auto_apply, queued_at)
        VALUES ($1, $2, $3, 'queued', $4, $5, $6, $7, $8, $9, $10, $11, now())
        """,
        job_id,
        company_id,
        phase,
        importer_slug,
        file_path,
        source_filename,
        parent_job_id,
        delete_missing,
        request_ip,
        feed_source_id,
        auto_apply,
    )


async def insert_import_deletions(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    company_id: int,
    deletions: list[dict],
) -> int:
    """Сохраняет в аудит-журнал товары, удалённые при finalize (delete_missing).

    `deletions` — список ``{"product_id": int|None, "sku": str|None}`` из ответа
    api-server. Возвращает число записанных строк."""
    if not deletions:
        return 0
    await pool.executemany(
        """
        INSERT INTO catalog_import.import_deletions
            (job_id, company_id, product_id, sku)
        VALUES ($1, $2, $3, $4)
        """,
        [(job_id, company_id, item.get("product_id"), item.get("sku")) for item in deletions],
    )
    return len(deletions)


async def get_job(pool: asyncpg.Pool, job_id: UUID) -> dict | None:
    row = await pool.fetchrow(
        f"SELECT {_JOB_COLS} FROM catalog_import.jobs WHERE id = $1",
        job_id,
    )
    return _normalize_job(row)


async def image_task_progress(pool: asyncpg.Pool, job_id: UUID) -> dict:
    row = await pool.fetchrow(
        """
        SELECT count(*)::int AS total,
               count(*) FILTER (
                   WHERE status = 'done' AND uploaded_url IS NOT NULL
               )::int AS uploaded,
               count(*) FILTER (WHERE status = 'pending')::int AS pending,
               count(*) FILTER (WHERE status = 'running')::int AS running,
               count(*) FILTER (WHERE status = 'failed')::int AS failed,
               count(*) FILTER (WHERE status = 'cancelled')::int AS cancelled
          FROM catalog_import.image_tasks
         WHERE job_id = $1
        """,
        job_id,
    )
    progress = dict(row)
    progress["remaining"] = progress["pending"] + progress["running"]
    return progress


async def failed_image_groups(pool: asyncpg.Pool, job_id: UUID) -> list[dict]:
    """Упавшие фото задачи, сгруппированные по тексту ошибки, с примерами ссылок.

    Группировка в SQL: у импорта на десятки тысяч фото, где все ссылки битые,
    тянуть каждую строку на каждый опрос статуса незачем.
    """
    rows = await pool.fetch(
        """
        SELECT error_text,
               count(*)::int AS count,
               (array_agg(source_url ORDER BY sort_order, id))[1:3] AS urls
          FROM catalog_import.image_tasks
         WHERE job_id = $1 AND status = 'failed'
         GROUP BY error_text
        """,
        job_id,
    )
    return [dict(row) for row in rows]


async def image_task_progress_for_jobs(pool: asyncpg.Pool, job_ids: list[UUID]) -> dict[UUID, dict]:
    """Прогресс картинок сразу по списку job (один запрос вместо N).
    Возвращает {job_id: progress} в том же формате, что image_task_progress."""
    if not job_ids:
        return {}
    rows = await pool.fetch(
        """
        SELECT job_id,
               count(*)::int AS total,
               count(*) FILTER (
                   WHERE status = 'done' AND uploaded_url IS NOT NULL
               )::int AS uploaded,
               count(*) FILTER (WHERE status = 'pending')::int AS pending,
               count(*) FILTER (WHERE status = 'running')::int AS running,
               count(*) FILTER (WHERE status = 'failed')::int AS failed,
               count(*) FILTER (WHERE status = 'cancelled')::int AS cancelled
          FROM catalog_import.image_tasks
         WHERE job_id = ANY($1::uuid[])
         GROUP BY job_id
        """,
        job_ids,
    )
    result: dict[UUID, dict] = {}
    for row in rows:
        progress = dict(row)
        job_id = progress.pop("job_id")
        progress["remaining"] = progress["pending"] + progress["running"]
        result[job_id] = progress
    return result


async def get_job_for_company(
    pool: asyncpg.Pool,
    job_id: UUID,
    company_id: int,
) -> dict | None:
    row = await pool.fetchrow(
        f"SELECT {_JOB_COLS} FROM catalog_import.jobs WHERE id = $1 AND company_id = $2",
        job_id,
        company_id,
    )
    return _normalize_job(row)


async def has_apply_child(pool: asyncpg.Pool, parent_job_id: UUID) -> bool:
    return bool(
        await pool.fetchval(
            """
            SELECT 1
              FROM catalog_import.jobs
             WHERE parent_job_id = $1 AND phase = 'apply'
             LIMIT 1
            """,
            parent_job_id,
        )
    )


async def find_apply_child_id(pool: asyncpg.Pool, parent_job_id: UUID) -> UUID | None:
    return await pool.fetchval(
        """
        SELECT id
          FROM catalog_import.jobs
         WHERE parent_job_id = $1 AND phase = 'apply'
         LIMIT 1
        """,
        parent_job_id,
    )


async def list_active_uploads(
    pool: asyncpg.Pool,
    *,
    company_id: int | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    rows = await pool.fetch(
        f"""
        SELECT {_JOB_COLS}
          FROM catalog_import.jobs AS job
         WHERE ($1::int IS NULL OR job.company_id = $1)
           AND job.phase IN ('validate', 'apply')
           AND job.status IN (
               'queued',
               'running',
               'awaiting_apply',
               'downloading_images'
           )
           AND NOT (
               job.phase = 'validate'
               AND job.status = 'awaiting_apply'
               AND EXISTS (
                   SELECT 1
                     FROM catalog_import.jobs AS apply_job
                    WHERE apply_job.parent_job_id = job.id
                      AND apply_job.phase = 'apply'
               )
           )
           AND job.archived_at IS NULL
         ORDER BY job.created_at DESC
         LIMIT $2 OFFSET $3
        """,
        company_id,
        limit,
        offset,
    )
    return _normalize_jobs(rows)


async def list_completed_uploads(
    pool: asyncpg.Pool,
    *,
    company_id: int | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    rows = await pool.fetch(
        f"""
        SELECT {_JOB_COLS}
          FROM catalog_import.jobs AS job
         WHERE ($1::int IS NULL OR job.company_id = $1)
           AND (
                (job.phase = 'apply' AND job.status = 'done')
                OR (job.phase = 'apply' AND job.status = 'done_with_warnings')
                OR (job.phase = 'apply' AND job.status = 'images_cancelled')
                OR (job.status = 'cancelled')
                OR (job.status = 'failed')
           )
           -- Скрытое кнопкой «Убрать из списка» и прячем. Раньше условие
           -- стояло у самого `failed` и с обратным знаком: показывалась ровно
           -- убранная задача, а свежая не показывалась нигде — ни здесь, ни в
           -- активных, где стоит тот же `archived_at IS NULL`. Пульт на это
           -- отвечал прочерком в «Не загрузилось» ровно тогда, когда там
           -- должно было стоять самое большое число.
           AND job.archived_at IS NULL
         ORDER BY COALESCE(job.finished_at, job.created_at) DESC
         LIMIT $2 OFFSET $3
        """,
        company_id,
        limit,
        offset,
    )
    return _normalize_jobs(rows)


async def queue_position(pool: asyncpg.Pool, job: dict) -> int | None:
    if job["status"] != "queued":
        return None

    count = await pool.fetchval(
        """
        SELECT count(*)
          FROM catalog_import.jobs
         WHERE status IN ('queued', 'running')
           AND created_at <= $1
           AND id != $2
        """,
        job["created_at"],
        job["id"],
    )
    return int(count) + 1


async def mark_enqueue_failed(pool: asyncpg.Pool, job_id: UUID, error: str) -> None:
    await pool.execute(
        """
        UPDATE catalog_import.jobs
           SET status = 'failed',
               error_text = $2,
               finished_at = now(),
               updated_at = now()
         WHERE id = $1
        """,
        job_id,
        f"enqueue failed: {error}"[:500],
    )


async def file_reference_count(pool: asyncpg.Pool, file_path: str) -> int:
    count = await pool.fetchval(
        "SELECT count(*) FROM catalog_import.jobs WHERE file_path = $1",
        file_path,
    )
    return int(count)


async def archive_failed_job(pool: asyncpg.Pool, job_id: UUID) -> dict | None:
    row = await pool.fetchrow(
        f"""
        UPDATE catalog_import.jobs
           SET archived_at = COALESCE(archived_at, now()),
               updated_at = now()
         WHERE id = $1
           AND status = 'failed'
        RETURNING {_JOB_COLS}
        """,
        job_id,
    )
    return _normalize_job(row)


async def delete_job(pool: asyncpg.Pool, job_id: UUID) -> bool:
    status = await pool.execute(
        "DELETE FROM catalog_import.jobs WHERE id = $1",
        job_id,
    )
    return status.endswith(" 1")


async def acquire_job_for_worker(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    worker_id: str,
    lease_ttl_s: int,
    max_attempts: int,
) -> dict | None:
    async with pool.acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            f"SELECT {_JOB_COLS} FROM catalog_import.jobs WHERE id = $1 FOR UPDATE",
            job_id,
        )
        if row is None:
            return None
        job = _normalize_job(row)

        is_queued = job["status"] == "queued"
        lease_expired = (
            job["status"] == "running"
            and job["lease_expires_at"] is not None
            and job["lease_expires_at"] <= datetime.now(UTC)
        )
        same_worker = job["status"] == "running" and job["worker_id"] == worker_id

        if not (is_queued or lease_expired or same_worker):
            return None

        if (job["attempt"] or 0) + 1 > max_attempts:
            await conn.execute(
                """
                UPDATE catalog_import.jobs
                   SET status = 'failed',
                       step = NULL,
                       error_text = 'превышен лимит попыток воркера',
                       finished_at = now(),
                       updated_at = now()
                 WHERE id = $1
                """,
                job_id,
            )
            return None

        updated = await conn.fetchrow(
            f"""
            UPDATE catalog_import.jobs
               SET status = 'running',
                   step = 'parsing',
                   worker_id = $2,
                   lease_expires_at = now() + ($3 || ' seconds')::interval,
                   attempt = attempt + 1,
                   started_at = COALESCE(started_at, now()),
                   error_text = NULL,
                   updated_at = now()
             WHERE id = $1
            RETURNING {_JOB_COLS}
            """,
            job_id,
            worker_id,
            str(lease_ttl_s),
        )
        return _normalize_job(updated)


async def refresh_lease(
    pool: asyncpg.Pool, *, job_id: UUID, worker_id: str, lease_ttl_s: int
) -> bool:
    status = await pool.execute(
        """
        UPDATE catalog_import.jobs
           SET lease_expires_at = now() + ($3 || ' seconds')::interval,
               updated_at = now()
         WHERE id = $1 AND worker_id = $2 AND status = 'running'
        """,
        job_id,
        worker_id,
        str(lease_ttl_s),
    )
    return status.endswith(" 1")


async def reset_lease_on_retry(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    worker_id: str,
) -> bool:
    """Сбрасывает lease в прошлое при RetriableError — другой воркер подхватит раньше idle-time."""
    status = await pool.execute(
        """
        UPDATE catalog_import.jobs
           SET lease_expires_at = now() - interval '1 second',
               updated_at = now()
         WHERE id = $1
           AND worker_id = $2
        """,
        job_id,
        worker_id,
    )
    return status.endswith(" 1")


async def update_progress(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    processed: int,
    total: int,
    step: str | None = None,
) -> None:
    """Живой прогресс в течение фазы: пишет процент в `progress` (0..100) и
    мёржит счётчики строк в `stats`, чтобы статус показывал «X из Y (Z%)».
    Дёшево, вызывается раз на батч."""
    percent = 0 if total <= 0 else min(100, (processed * 100) // total)
    await pool.execute(
        """
        UPDATE catalog_import.jobs
           SET progress = $2,
               step = COALESCE($3, step),
               stats = COALESCE(stats, '{}'::jsonb)
                       || jsonb_build_object(
                              'processed_rows', $4::int,
                              'total_rows', $5::int
                          ),
               updated_at = now()
         WHERE id = $1
        """,
        job_id,
        percent,
        step,
        processed,
        total,
    )


async def set_step(pool: asyncpg.Pool, *, job_id: UUID, step: str | None) -> None:
    await pool.execute(
        "UPDATE catalog_import.jobs SET step = $2, updated_at = now() WHERE id = $1",
        job_id,
        step,
    )


async def merge_stats(pool: asyncpg.Pool, *, job_id: UUID, patch: dict) -> None:
    """Дописывает ключи в stats, не трогая остальные.

    `finish_job(stats=...)` заменяет объект целиком (COALESCE, не merge), и это
    правильно для фазы, которая собрала статистику сама. Но приписать к уже
    посчитанному один ключ — другая операция, и через finish_job она стирала бы
    всё, что там было.
    """
    await pool.execute(
        """
        UPDATE catalog_import.jobs
           SET stats = COALESCE(stats, '{}'::jsonb) || $2::jsonb,
               updated_at = now()
         WHERE id = $1
        """,
        job_id,
        json.dumps(patch),
    )


async def finish_job(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    status: str,
    stats: dict | None = None,
    error_text: str | None = None,
    progress: int | None = None,
) -> None:
    await pool.execute(
        """
        UPDATE catalog_import.jobs
           SET status = $2,
               step = NULL,
               stats = COALESCE($3::jsonb, stats),
               error_text = $4,
               progress = COALESCE($5, progress),
               finished_at = now(),
               updated_at = now()
         WHERE id = $1
        """,
        job_id,
        status,
        json.dumps(stats) if stats is not None else None,
        error_text,
        progress,
    )


async def finish_job_from(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    expected_status: str,
    status: str,
    stats: dict | None = None,
    error_text: str | None = None,
    progress: int | None = None,
) -> bool:
    """`finish_job`, но только из `expected_status`; True — переход сделал этот вызов.

    Задачу из `downloading_images` закрывают сразу несколько участников: воркеры,
    одновременно добившие последние фото, повторно доставленное сообщение, отмена
    из кабинета. Проверка статуса отдельным чтением пропускала их всех, и каждый
    просил полный переиндекс компании. Условие в самом UPDATE оставляет одного.
    """
    row = await pool.fetchrow(
        """
        UPDATE catalog_import.jobs
           SET status = $3,
               step = NULL,
               stats = COALESCE($4::jsonb, stats),
               error_text = $5,
               progress = COALESCE($6, progress),
               finished_at = now(),
               updated_at = now()
         WHERE id = $1
           AND status = $2
        RETURNING id
        """,
        job_id,
        expected_status,
        status,
        json.dumps(stats) if stats is not None else None,
        error_text,
        progress,
    )
    return row is not None
