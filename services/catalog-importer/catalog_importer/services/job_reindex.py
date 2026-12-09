"""Переиндексация поиска по итогам задачи импорта — одна на задачу.

Правило одно: задача закончилась, и что-то в каталоге поменялось, — поиск
обновляется, как есть. Фото этому не мешают и не помогают: если они были,
«закончилась» значит «докачались или упали все», а не «записаны товары».

Что поменялось, знает api-server (неизменённые товары он пропускает, `updated`
отвечает на все). Импортёр складывает `product_id` из его ответов в
`job_changed_products` (миграция 030) — фото докачивает другой процесс, и
список должен пережить и его, и перезапуск, — а в конце задачи отдаёт список
одним запросом. Как переиндексировать — точечно или всю компанию, — решает
api-server: он видит размер каталога.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from uuid import UUID

import asyncpg

log = logging.getLogger("catalog_importer.job_reindex")

# Потолок списка в одном запросе, как у api-server (`ProductReindexRequest`).
# Больше — просим полный проход: это и так больше половины любого каталога.
MAX_REINDEX_IDS = 50_000

# Статусы, после которых задача больше ничего не пишет. `downloading_images`
# сюда не входит: там конец задачи — последнее фото или отмена.
FINISHED_STATUSES = frozenset(
    {"done", "done_with_warnings", "failed", "cancelled", "images_cancelled"}
)


async def remember_changed(
    pool: asyncpg.Pool, job_id: UUID, product_ids: Iterable[int | None]
) -> None:
    ids = sorted({int(pid) for pid in product_ids if pid is not None})
    if not ids:
        return
    await pool.execute(
        """
        INSERT INTO catalog_import.job_changed_products (job_id, product_id)
        SELECT $1, unnest($2::bigint[])
        ON CONFLICT DO NOTHING
        """,
        job_id,
        ids,
    )


def changed_from_upsert(upsert_results: dict[str, dict]) -> list[int]:
    """id товаров, у которых запись поменяла документ в поиске.

    `changed` отсутствует у api-server старой версии — тогда записанный товар
    считается изменённым: лишняя переиндексация дешевле пропущенной.
    """
    return [
        item["product_id"]
        for item in upsert_results.values()
        if item.get("status") in ("created", "updated")
        and item.get("product_id") is not None
        and item.get("changed") is not False
    ]


async def _changed_ids(pool: asyncpg.Pool, job_id: UUID) -> list[int]:
    rows = await pool.fetch(
        """
        SELECT product_id
          FROM catalog_import.job_changed_products
         WHERE job_id = $1
         ORDER BY product_id
        """,
        job_id,
    )
    return [r["product_id"] for r in rows]


async def _record(
    pool: asyncpg.Pool, job_id: UUID, summary: dict, *, keep_existing: bool = False
) -> None:
    """Записать итог в `stats.reindex`.

    `keep_existing` — для «изменений нет»: повторно доставленное сообщение уже
    переиндексированной задачи находит пустой список, и затирать им настоящий
    итог нельзя.
    """
    await pool.execute(
        """
        UPDATE catalog_import.jobs
           SET stats = COALESCE(stats, '{}'::jsonb)
                       || jsonb_build_object('reindex', $2::jsonb),
               updated_at = now()
         WHERE id = $1
           AND NOT ($3 AND COALESCE(stats, '{}'::jsonb) ? 'reindex')
        """,
        job_id,
        json.dumps(summary),
        keep_existing,
    )


def rerank_needed(stats) -> bool:
    """Создала или удалила ли задача товары — тогда сдвинулись позиции в ленте.

    Позиция товара — его место среди товаров компании по свежести, и новый или
    пропавший товар сдвигает всех. Считается по итогу apply; если итога нет
    (отмена, падение до него), ответ «да»: лишний пересчёт рангов дешевле
    перепутанной ленты.
    """
    if isinstance(stats, str):
        stats = json.loads(stats)
    if not isinstance(stats, dict) or "created" not in stats:
        return True
    deleted = (stats.get("finalize") or {}).get("deleted_products") or 0
    return int(stats.get("created") or 0) > 0 or int(deleted) > 0


async def reindex_job(
    pool: asyncpg.Pool,
    api,
    *,
    job_id: UUID,
    company_id: int,
    feed_source_id: UUID | None = None,
) -> dict:
    """Попросить api-server обновить поиск по изменённым товарам задачи.

    Итог пишется в `stats.reindex`. Ошибка не поднимается: задача уже
    закончилась, и объявлять её упавшей из-за поиска — значит соврать о
    каталоге. Список при ошибке остаётся в таблице — по нему видно, что
    осталось не обновлённым.
    """
    ids = await _changed_ids(pool, job_id)
    if not ids:
        summary: dict = {"called": False, "reason": "no_changes"}
        await _record(pool, job_id, summary, keep_existing=True)
        return summary

    full = len(ids) > MAX_REINDEX_IDS
    stats = await pool.fetchval(
        "SELECT stats FROM catalog_import.jobs WHERE id = $1", job_id
    )
    rerank = rerank_needed(stats)
    try:
        result = await api.reindex_products(
            company_id,
            [] if full else ids,
            full=full,
            rerank=rerank,
            job_id=job_id,
            feed_source_id=feed_source_id,
        )
    except Exception:
        log.exception(
            "переиндексация задачи %s не принята: %d товаров компании %s "
            "записаны, но поиск не обновлён",
            job_id,
            len(ids),
            company_id,
        )
        summary = {"called": True, "ok": False, "products": len(ids)}
        await _record(pool, job_id, summary)
        return summary

    # Удаляются только отправленные: всё, что задача запишет позже, дождётся
    # своей просьбы, а не пропадёт без неё.
    await pool.execute(
        """
        DELETE FROM catalog_import.job_changed_products
         WHERE job_id = $1 AND product_id = ANY($2::bigint[])
        """,
        job_id,
        ids,
    )
    summary = {
        "called": True,
        "mode": (result or {}).get("mode"),
        "products": len(ids),
        "rerank": rerank,
    }
    await _record(pool, job_id, summary)
    return summary


async def reindex_if_finished(pool: asyncpg.Pool, api, job: dict | None) -> dict | None:
    """`reindex_job` для apply-задачи, которая уже ничего не пишет; иначе None.

    Для путей, где задача закрылась без условного перехода: конец apply без
    фото, отмена apply, падение в раннере. Незаконченную задачу (другой
    воркер ещё пишет, фото качаются) не трогаем — её конец попросит сам.
    """
    if job is None or job.get("phase") != "apply":
        return None
    if job.get("status") not in FINISHED_STATUSES:
        return None
    return await reindex_job(
        pool,
        api,
        job_id=job["id"],
        company_id=job["company_id"],
        feed_source_id=job.get("feed_source_id"),
    )
