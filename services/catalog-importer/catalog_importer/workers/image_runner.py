from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID

from catalog_importer.queue.stream import enqueue_image_task
from catalog_importer.services import job_reindex, transistor_auth
from catalog_importer.services import jobs as job_repo
from catalog_importer.workers.advisory_lock import product_image_completion_lock
from catalog_importer.workers.errors import ImageSourceError, RetriableError
from catalog_importer.workers.image_download import (
    download_google_drive_image,
    download_image,
)
from catalog_importer.workers.lease import start_image_task_heartbeat
from catalog_importer.workers.pipeline import image_tasks
from catalog_importer.workers.stream_consumer import Message, xack

log = logging.getLogger("catalog_importer.image_worker")

# Хендлер возвращает (URL оригинала, URL превью). Превью может быть None —
# S3 его не делает для не-image content-type.
UploadedImage = tuple[str, str | None]
ImageTaskHandler = Callable[[dict], Awaitable[UploadedImage | str | None]]


def _split_uploaded(result: UploadedImage | str | None) -> UploadedImage:
    """Терпим и старую форму (просто URL) — её отдают внешние хендлеры в тестах."""
    if isinstance(result, tuple):
        return result
    return result, None


def _consumer_group(deps) -> str:
    return getattr(
        deps,
        "image_consumer_group",
        getattr(deps, "image_worker_consumer_group", "catalog-importer-image-workers"),
    )


async def handle_image_task(deps, task: dict) -> UploadedImage:
    source_url = task["source_url"]
    own = getattr(deps.storage, "existing_own_image", None)
    if own is not None and not source_url.startswith("gdrive://"):
        found = await own(source_url)
        # Хранилище-заглушка в тестах отвечает чем угодно — годится только пара.
        if isinstance(found, tuple):
            return found
    if source_url.startswith("gdrive://"):
        drive_client = getattr(deps, "google_drive_client", None)
        if drive_client is None:
            raise RetriableError("Google Drive API key не настроен в image-worker")
        downloaded = await download_google_drive_image(
            drive_client,
            source_url,
            max_bytes=deps.image_download_max_bytes,
        )
    else:
        downloaded = await _download_with_session(deps, source_url)
    uploaded = await deps.storage.upload_image(
        file_bytes=downloaded.content,
        filename=downloaded.filename,
        bucket=deps.image_upload_bucket,
        content_type=downloaded.content_type,
        generate_thumbnail=True,
    )
    # URL сохраняем абсолютным, как отдал S3: срезать хост нельзя — в БД
    # ссылки хранятся абсолютными. Превью тянем дальше вместе с оригиналом:
    # иначе product_images.thumbnail_url остаётся NULL и в выдаче едет
    # полноразмерный файл вместо 512px webp.
    return uploaded["public_url"], uploaded.get("variants", {}).get("thumbnail")


async def _download_with_session(deps, source_url: str):
    """Скачать картинку, обновив сессию, если её отвергли.

    Сессия поставщика живёт полчаса, а фотографий в каталоге десятки тысяч —
    она непременно протухнет посреди импорта. Один перелогин и повтор дешевле,
    чем неудачная картинка в каждой оставшейся задаче; ошибки чужих хостов
    сюда не попадают — `cookie_for_url` для них отдаёт None, и повторять
    нечего.
    """

    async def attempt(refresh: bool):
        cookie = await transistor_auth.cookie_for_url(
            deps.redis,
            source_url,
            login=getattr(deps, "transistor_login", ""),
            password=getattr(deps, "transistor_password", ""),
            refresh=refresh,
        )
        return cookie, await download_image(
            deps.image_http,
            source_url,
            timeout_s=deps.image_download_timeout_s,
            max_bytes=deps.image_download_max_bytes,
            cookie=cookie,
        )

    try:
        _, downloaded = await attempt(refresh=False)
        return downloaded
    except RetriableError:
        if not transistor_auth.needs_session(source_url):
            raise
        log.info("сессия Transistor отвергнута — обновляем и повторяем картинку")
        _, downloaded = await attempt(refresh=True)
        return downloaded


def _product_images_are_uploaded(summary: dict) -> bool:
    """Все задачи товара закончились, и хотя бы одно фото легло в S3.

    Упавшие фото не держат остальные: раньше одна битая ссылка из восьми
    оставляла товар и без семи скачанных фото, и в черновике. Товар, у которого
    не скачалось ни одного фото, остаётся как был — публикация без фото
    api-server всё равно откажет (`missing_images`).
    """
    return (
        summary["total"] > 0
        and summary.get("pending", 0) == 0
        and summary.get("running", 0) == 0
        and summary["uploaded"] > 0
        and summary["uploaded"] == summary["done"]
    )


def _source_urls(images: list[dict]) -> list[str] | None:
    """Адреса поставщика по одному на фото — или ничего, если хоть одного нет."""
    sources = [image.get("source_url") for image in images]
    return sources if all(sources) else None


class _ProductChanges:
    """Поменялся ли товар за доводку — решается под локом, пишется после него.

    Запись в список на переиндексацию требует соединения из пула, а лок уже
    держит одно. 20 сентября 2026 четыре доводки заняли локами все четыре
    соединения пула и ждали пятое: ожидание в asyncpg без таймаута, и очередь
    фото встала у всех компаний на сутки, без единой ошибки в логе. Поэтому
    под локом ставится только отметка, а пишет её `_run_completion_actions`,
    вернув соединение в пул.
    """

    def __init__(self) -> None:
        self.product = False


async def _remember_changed(deps, task: dict) -> None:
    """Товар задачи — в список на переиндексацию, отдельным коммитом.

    Не через соединение лока: оно держит транзакцию, и если после ответа
    api-server она откатится (не записалась отметка о прикреплении), запись
    пропала бы вместе с ней. А повтор уже получит «набор тот же» — api-server
    своё изменение закоммитил, — и товар остался бы в поиске без фото.
    Лишняя строка безвредна, потерянная — нет.

    И не изнутри лока через пул — см. `_ProductChanges`.

    Без базы (`deps.pool is None`, как в `_completion_lock`) помнить негде.
    """
    if deps.pool is None:
        return
    await job_reindex.remember_changed(deps.pool, task["job_id"], [task["product_id"]])


async def _attach_product_images_if_complete(
    deps, task: dict, db, changes: _ProductChanges
) -> tuple[dict, bool]:
    summary = await image_tasks.product_image_task_summary(
        db,
        job_id=task["job_id"],
        product_id=task["product_id"],
    )
    if not _product_images_are_uploaded(summary):
        return summary, False
    if summary["attached"] == summary["uploaded"]:
        return summary, False

    images = await image_tasks.product_uploaded_images(
        db,
        job_id=task["job_id"],
        product_id=task["product_id"],
    )
    if len(images) != summary["uploaded"]:
        raise RetriableError("product images are complete but uploaded URLs are missing")

    attached = await deps.api.attach_import_images(
        company_id=task["company_id"],
        product_id=task["product_id"],
        image_urls=[image["uploaded_url"] for image in images],
        thumbnail_urls=[image["thumbnail_url"] for image in images],
        # Откуда фото скачаны: без этого api-server не узнает прежний набор, и
        # каждое изменение фида перекачивало бы все фото каталога.
        source_urls=_source_urls(images),
        publish=False,
        # Для журнала действий api-server: какой прогон и новый ли товар.
        job_id=task["job_id"],
        new_product=bool(summary.get("product_created")),
    )
    # Заменил ли api-server набор фото (или включил публикацию): такой товар
    # переиндексируется в конце задачи. Старый api-server списка не отдаёт —
    # тогда считаем, что заменил.
    changed_ids = attached.get("changed_product_ids") if isinstance(attached, dict) else None
    if changed_ids is None or task["product_id"] in changed_ids:
        changes.product = True
    marked = await image_tasks.mark_product_image_tasks_attached(
        db,
        job_id=task["job_id"],
        product_id=task["product_id"],
    )
    if not marked:
        raise RetriableError("product images attached but attach state was not saved")
    summary["attached"] = summary["uploaded"]
    return summary, True


async def _publish_if_product_images_complete(
    deps, task: dict, summary: dict, db, changes: _ProductChanges
) -> None:
    if (
        _product_images_are_uploaded(summary)
        and summary["attached"] == summary["uploaded"]
        and summary["publish_after_upload"]
        and summary.get("publish_requested", 0) < summary["uploaded"]
    ):
        published = await deps.api.publish_import_product_if_ready(
            company_id=task["company_id"],
            product_id=task["product_id"],
            publish_after_upload=True,
            job_id=task["job_id"],
            new_product=bool(summary.get("product_created")),
        )
        # Старый api-server `changed` не отдаёт — тогда изменением считается
        # сама публикация.
        published = published if isinstance(published, dict) else {}
        if published.get("changed", published.get("published", True)):
            changes.product = True
        marked = await image_tasks.mark_product_image_tasks_publish_requested(
            db,
            job_id=task["job_id"],
            product_id=task["product_id"],
        )
        if not marked:
            raise RetriableError("publish requested but publish state was not saved")
        summary["publish_requested"] = summary["uploaded"]


async def _finish_job_if_images_complete(deps, task: dict) -> None:
    # Сначала дешёвый вопрос: пока хоть одно фото прогона не закончено,
    # закрывать нечего, а полная сводка — это все строки прогона на каждое фото.
    if await image_tasks.job_has_unfinished_image_tasks(deps.pool, job_id=task["job_id"]):
        return
    summary = await image_tasks.job_image_task_summary(
        deps.pool,
        job_id=task["job_id"],
    )
    if (
        summary["total"] <= 0
        or summary["pending"] > 0
        or summary["running"] > 0
    ):
        return

    job = await job_repo.get_job(deps.pool, task["job_id"])
    if job is None:
        return
    if job["status"] != "downloading_images":
        # Задачу уже закрыл сосед — а этот воркер мог дописать свой товар в
        # список после того, как сосед его отправил: он отметил фото готовым и
        # ещё прикреплял его, когда сосед увидел, что незаконченных фото нет.
        # Остаток отправляется здесь; пустой список — один SELECT.
        await _reindex_leftovers(deps, job)
        return

    stats = dict(job.get("stats") or {})
    image_stats = dict(stats.get("image_tasks") or {})
    image_stats.update(summary)
    stats["image_tasks"] = image_stats
    row_errors = int(stats.get("error_count") or stats.get("errors_count") or 0)
    status = "done_with_warnings" if summary["failed"] > 0 or row_errors > 0 else "done"
    # Статус выше прочитан отдельно и гонку не закрывает: два воркера, добившие
    # последние фото одновременно, оба видят `downloading_images`. Закрывает её
    # условие в UPDATE — переход делает один, и ресинк просит только он.
    transitioned = await job_repo.finish_job_from(
        deps.pool,
        job_id=task["job_id"],
        expected_status="downloading_images",
        status=status,
        stats=stats,
        progress=100,
    )
    if not transitioned:
        await _reindex_leftovers(deps, await job_repo.get_job(deps.pool, task["job_id"]))
        return

    # Все задачи на фото закончились — скачанные прикреплены, упавшие так и
    # остались без фото. Задача закончилась, и поиск обновляется один раз, как
    # есть: по всему, что она поменяла, — и товарам из apply, и фото.
    try:
        await job_reindex.reindex_job(
            deps.pool,
            deps.api,
            job_id=task["job_id"],
            company_id=task["company_id"],
            feed_source_id=job.get("feed_source_id"),
        )
    except Exception:
        log.exception("переиндексация после фото задачи %s не прошла", task["job_id"])


async def finish_job_if_images_complete(deps, task: dict) -> None:
    """Для apply: фото могли закончиться раньше, чем задача получила статус."""
    await _finish_job_if_images_complete(deps, task)


async def _reindex_leftovers(deps, job: dict | None) -> None:
    try:
        await job_reindex.reindex_if_finished(deps.pool, deps.api, job)
    except Exception:
        log.exception("переиндексация остатка задачи %s не прошла", (job or {}).get("id"))


@asynccontextmanager
async def _completion_lock(deps, task: dict):
    if deps.pool is None:
        yield deps.pool
        return
    async with product_image_completion_lock(
        deps.pool,
        job_id=task["job_id"],
        product_id=task["product_id"],
    ) as db:
        yield db


async def _run_completion_actions(deps, task: dict) -> None:
    changes = _ProductChanges()
    try:
        async with _completion_lock(deps, task) as db:
            summary, _ = await _attach_product_images_if_complete(deps, task, db, changes)
            await _publish_if_product_images_complete(deps, task, summary, db, changes)
    finally:
        # И на откате: api-server своё изменение уже закоммитил, а повтор
        # получит «набор тот же» и товар в список не попадёт.
        if changes.product:
            await _remember_changed(deps, task)
    await _finish_job_if_images_complete(deps, task)


async def _defer_completion(deps, *, task: dict, message: Message, exc: Exception) -> None:
    """Доводка не прошла по вине сервера: вернуть задачу в хвост очереди.

    Выйти отсюда, не подтвердив сообщение, нельзя. Оно осталось бы в
    pending-списке группы, а `claim_or_read` разбирает pending раньше новых —
    и несколько таких сообщений однажды остановили всю очередь фото на двое
    суток: воркер вечно крутил шестнадцать штук и до ста тысяч непрочитанных
    не доходил. Поэтому сообщение подтверждаем, а задачу ставим заново: она
    вернётся сама, когда api-server ответит.

    Ворота закрываем тем же движением. Причина у такой ошибки почти всегда
    общая (выкат, перезапуск), а не про этот товар, и разбирать очередь
    дальше — значит гнать впустую всё, что в ней есть.
    """
    task_id = task["id"]
    gate = getattr(deps, "api_gate", None)
    if gate is not None:
        gate.trip(str(exc))

    attempt = await image_tasks.bump_completion_attempt(
        deps.pool,
        image_task_id=task_id,
        error_text=str(exc),
    )
    if attempt <= deps.max_attempts:
        log.warning(
            "доводка задачи %s не прошла (%s), попытка %s — вернули в очередь",
            task_id,
            exc,
            attempt,
        )
        await enqueue_image_task(
            deps.redis,
            stream=deps.image_stream_name,
            image_task_id=str(task_id),
            job_id=str(task["job_id"]),
            company_id=int(task["company_id"]),
        )
    else:
        # Сдаёмся вслух: фото в S3 есть, а на товаре его не будет, и понять
        # это по экрану нельзя.
        log.error(
            "доводка задачи %s не прошла %s раз подряд (%s) — товар остался без фото",
            task_id,
            attempt,
            exc,
        )
    await xack(
        deps.redis,
        stream=deps.image_stream_name,
        group=_consumer_group(deps),
        message_id=message.id,
    )


async def process_image_message(
    deps,
    *,
    consumer_id: str,
    message: Message,
    handler: ImageTaskHandler | None = None,
) -> None:
    task_id = UUID(message.fields["image_task_id"])
    task = await image_tasks.acquire_image_task_for_worker(
        deps.pool,
        image_task_id=task_id,
        worker_id=consumer_id,
        lease_ttl_s=deps.image_task_lease_ttl_s,
        max_attempts=deps.max_attempts,
    )
    if task is None:
        log.info("image task %s not acquired", task_id)
        current = await image_tasks.get_image_task(deps.pool, task_id)
        lease_expires_at = current["lease_expires_at"] if current else None
        has_live_lease = (
            current is not None
            and current["status"] == "running"
            and lease_expires_at is not None
            and lease_expires_at > datetime.now(UTC)
        )
        if has_live_lease:
            return
        # failed — в том числе задача, у которой acquire только что исчерпал
        # попытки: если она была последней у товара или у импорта, скачанные
        # фото надо прикрепить, а импорт — закрыть.
        if current is not None and current["status"] in ("done", "failed"):
            try:
                await _run_completion_actions(deps, current)
            except RetriableError as exc:
                await _defer_completion(
                    deps, task=current, message=message, exc=exc
                )
                return
            except Exception:
                log.exception("image task %s completion action failed", task_id)
        await xack(
            deps.redis,
            stream=deps.image_stream_name,
            group=_consumer_group(deps),
            message_id=message.id,
        )
        return

    heartbeat = start_image_task_heartbeat(
        pool=deps.pool,
        image_task_id=task_id,
        worker_id=consumer_id,
        ttl_s=deps.image_task_lease_ttl_s,
        every_s=deps.image_task_heartbeat_s,
    )
    try:
        if handler is None:

            async def handler(task: dict) -> UploadedImage:
                return await handle_image_task(deps, task)

        uploaded_url, thumbnail_url = _split_uploaded(await handler(task))
        marked_done = await image_tasks.mark_image_task_done(
            deps.pool,
            image_task_id=task_id,
            worker_id=consumer_id,
            uploaded_url=uploaded_url,
            thumbnail_url=thumbnail_url,
        )
        if not marked_done:
            log.warning("image task %s finished work but lost DB lease", task_id)
            return
        try:
            await _run_completion_actions(deps, task)
        except RetriableError as exc:
            await _defer_completion(deps, task=task, message=message, exc=exc)
            return
        except Exception:
            log.exception("image task %s completion action failed", task_id)
        await xack(
            deps.redis,
            stream=deps.image_stream_name,
            group=_consumer_group(deps),
            message_id=message.id,
        )
    except RetriableError as exc:
        log.warning("image task %s retriable error: %s", task_id, exc)
        reset = await image_tasks.reset_image_task_lease_on_retry(
            deps.pool,
            image_task_id=task_id,
            worker_id=consumer_id,
            error_text=str(exc),
        )
        if not reset:
            log.warning("image task %s retry requested but DB lease was lost", task_id)
            return
        await enqueue_image_task(
            deps.redis,
            stream=deps.image_stream_name,
            image_task_id=str(task_id),
            job_id=str(task["job_id"]),
            company_id=int(task["company_id"]),
        )
        await xack(
            deps.redis,
            stream=deps.image_stream_name,
            group=_consumer_group(deps),
            message_id=message.id,
        )
    except Exception as exc:
        if isinstance(exc, ImageSourceError):
            # Битая ссылка в фиде: причина остаётся в error_text задачи и в
            # итоге импорта, а событием в GlitchTip она не становится.
            log.warning("image task %s: фото поставщика не взять: %s", task_id, exc)
        else:
            log.exception("image task %s failed: %s", task_id, exc)
        await image_tasks.mark_image_task_failed(
            deps.pool,
            image_task_id=task_id,
            worker_id=consumer_id,
            error_text=str(exc),
        )
        # Без этого импорт, у которого последним упало фото (ссылка на
        # страницу, а не на картинку), навсегда оставался в downloading_images.
        try:
            await _run_completion_actions(deps, task)
        except RetriableError as exc:
            await _defer_completion(deps, task=task, message=message, exc=exc)
            return
        except Exception:
            log.exception("image task %s completion after failure failed", task_id)
        await xack(
            deps.redis,
            stream=deps.image_stream_name,
            group=_consumer_group(deps),
            message_id=message.id,
        )
    finally:
        await heartbeat.stop()
