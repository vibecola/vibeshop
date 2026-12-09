from __future__ import annotations

from datetime import UTC, datetime

from catalog_importer.config import resolve_project_path
from catalog_importer.services import category_mappings, feed_sources
from catalog_importer.services import jobs as job_repo
from catalog_importer.workers.pipeline.auto_apply import enqueue_apply
from catalog_importer.workers.pipeline.batches import call_in_batches
from catalog_importer.workers.pipeline.categories import resolve_row_categories
from catalog_importer.workers.pipeline.mapping import map_row_to_payload
from catalog_importer.workers.pipeline.parse_reasons import (
    parse_failure_text,
)
from catalog_importer.workers.pipeline.source_rules import rules_for_job
from catalog_importer.workers.pipeline.summary import (
    blocking_issues,
    build_parse_failure_summary,
    build_validate_summary,
    count_drafts,
)


async def run_validate(deps, job: dict) -> None:
    """Валидация с гарантированным освобождением источника фида.

    Планировщик, поставив validate-задачу, помечает источник
    `last_sync_status='running'` — это лизинг, а не результат. Снимал его только
    конец apply (`_update_feed_source_after_apply`), а провалившийся validate до
    apply не доходит: авто-apply ставится лишь на успехе. Источник оставался в
    'running' навсегда, карточка крутила «Синхронизация…», кнопка ручного синка
    в этом состоянии disabled — выйти через интерфейс было нельзя, и настоящая
    причина провала до компании не доезжала вовсе.

    Поэтому освобождение вынесено ИЗ тела, как в `run_apply`: любой терминальный
    выход `_do_validate` закрывает лизинг, включая те, которых тут ещё нет.
    Успех источник не трогает — за ним пойдёт apply, и 'ok' здесь был бы враньём.
    """
    await _do_validate(deps, job)

    if not job.get("feed_source_id"):
        return
    final = await job_repo.get_job(deps.pool, job["id"])
    status = final["status"] if final else "failed"
    if status not in ("failed", "cancelled"):
        return
    await _release_feed_source(deps, job, error=(final or {}).get("error_text"))


async def _release_feed_source(deps, job: dict, *, error: str | None) -> None:
    feed_source_id = job["feed_source_id"]
    source = await feed_sources.get(deps.pool, feed_source_id)
    await feed_sources.mark_synced(
        deps.pool,
        feed_source_id,
        status="failed",
        error=error,
        job_id=job["id"],
        interval_hours=source["interval_hours"] if source else 24,
    )


async def _do_validate(deps, job: dict) -> None:
    await job_repo.set_step(deps.pool, job_id=job["id"], step="parsing")
    parser = deps.get_parser(job["importer_slug"])
    # Соглашения магазина (NEC-547): цена текстом в описании и прочее, что
    # отличает конкретный магазин, а не его формат. Обе фазы читают их из
    # одного места — разойдись они, предпросмотр показал бы одно, а в каталог
    # уехало бы другое.
    rules = await rules_for_job(deps.pool, job)
    rows, parse_errors = parser.parse_file(
        resolve_project_path(job["file_path"]), rules=rules
    )

    if not rows:
        await job_repo.finish_job(
            deps.pool,
            job_id=job["id"],
            status="failed",
            error_text=parse_failure_text(parse_errors),
            stats=build_parse_failure_summary(parse_errors=parse_errors),
        )
        return

    await job_repo.set_step(deps.pool, job_id=job["id"], step="validating")

    # Категория резолвится ЛОКАЛЬНО по нормализованному пути в category_mappings.
    # pending-пути засеваются идемпотентно; строки с ожидающей категорией тоже
    # едут в api-server — с category_id=None и своим source_category_norm (папка
    # поставщика). Не едут только строки вовсе без пути категории (no_category).
    resolution = await resolve_row_categories(deps.pool, job["company_id"], rows)
    await category_mappings.upsert_pending(
        deps.pool,
        job["company_id"],
        resolution.pending_entries,
        seen_at=datetime.now(UTC),
        counts={issue["norm"]: issue["count"] for issue in resolution.category_issues},
        samples=resolution.pending_samples,
    )
    await category_mappings.record_path_sources(
        deps.pool,
        job["company_id"],
        resolution.seen_norms,
        feed_source_id=job.get("feed_source_id"),
    )
    products = [map_row_to_payload(r, cid, norm) for r, cid, norm in resolution.to_send]

    async def send_products(batch):
        return await deps.api.upsert_products_batch(job["company_id"], batch, mode="validate")

    async def report(processed: int, total: int) -> None:
        await job_repo.update_progress(
            deps.pool,
            job_id=job["id"],
            processed=processed,
            total=total,
            step="validating",
        )

    upsert_results = await call_in_batches(
        items=products,
        batch_size=deps.batch_size,
        send=send_products,
        on_progress=report,
    )
    # Шлём ВСЕ артикулы из файла (а не только валидные): deletable_count считается
    # как «товары в БД, которых нет в файле», поэтому строка с ошибкой валидации
    # или ожидающей категорией, но присутствующая в файле, не должна попасть в
    # кандидаты на удаление. created/updated по-прежнему считаются по пересечению
    # с валидными SKU внутри build_validate_summary.
    all_skus = list(dict.fromkeys(r.sku for r in rows if r.sku))
    existing_skus, deletable_count = (
        await deps.api.existing_skus_with_deletable(job["company_id"], all_skus)
        if all_skus
        else (set(), 0)
    )

    summary = build_validate_summary(
        # Предупреждения не складываем со строками: строка с кривым
        # `priceold` лежит и в `rows`, и в `parse_errors`, и «прочитано 2 из
        # 3» врало на каждом фиде, где такая строка есть.
        total_rows=len(rows) + len(blocking_issues(parse_errors)),
        parsed_rows=len(rows),
        parse_errors=parse_errors,
        upsert_results=upsert_results,
        category_issues=resolution.category_issues,
        skipped_pending_category=resolution.skipped_pending_category,
        no_category=resolution.no_category,
        existing_skus=existing_skus,
        deletable_count=deletable_count,
    )
    summary["drafts"] = count_drafts(
        resolution.to_send,
        upsert_results,
        new_skus=set(all_skus) - set(existing_skus),
    )

    if summary["error_count"] >= summary["total_rows"] and summary["total_rows"] > 0:
        await job_repo.finish_job(
            deps.pool,
            job_id=job["id"],
            status="failed",
            error_text="Валидация не прошла",
            stats=summary,
            progress=100,
        )
    else:
        await job_repo.finish_job(
            deps.pool,
            job_id=job["id"],
            status="awaiting_apply",
            stats=summary,
            progress=100,
        )
        # Авто-apply: validate-задача автосинка сама ставит apply, чтобы синк
        # шёл без участия человека. Ручные импорты (auto_apply=False) ждут apply
        # от пользователя.
        if job.get("auto_apply"):
            await enqueue_apply(deps, job)
