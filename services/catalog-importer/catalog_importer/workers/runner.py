from __future__ import annotations

import logging
from uuid import UUID

from catalog_importer.services import feed_sources, job_reindex
from catalog_importer.services import jobs as job_repo
from catalog_importer.workers.advisory_lock import company_advisory_lock
from catalog_importer.workers.errors import RetriableError
from catalog_importer.workers.lease import mark_failed, start_heartbeat
from catalog_importer.workers.pipeline.apply import run_apply
from catalog_importer.workers.pipeline.validate import run_validate
from catalog_importer.workers.stream_consumer import Message, xack

log = logging.getLogger("catalog_importer.worker")


async def release_feed_source_if_stuck(deps, job_id: UUID, *, error: str | None = None) -> None:
    """Снять с источника лизинг 'running', если его задача кончилась провалом.

    Планировщик, ставя задачу, помечает источник `last_sync_status='running'`.
    Снимают его сами фазы — но только на своих штатных выходах, а сюда задача
    приходит и другими путями, и на каждом источник оставался в 'running'
    навсегда (карточка вечно крутит «Синхронизация…», кнопка ручного синка при
    этом disabled — выйти через интерфейс нельзя):

      * исключение, не являющееся RetriableError. `ImportValidationError`
        («Некорректный JSON») прилетает ровно тогда, когда поставщик вместо
        каталога отдал HTML-страницу ошибки — то есть в самом частом случае;
      * исчерпание попыток: `acquire_job_for_worker` сам помечает задачу failed
        и возвращает None, и фаза не запускается вообще;
      * любой будущий выход, о котором это место не знает.

    Раннер видит все три, поэтому страховка живёт здесь. Она идемпотентна:
    трогаем источник, только если он ещё в 'running'/'queued' — успешный apply,
    успевший поставить 'ok', не будет затёрт.
    """
    job = await job_repo.get_job(deps.pool, job_id)
    if not job:
        return
    feed_source_id = job.get("feed_source_id")
    if not feed_source_id or job.get("status") not in ("failed", "cancelled"):
        return

    source = await feed_sources.get(deps.pool, feed_source_id)
    if source is None or source["last_sync_status"] not in ("running", "queued"):
        return

    await feed_sources.mark_synced(
        deps.pool,
        feed_source_id,
        status="failed",
        error=error or job.get("error_text"),
        job_id=job_id,
        interval_hours=source["interval_hours"],
    )


async def _reindex_after_failure(deps, job_id: UUID) -> None:
    """Упавшая apply-задача могла успеть записать батчи — они тоже изменения.

    Ошибки не выпускаются: раннер в этот момент закрывает сбой, и второй
    сбой поверх первого только спрятал бы его.
    """
    try:
        job = await job_repo.get_job(deps.pool, job_id)
        await job_reindex.reindex_if_finished(deps.pool, deps.api, job)
    except Exception:
        log.exception("переиндексация упавшей задачи %s не прошла", job_id)


async def process_message(deps, *, consumer_id: str, message: Message) -> None:
    job_id = UUID(message.fields["job_id"])
    phase = message.fields["phase"]

    job = await job_repo.acquire_job_for_worker(
        deps.pool,
        job_id=job_id,
        worker_id=consumer_id,
        lease_ttl_s=deps.lease_ttl_s,
        max_attempts=deps.max_attempts,
    )
    if job is None:
        log.info("job %s не подхвачен", job_id)
        # Попытки кончились, и задача закрыта упавшей — то, что она успела
        # записать, обновляется в поиске. Живую задачу соседа не трогаем.
        await _reindex_after_failure(deps, job_id)
        await release_feed_source_if_stuck(deps, job_id)
        await xack(
            deps.redis,
            stream=deps.stream_name,
            group=deps.consumer_group,
            message_id=message.id,
        )
        return

    heartbeat = start_heartbeat(
        pool=deps.pool,
        job_id=job_id,
        worker_id=consumer_id,
        ttl_s=deps.lease_ttl_s,
        every_s=deps.heartbeat_s,
    )
    try:
        async with company_advisory_lock(deps.pool, company_id=job["company_id"]):
            if phase == "validate":
                await run_validate(deps, job)
            else:
                await run_apply(deps, job)
        await xack(
            deps.redis,
            stream=deps.stream_name,
            group=deps.consumer_group,
            message_id=message.id,
        )
    except RetriableError as exc:
        log.warning("job %s retriable error: %s", job_id, exc)
        await job_repo.reset_lease_on_retry(deps.pool, job_id=job_id, worker_id=consumer_id)
    except Exception as exc:
        log.exception("job %s failed: %s", job_id, exc)
        # Код причины, если исключение его несёт (ImportValidationError.code).
        # getattr, а не isinstance: сюда прилетает что угодно, и раннер не
        # должен знать список типов, у которых код бывает.
        await mark_failed(
            deps.pool,
            job_id=job_id,
            reason=str(exc),
            code=getattr(exc, "code", None),
        )
        await _reindex_after_failure(deps, job_id)
        await release_feed_source_if_stuck(deps, job_id, error=str(exc))
        await xack(
            deps.redis,
            stream=deps.stream_name,
            group=deps.consumer_group,
            message_id=message.id,
        )
    finally:
        await heartbeat.stop()
