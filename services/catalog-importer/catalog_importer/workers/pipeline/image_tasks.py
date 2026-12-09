from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from uuid import UUID

import asyncpg

from catalog_importer.importers.xlsx import ProductRow

_SUCCESSFUL_STATUSES = {"created", "updated", "ok"}

_IMAGE_TASK_COLS = (
    "id, job_id, company_id, product_id, source_url, sort_order, "
    "publish_after_upload, product_created, status, uploaded_url, thumbnail_url, "
    "attached_at, publish_requested_at, attempt, error_text, worker_id, "
    "lease_expires_at, created_at, started_at, finished_at, updated_at"
)


def _photos_settled(row: ProductRow, result: dict) -> bool:
    """Фото товара уже ровно такие, и шагу фото делать нечего.

    Так приходит выгрузка каталога, загруженная обратно: в ней ссылки на наш
    бакет, и массовая правка описаний иначе гнала бы воркер по каждому фото
    каталога. Публикацию шаг фото тоже делает, поэтому товар, который просят
    опубликовать, а он черновик, задачи получает как раньше.
    """
    if result.get("images_unchanged") is not True:
        return False
    return bool(result.get("published")) or not row.is_published


def _flatten(
    rows: Iterable[ProductRow], upsert_results: dict[str, dict]
) -> list[tuple[int, str, int, bool, bool]]:
    """Задачи на фото: товар, ссылка, порядок, публиковать ли, создан ли товар
    этим прогоном (для журнала действий api-server, миграция 029)."""
    items: list[tuple[int, str, int, bool, bool]] = []
    for row in rows:
        if not row.image_urls:
            continue
        result = upsert_results.get(row.sku)
        if not result:
            continue
        if result.get("status") not in _SUCCESSFUL_STATUSES:
            continue
        product_id = result.get("product_id")
        if product_id is None:
            continue
        if _photos_settled(row, result):
            continue
        created = result.get("status") == "created"
        for sort_order, url in enumerate(row.image_urls):
            items.append((product_id, url, sort_order, row.is_published, created))
    return items


async def write_image_tasks(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    company_id: int,
    rows: Iterable[ProductRow],
    upsert_results: dict[str, dict],
) -> int:
    return len(
        await insert_image_tasks(
            pool,
            job_id=job_id,
            company_id=company_id,
            rows=rows,
            upsert_results=upsert_results,
        )
    )


async def insert_image_tasks(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    company_id: int,
    rows: Iterable[ProductRow],
    upsert_results: dict[str, dict],
) -> list[dict]:
    items = _flatten(rows, upsert_results)
    if not items:
        return []
    inserted: list[dict] = []
    async with pool.acquire() as conn, conn.transaction():
        for product_id, url, sort_order, publish, created in items:
            row = await conn.fetchrow(
                f"""
                INSERT INTO catalog_import.image_tasks
                    (job_id, company_id, product_id, source_url, sort_order,
                     publish_after_upload, product_created, status)
                VALUES ($1, $2, $3, $4, $5, $6, $7, 'pending')
                ON CONFLICT (job_id, product_id, source_url)
                DO NOTHING
                RETURNING {_IMAGE_TASK_COLS}
                """,
                job_id,
                company_id,
                product_id,
                url,
                sort_order,
                publish,
                created,
            )
            if row is not None:
                inserted.append(dict(row))
    return inserted


async def list_pending_image_tasks(pool: asyncpg.Pool, job_id: UUID) -> list[dict]:
    """Порядок постановки в очередь: товар за товаром, фото по порядку.

    `product_id` в сортировке обязателен. Все строки одного прогона пишутся
    одной транзакцией, поэтому `created_at` у них совпадает и раньше главным
    ключом сортировки оказывался `sort_order`: воркер качал первые фото всех
    товаров, потом вторые и так далее. А фото прикрепляются к товару, только
    когда готовы все его картинки, — и товар с четырьмя фото ждал четырёх
    полных проходов по каталогу. Один прогон так оставил 16 494 файла в S3
    непривязанными. Теперь товар доводится целиком и сразу.
    """
    rows = await pool.fetch(
        f"""
        SELECT {_IMAGE_TASK_COLS}
          FROM catalog_import.image_tasks
         WHERE job_id = $1 AND status = 'pending'
         ORDER BY created_at, product_id, sort_order, id
        """,
        job_id,
    )
    return [dict(row) for row in rows]


async def list_orphaned_image_tasks(
    pool: asyncpg.Pool,
    *,
    stale_seconds: int,
    limit: int,
) -> list[dict]:
    """Задачи, которых в очереди уже нет, а в базе они ещё ждут.

    Спрашивать это можно ровно в одном месте — когда стрим пуст (см.
    `workers/image_reconcile.py`). Пустой стрим и `pending` в базе
    несовместимы: если бы запись была, XREADGROUP её бы отдал. Значит её
    вытеснил `maxlen` при заливке следующего каталога, и вернуть задачу в
    очередь может только сверка.

    `stale_seconds` — только чтобы не поймать задачу в микросекунду между
    выдачей сообщения и взятием аренды. Дубль и так безвреден: повторная
    выдача упрётся в живую аренду и уйдёт ни с чем.
    """
    rows = await pool.fetch(
        """
        SELECT t.id, t.job_id, t.company_id
          FROM catalog_import.image_tasks t
          JOIN catalog_import.jobs j ON j.id = t.job_id
         WHERE t.status = 'pending'
           AND j.status = 'downloading_images'
           AND t.updated_at < now() - ($1 || ' seconds')::interval
         ORDER BY t.created_at, t.product_id, t.sort_order, t.id
         LIMIT $2
        """,
        str(stale_seconds),
        limit,
    )
    return [dict(row) for row in rows]


async def mark_image_tasks_requeued(
    pool: asyncpg.Pool,
    image_task_ids: list[UUID],
) -> int:
    """Отметить, что задачи только что поставлены заново.

    Сверка смотрит на `updated_at`, и без отметки следующий её круг собрал бы
    те же задачи ещё раз, пока они стоят в очереди. Если их вытеснит снова,
    они состарятся и вернутся сюда сами.
    """
    if not image_task_ids:
        return 0
    status = await pool.execute(
        """
        UPDATE catalog_import.image_tasks
           SET updated_at = now()
         WHERE id = ANY($1::uuid[]) AND status = 'pending'
        """,
        image_task_ids,
    )
    return int(status.rsplit(" ", 1)[-1])


async def get_image_task(pool: asyncpg.Pool, image_task_id: UUID) -> dict | None:
    row = await pool.fetchrow(
        f"""
        SELECT {_IMAGE_TASK_COLS}
          FROM catalog_import.image_tasks
         WHERE id = $1
        """,
        image_task_id,
    )
    return dict(row) if row is not None else None


async def count_pending_image_tasks(pool: asyncpg.Pool, job_id: UUID) -> int:
    return int(
        await pool.fetchval(
            "SELECT count(*) FROM catalog_import.image_tasks"
            " WHERE job_id = $1 AND status = 'pending'",
            job_id,
        )
    )


async def product_image_task_summary(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    product_id: int,
) -> dict:
    row = await pool.fetchrow(
        """
        SELECT count(*)::int AS total,
               count(*) FILTER (WHERE status = 'pending')::int AS pending,
               count(*) FILTER (WHERE status = 'running')::int AS running,
               count(*) FILTER (WHERE status = 'done')::int AS done,
               count(*) FILTER (WHERE status = 'failed')::int AS failed,
               count(*) FILTER (WHERE status = 'cancelled')::int AS cancelled,
               count(*) FILTER (
                   WHERE status = 'done' AND uploaded_url IS NOT NULL
               )::int AS uploaded,
               count(*) FILTER (
                   WHERE status = 'done' AND attached_at IS NOT NULL
               )::int AS attached,
               count(*) FILTER (
                   WHERE status = 'done' AND publish_requested_at IS NOT NULL
               )::int AS publish_requested,
               COALESCE(bool_or(publish_after_upload), false) AS publish_after_upload,
               COALESCE(bool_or(product_created), false) AS product_created
          FROM catalog_import.image_tasks
         WHERE job_id = $1 AND product_id = $2
        """,
        job_id,
        product_id,
    )
    return dict(row)


async def product_image_tasks_complete(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    product_id: int,
) -> bool:
    summary = await product_image_task_summary(
        pool,
        job_id=job_id,
        product_id=product_id,
    )
    return (
        summary["total"] > 0
        and summary["done"] == summary["total"]
        and summary["uploaded"] == summary["total"]
    )


async def job_has_unfinished_image_tasks(pool: asyncpg.Pool, *, job_id: UUID) -> bool:
    """Остались ли у прогона фото, которые ещё ждут воркера или качаются.

    Зовётся после каждого фото, поэтому обязана быть дешёвой: полная сводка
    (`job_image_task_summary`) — это 62 тысячи строк прогона, и после каждого
    фото она давала +0,36 ядра Postgres на всё время загрузки (замер
    21.09.2026). Здесь — один шаг по частичному индексу из миграции 033.
    """
    return await pool.fetchval(
        """
        SELECT EXISTS (
            SELECT 1
              FROM catalog_import.image_tasks
             WHERE job_id = $1 AND status IN ('pending', 'running')
        )
        """,
        job_id,
    )


async def job_image_task_summary(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
) -> dict:
    row = await pool.fetchrow(
        """
        SELECT count(*)::int AS total,
               count(*) FILTER (WHERE status = 'pending')::int AS pending,
               count(*) FILTER (WHERE status = 'running')::int AS running,
               count(*) FILTER (WHERE status = 'done')::int AS done,
               count(*) FILTER (WHERE status = 'failed')::int AS failed,
               count(*) FILTER (WHERE status = 'cancelled')::int AS cancelled,
               count(*) FILTER (
                   WHERE status = 'done' AND uploaded_url IS NOT NULL
               )::int AS uploaded,
               count(*) FILTER (
                   WHERE status = 'done' AND attached_at IS NOT NULL
               )::int AS attached,
               count(*) FILTER (
                   WHERE status = 'done' AND publish_requested_at IS NOT NULL
               )::int AS publish_requested
          FROM catalog_import.image_tasks
         WHERE job_id = $1
        """,
        job_id,
    )
    return dict(row)


async def cancel_unfinished_image_tasks(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    reason: str = "cancelled by user",
) -> int:
    status = await pool.execute(
        """
        UPDATE catalog_import.image_tasks
           SET status = 'cancelled',
               lease_expires_at = NULL,
               worker_id = NULL,
               error_text = $2,
               finished_at = COALESCE(finished_at, now()),
               updated_at = now()
         WHERE job_id = $1
           AND status IN ('pending', 'running')
        """,
        job_id,
        reason[:500],
    )
    return int(status.rsplit(" ", 1)[-1])


async def delete_terminal_image_tasks(
    pool: asyncpg.Pool,
    *,
    older_than_days: int,
    batch_size: int = 5000,
) -> int:
    # Терминальные строки (done/failed/cancelled) — это бухгалтерия загрузки
    # картинок. Через retention-окно они уже не нужны ни UI, ни аудиту
    # (исходный файл и сама job хранятся отдельно), а на больших импортах их
    # тысячи на каждую job — удаляем, чтобы таблица не разрасталась.
    # Чистим батчами: первый прогон по накопленному бэклогу может затронуть
    # сотни тысяч строк, а удаление одной транзакцией держало бы лок и раздувало
    # WAL. Каждый батч — отдельная транзакция, между ними autovacuum дышит.
    total = 0
    while True:
        status = await pool.execute(
            """
            DELETE FROM catalog_import.image_tasks
             WHERE id IN (
                 SELECT id
                   FROM catalog_import.image_tasks
                  WHERE status IN ('done', 'failed', 'cancelled')
                    AND COALESCE(finished_at, updated_at)
                        < now() - ($1 || ' days')::interval
                  LIMIT $2
             )
            """,
            str(older_than_days),
            batch_size,
        )
        deleted = int(status.rsplit(" ", 1)[-1])
        total += deleted
        if deleted < batch_size:
            break
    return total


async def acquire_image_task_for_worker(
    pool: asyncpg.Pool,
    *,
    image_task_id: UUID,
    worker_id: str,
    lease_ttl_s: int,
    max_attempts: int,
) -> dict | None:
    async with pool.acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            f"""
            SELECT {_IMAGE_TASK_COLS}
              FROM catalog_import.image_tasks
             WHERE id = $1
             FOR UPDATE
            """,
            image_task_id,
        )
        if row is None:
            return None

        task = dict(row)
        status = task["status"]
        now = datetime.now(UTC)
        lease_expires_at = task["lease_expires_at"]
        can_acquire = status in {"pending", "failed"}
        can_reclaim = (
            status == "running"
            and lease_expires_at is not None
            and lease_expires_at <= now
        )

        if not (can_acquire or can_reclaim):
            return None

        if (task["attempt"] or 0) + 1 > max_attempts:
            await conn.execute(
                """
                UPDATE catalog_import.image_tasks
                   SET status = 'failed',
                       error_text = 'worker attempts limit exceeded',
                       lease_expires_at = NULL,
                       worker_id = NULL,
                       finished_at = now(),
                       updated_at = now()
                 WHERE id = $1
                """,
                image_task_id,
            )
            return None

        updated = await conn.fetchrow(
            f"""
            UPDATE catalog_import.image_tasks
               SET status = 'running',
                   worker_id = $2,
                   lease_expires_at = now() + ($3 || ' seconds')::interval,
                   attempt = attempt + 1,
                   started_at = COALESCE(started_at, now()),
                   error_text = NULL,
                   updated_at = now()
             WHERE id = $1
            RETURNING {_IMAGE_TASK_COLS}
            """,
            image_task_id,
            worker_id,
            str(lease_ttl_s),
        )
        return dict(updated) if updated is not None else None


async def refresh_image_task_lease(
    pool: asyncpg.Pool,
    *,
    image_task_id: UUID,
    worker_id: str,
    lease_ttl_s: int,
) -> bool:
    status = await pool.execute(
        """
        UPDATE catalog_import.image_tasks
           SET lease_expires_at = now() + ($3 || ' seconds')::interval,
               updated_at = now()
         WHERE id = $1 AND worker_id = $2 AND status = 'running'
        """,
        image_task_id,
        worker_id,
        str(lease_ttl_s),
    )
    return status.endswith(" 1")


async def mark_image_task_done(
    pool: asyncpg.Pool,
    *,
    image_task_id: UUID,
    worker_id: str,
    uploaded_url: str | None = None,
    thumbnail_url: str | None = None,
) -> bool:
    status = await pool.execute(
        """
        UPDATE catalog_import.image_tasks
           SET status = 'done',
               uploaded_url = COALESCE($3, uploaded_url),
               thumbnail_url = COALESCE($4, thumbnail_url),
               lease_expires_at = NULL,
               worker_id = NULL,
               finished_at = now(),
               updated_at = now()
         WHERE id = $1 AND worker_id = $2 AND status = 'running'
        """,
        image_task_id,
        worker_id,
        uploaded_url,
        thumbnail_url,
    )
    return status.endswith(" 1")


async def product_uploaded_images(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    product_id: int,
) -> list[dict]:
    """Залитые фото товара в порядке сортировки: оригинал + превью.

    thumbnail_url может быть NULL — у задач, завершённых до появления колонки,
    и у файлов, для которых превью не делалось (не-image content-type).
    source_url — адрес у поставщика: api-server кладёт его рядом с фото и по
    нему узнаёт на следующем синке, что набор в фиде прежний.
    """
    rows = await pool.fetch(
        """
        SELECT uploaded_url, thumbnail_url, source_url
          FROM catalog_import.image_tasks
         WHERE job_id = $1
           AND product_id = $2
           AND status = 'done'
           AND uploaded_url IS NOT NULL
         ORDER BY sort_order, id
        """,
        job_id,
        product_id,
    )
    return [dict(row) for row in rows]


async def mark_product_image_tasks_attached(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    product_id: int,
) -> bool:
    status = await pool.execute(
        """
        UPDATE catalog_import.image_tasks
           SET attached_at = COALESCE(attached_at, now()),
               updated_at = now()
         WHERE job_id = $1
           AND product_id = $2
           AND status = 'done'
           AND uploaded_url IS NOT NULL
        """,
        job_id,
        product_id,
    )
    return int(status.rsplit(" ", 1)[-1]) > 0


async def mark_product_image_tasks_publish_requested(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    product_id: int,
) -> bool:
    status = await pool.execute(
        """
        UPDATE catalog_import.image_tasks
           SET publish_requested_at = COALESCE(publish_requested_at, now()),
               updated_at = now()
         WHERE job_id = $1
           AND product_id = $2
           AND status = 'done'
           AND uploaded_url IS NOT NULL
           AND attached_at IS NOT NULL
        """,
        job_id,
        product_id,
    )
    return int(status.rsplit(" ", 1)[-1]) > 0


async def reset_image_task_lease_on_retry(
    pool: asyncpg.Pool,
    *,
    image_task_id: UUID,
    worker_id: str,
    error_text: str | None = None,
) -> bool:
    status = await pool.execute(
        """
        UPDATE catalog_import.image_tasks
           SET status = 'pending',
               lease_expires_at = NULL,
               worker_id = NULL,
               error_text = $3,
               updated_at = now()
         WHERE id = $1 AND worker_id = $2 AND status = 'running'
        """,
        image_task_id,
        worker_id,
        error_text[:500] if error_text else None,
    )
    return status.endswith(" 1")


async def bump_completion_attempt(
    pool: asyncpg.Pool,
    *,
    image_task_id: UUID,
    error_text: str,
) -> int:
    """Счётчик неудачных доводок, отдельный от `attempt`.

    `attempt` считает закачки. Доводка идёт после неё и падает по своим
    причинам — выкат api-server, 500, перезапуск, — и задача, скачавшаяся с
    первого раза, не должна выглядеть проблемной из-за чужой недоступности.
    Без счётчика доводка повторяется вечно: условия остановки у неё нет.
    """
    if pool is None:
        return 0
    value = await pool.fetchval(
        """
        UPDATE catalog_import.image_tasks
           SET completion_attempt = completion_attempt + 1,
               error_text = $2,
               updated_at = now()
         WHERE id = $1
     RETURNING completion_attempt
        """,
        image_task_id,
        error_text[:500],
    )
    return int(value or 0)


async def mark_image_task_failed(
    pool: asyncpg.Pool,
    *,
    image_task_id: UUID,
    worker_id: str,
    error_text: str,
) -> bool:
    status = await pool.execute(
        """
        UPDATE catalog_import.image_tasks
           SET status = 'failed',
               lease_expires_at = NULL,
               worker_id = NULL,
               error_text = $3,
               finished_at = now(),
               updated_at = now()
         WHERE id = $1 AND worker_id = $2 AND status = 'running'
        """,
        image_task_id,
        worker_id,
        error_text[:500],
    )
    return status.endswith(" 1")
