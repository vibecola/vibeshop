from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

from catalog_importer.config import resolve_project_path
from catalog_importer.queue.cancel import check_cancel_flag, clear_cancel_flag
from catalog_importer.queue.stream import enqueue_image_tasks
from catalog_importer.services import category_mappings, feed_source_skus, feed_sources, job_reindex
from catalog_importer.services import jobs as job_repo
from catalog_importer.workers.errors import JobCancelledError, RetriableError
from catalog_importer.workers.image_runner import finish_job_if_images_complete
from catalog_importer.workers.pipeline.batches import call_in_batches
from catalog_importer.workers.pipeline.categories import resolve_row_categories
from catalog_importer.workers.pipeline.image_tasks import (
    count_pending_image_tasks,
    insert_image_tasks,
    list_pending_image_tasks,
)
from catalog_importer.workers.pipeline.mapping import map_row_to_payload
from catalog_importer.workers.pipeline.parse_reasons import (
    parse_failure_text,
)
from catalog_importer.workers.pipeline.source_rules import rules_for_job
from catalog_importer.workers.pipeline.summary import (
    blocking_issues,
    build_apply_summary,
    build_parse_failure_summary,
    count_drafts,
)

log = logging.getLogger("catalog_importer.apply")


async def _enqueue_pending_image_tasks(deps, job_id) -> int:
    redis = getattr(deps, "redis", None)
    if redis is None:
        return 0

    stream = getattr(deps, "image_stream_name", "catalog_import:images")
    tasks = await list_pending_image_tasks(deps.pool, job_id)
    if not tasks:
        return 0

    try:
        return await enqueue_image_tasks(redis, stream=stream, tasks=tasks)
    except Exception as exc:
        raise RetriableError(f"enqueue image tasks failed: {exc}") from exc


def _zero_written_reason(summary: dict) -> tuple[str, str]:
    """Почему apply не записал ни одного товара: текст и код.

    Раньше сюда шло глухое «Ни один товар не записан», хотя причина лежит в
    stats рядом — и разбираться приходилось запросом в БД. Формулировки — то,
    что видит компания в карточке фида, поэтому в них сразу сказано, что делать.

    Код едет рядом с текстом, потому что выход экран строит по коду. Прежний
    фронт (`catalog-feeds.js`) искал в тексте подстроку «категор», чтобы
    дорисовать кнопку перехода на сопоставление, и любая правка формулировки
    молча убирала эту кнопку. В Next такого поиска нет, и заводить его снова
    незачем: код у причины теперь есть.
    """
    # skipped_pending_category сюда не попадает: товары несопоставленных папок
    # теперь пишутся (без категории) и в successful входят — ноль загруженных
    # из-за них саму эту функцию не вызывает, см. ветку выше (done_with_warnings).
    parsed = summary.get("parsed_rows", 0)
    no_category = summary.get("no_category", 0)
    errors = summary.get("error_count", 0)

    if no_category:
        return (
            f"Ни один товар не записан: у {no_category} из {parsed} товаров не указана "
            "категория в фиде — поставщик не отдал раздел товара",
            "no_category",
        )
    if errors:
        return (
            f"Ни один товар не записан: {errors} строк отклонено с ошибками",
            "rows_rejected",
        )
    return (
        "Ни один товар не записан: api-server не принял ни одной строки",
        "nothing_written",
    )


async def run_apply(deps, job: dict) -> None:
    job_id = job["id"]
    redis = getattr(deps, "redis", None)

    async def check_cancelled() -> None:
        if redis and await check_cancel_flag(redis, str(job_id)):
            raise JobCancelledError()

    try:
        await _do_apply(deps, job, check_cancelled)
    except JobCancelledError:
        if redis:
            await clear_cancel_flag(redis, str(job_id))
        raw_stats = job.get("stats")
        if isinstance(raw_stats, str):
            stats = json.loads(raw_stats)
        else:
            stats = dict(raw_stats or {})
        stats["cancellation"] = {
            "stage": "apply",
            "cancelled_at": datetime.now(UTC).isoformat(),
        }
        await job_repo.finish_job(
            deps.pool,
            job_id=job_id,
            status="cancelled",
            stats=stats,
            progress=job.get("progress") or 0,
        )

    # Терминальный статус достигнут (успех/ошибка/отмена). RetriableError сюда не
    # доходит — он пробрасывается в runner для повтора, и источник не трогаем.
    # Задача без фото на этом закончилась — поиск обновляется сейчас; с фото
    # статус `downloading_images`, и это сделает конец фото.
    # Сбой здесь не должен доходить до раннера: тот переписал бы успешную
    # задачу в `failed` и не обновил бы ни источник фида, ни журнал.
    try:
        await job_reindex.reindex_if_finished(
            deps.pool, deps.api, await job_repo.get_job(deps.pool, job_id)
        )
    except Exception:
        log.exception("переиндексация после задачи %s не прошла", job_id)
    await _update_feed_source_after_apply(deps, job)
    await _report_job(deps, job)


def finalize_unsafe_reason(
    *,
    feed_source_id,
    written_with_category: int,
    parse_errors_count: int,
) -> str | None:
    """Нужно ли пропустить `finalize(delete_missing=True)` по соображениям безопасности.

    Для автоматического синка фида (`feed_source_id` задан) человек превью не
    видит и кнопку не нажимает, поэтому действуют fail-closed гейты:
      - `nothing_written` — не записано ни одного товара С категорией;
      - `incomplete_read` — были ошибки разбора файла.

    Для ручной загрузки файла (`feed_source_id is None`) чекбокс «Удалить
    товары, которых нет в файле» выключен по умолчанию: пользователь сам видит
    превью (включая число удаляемых товаров и замечания), сам ставит галочку и
    нажимает «Подтвердить». Блокировать явно подтверждённое удаление здесь не
    нужно — единственным требованием остаётся непустой `all_skus` (проверяется
    перед вызовом `finalize_products`).
    """
    if not feed_source_id:
        return None
    if written_with_category == 0:
        return "nothing_written"
    if parse_errors_count > 0:
        return "incomplete_read"
    return None


def _count(value) -> int:
    try:
        return max(int(value or 0), 0)
    except (TypeError, ValueError):
        return 0


async def _report_job(deps, job: dict) -> None:
    """Итог прогона — в журнал действий api-server, одной записью на задачу.

    Числа берутся из уже записанной задачи, а не из памяти `_do_apply`: у
    прогона четыре выхода (успех, отказ разбора, ноль записанных, отмена), и
    читать их из одного места надёжнее, чем помнить про отчёт в каждом.

    Отчёт не часть импорта. Его сбой пишется в лог и задачу не трогает, а
    клиент без отчёта (старые заглушки) — не повод падать.
    """
    report = getattr(deps.api, "report_import_job", None)
    if report is None:
        return
    try:
        final = await job_repo.get_job(deps.pool, job["id"])
        if final is None:
            return
        stats = final.get("stats") or {}
        if isinstance(stats, str):
            stats = json.loads(stats)
        finalize = stats.get("finalize") or {}
        feed_source_id = final.get("feed_source_id")
        await report({
            "company_id": final["company_id"],
            "job_id": str(final["id"]),
            "feed_source_id": str(feed_source_id) if feed_source_id else None,
            "status": final["status"],
            "created": _count(stats.get("created")),
            "processed_existing": _count(stats.get("updated")),
            "deleted": _count(finalize.get("deleted_products")),
            "errors": _count(stats.get("error_count")),
            "pending_category": _count(stats.get("skipped_pending_category")),
        })
    except Exception:
        log.warning("отчёт о задаче %s в журнал не отправлен", job["id"], exc_info=True)


async def _update_feed_source_after_apply(deps, job: dict) -> None:
    """По завершении apply обновляет состояние источника фида (если задача
    порождена синком). Двигает next_sync_at на интервал, пишет статус/ошибку."""
    feed_source_id = job.get("feed_source_id")
    if not feed_source_id:
        return

    final = await job_repo.get_job(deps.pool, job["id"])
    status = final["status"] if final else "failed"
    if status in ("failed", "cancelled"):
        sync_status = "failed"
        error = (final or {}).get("error_text")
    else:
        sync_status = "ok"
        error = None

    source = await feed_sources.get(deps.pool, feed_source_id)
    interval_hours = source["interval_hours"] if source else 24
    await feed_sources.mark_synced(
        deps.pool,
        feed_source_id,
        status=sync_status,
        error=error,
        job_id=job["id"],
        interval_hours=interval_hours,
    )


async def _do_apply(deps, job: dict, check_cancelled) -> None:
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

    await job_repo.set_step(deps.pool, job_id=job["id"], step="applying")

    # Категория резолвится ЛОКАЛЬНО по нормализованному пути в category_mappings.
    # pending-пути засеваются идемпотентно; строки с ожидающей категорией теперь
    # ТОЖЕ едут в upsert, но с category_id=None (api-server пишет их без категории,
    # не публично). Не едут только строки вовсе без пути категории (no_category) —
    # их SKU всё равно остаются в all_skus (ниже), иначе delete_missing удалил бы
    # ранее загруженные товары на следующем синке.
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
        results = await deps.api.upsert_products_batch(
            job["company_id"],
            batch,
            mode="apply",
            # Для журнала действий api-server: какой прогон поменял товар.
            job_id=job["id"],
            feed_source_id=job.get("feed_source_id"),
        )
        # Сразу после батча, а не в конце apply: отмена или падение посреди
        # задачи не должны оставить записанные товары без переиндексации.
        await job_reindex.remember_changed(
            deps.pool, job["id"], job_reindex.changed_from_upsert(results)
        )
        return results

    async def report(processed: int, total: int) -> None:
        await job_repo.update_progress(
            deps.pool,
            job_id=job["id"],
            processed=processed,
            total=total,
            step="applying",
        )

    upsert_results = await call_in_batches(
        items=products,
        batch_size=deps.batch_size,
        send=send_products,
        on_progress=report,
        cancel_check=check_cancelled,
    )

    inserted_image_tasks = await insert_image_tasks(
        deps.pool,
        job_id=job["id"],
        company_id=job["company_id"],
        rows=rows,
        upsert_results=upsert_results,
    )
    enqueued_image_tasks = await _enqueue_pending_image_tasks(deps, job["id"])

    await check_cancelled()

    job_skus = list(dict.fromkeys(row.sku for row in rows if row.sku))

    summary = build_apply_summary(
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
    )
    summary["drafts"] = count_drafts(resolution.to_send, upsert_results)
    successful = summary["created"] + summary["updated"]
    # Записанные С категорией — отдельно от `successful`. Товары несопоставленных
    # папок теперь тоже пишутся (без категории), и в `successful` они есть; но
    # подтверждением набора для удаления они быть не могут: фид, у которого все
    # папки ждут сопоставления, — ровно тот случай, на котором потеряли каталоги
    # компании 41 и 2, и «записано 7399 без категории» ничего в нём не меняет.
    categorized_skus = {p["sku"] for p in products if p.get("category_id") is not None}
    written_with_category = sum(
        1
        for sku, item in upsert_results.items()
        if sku in categorized_skus and item.get("status") in ("created", "updated")
    )

    feed_source_id = job.get("feed_source_id")
    unsafe_reason = finalize_unsafe_reason(
        feed_source_id=feed_source_id,
        written_with_category=written_with_category,
        parse_errors_count=len(parse_errors),
    )

    # Набор SKU источника перезаписываем независимо от delete_missing (фид с
    # delete_missing=false обязан участвовать в объединении, иначе синк соседа
    # удалит его товары) и независимо от `unsafe_reason`, если хоть что-то
    # записалось. ЭТО НЕ ТОТ ЖЕ ГЕЙТ, что у finalize, и путать их нельзя:
    #
    #   finalize решает «удалять ли по этому набору» — там осторожность
    #       означает не удалить лишнего, цена ошибки нулевая;
    #   replace решает «чем защищены товары этого фида от соседей» — там
    #       осторожность означает НЕ ЗАПИСАТЬ НИЧЕГО, и тогда товары фида не
    #       защищены вообще: `list_for_company` складывает сохранённые наборы,
    #       и финализация соседнего фида снесёт всё, чего в них нет.
    #
    # Неполный набор (часть строк не разобралась) хуже полного, но несравнимо
    # лучше пустого: он защищает те товары, которые прочитались. Провал
    # (successful == 0) по-прежнему оставляет набор с прошлого успешного синка —
    # обрезанная выдача поставщика не должна становиться сохранённым набором.
    #
    # Здесь считается `successful`, а не `written_with_category`: товары
    # несопоставленных папок — настоящие товары этого фида, они лежат в каталоге
    # компании, и без набора финализация соседнего фида удалила бы их как чужие.
    if feed_source_id and successful > 0:
        await feed_source_skus.replace(deps.pool, feed_source_id, job_skus)

    finalize_summary = {
        "delete_missing": bool(job.get("delete_missing", True)),
        "all_skus_count": 0,
        "called": False,
    }

    # Объединение годится для удаления настолько, насколько полон ХУДШИЙ из
    # наборов компании. Источник с пустым набором (ни одного успешного синка,
    # или падение до apply) не защищает свои товары ничем, и удаление по
    # объединению снесло бы их. К ручному импорту (`feed_source_id is None`)
    # это не относится: он работает с семантикой «в файле весь каталог».
    if feed_source_id and unsafe_reason is None and job.get("delete_missing", True):
        blind = await feed_source_skus.sources_without_set(
            deps.pool, job["company_id"], exclude=feed_source_id
        )
        if blind:
            unsafe_reason = "sibling_without_skus"
            finalize_summary["blind_sources"] = blind

    if unsafe_reason is not None:
        finalize_summary["skipped_reason"] = unsafe_reason
        finalize_summary["parse_errors"] = len(parse_errors)
    if job.get("delete_missing", True) and unsafe_reason is None:
        await job_repo.set_step(deps.pool, job_id=job["id"], step="finalizing")
        # Для фид-задачи каталог компании = объединение наборов всех её
        # источников; ручная загрузка остаётся при прежней семантике «в файле
        # весь каталог».
        if feed_source_id:
            all_skus = await feed_source_skus.list_for_company(
                deps.pool, job["company_id"], extra=job_skus
            )
        else:
            all_skus = job_skus
        finalize_summary["all_skus_count"] = len(all_skus)
        if all_skus:
            finalize_summary["called"] = True
            result = await deps.api.finalize_products(
                job["company_id"],
                all_skus,
                delete_missing=True,
                job_id=job["id"],
                feed_source_id=feed_source_id,
            )
            # Сам список удалённых товаров не кладём в stats (может быть тысячи),
            # а пишем в аудит-журнал import_deletions: product_id + SKU.
            # В stats остаётся только агрегат deleted_products (из api-server).
            deleted = result.pop("deleted", None) or []
            finalize_summary.update(result)
            # Документы удалённых товаров снимаются той же переиндексацией.
            await job_reindex.remember_changed(
                deps.pool, job["id"], (row.get("product_id") for row in deleted)
            )
            await job_repo.insert_import_deletions(
                deps.pool,
                job_id=job["id"],
                company_id=job["company_id"],
                deletions=deleted,
            )

    summary["finalize"] = finalize_summary

    # Поиск здесь не обновляется: это делает конец задачи — `run_apply`, если
    # фото нет, или последнее фото / отмена фото, если есть, — одним запросом
    # по товарам из `job_changed_products` (см. services/job_reindex.py).
    pending_images = await count_pending_image_tasks(deps.pool, job["id"])

    summary["image_tasks"] = {
        "inserted": len(inserted_image_tasks),
        "enqueued": enqueued_image_tasks,
    }

    skipped_pending = summary["skipped_pending_category"]
    deleted_products = _count(finalize_summary.get("deleted_products"))

    if successful == 0 and (skipped_pending > 0 or deleted_products > 0):
        # Ничего не записано, но задача не провалилась: либо товары ждут
        # сопоставления категорий, либо в ручном импорте прошло явно
        # подтверждённое удаление старых товаров.
        await job_repo.finish_job(
            deps.pool,
            job_id=job["id"],
            status="done_with_warnings",
            stats=summary,
            progress=100,
        )
    elif successful == 0:
        reason, code = _zero_written_reason(summary)
        await job_repo.finish_job(
            deps.pool,
            job_id=job["id"],
            status="failed",
            error_text=reason,
            # В тех же `stats`, что и `error_code` от ImportValidationError:
            # экран читает одно поле, а не гадает, откуда пришёл отказ.
            stats={**summary, "error_code": code},
            progress=100,
        )
    elif pending_images > 0:
        await job_repo.finish_job(
            deps.pool,
            job_id=job["id"],
            status="downloading_images",
            stats=summary,
            progress=100,
        )
        # Воркер фото закрывает задачу, только если видит этот статус. Фото,
        # доделанные между подсчётом выше и этой записью, его не видели, и
        # задача осталась бы «качает фото» навсегда — без итога и без
        # переиндексации. Если фото ещё идут, это один запрос и выход.
        await finish_job_if_images_complete(
            deps, {"job_id": job["id"], "company_id": job["company_id"]}
        )
    elif summary["error_count"] > 0 or skipped_pending > 0:
        await job_repo.finish_job(
            deps.pool,
            job_id=job["id"],
            status="done_with_warnings",
            stats=summary,
            progress=100,
        )
    else:
        await job_repo.finish_job(
            deps.pool,
            job_id=job["id"],
            status="done",
            stats=summary,
            progress=100,
        )
