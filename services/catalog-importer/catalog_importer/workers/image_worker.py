from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket
import time
from types import SimpleNamespace

import httpx
from redis.asyncio import Redis

from catalog_importer.clients import s3
from catalog_importer.clients.api_server import ApiServerClient
from catalog_importer.config import get_settings
from catalog_importer.services import http_connect
from catalog_importer.services.google_drive import GoogleDriveClient
from catalog_importer.services.postgres import PostgresStartupError, create_postgres_pool
from catalog_importer.utils.sentry import IMAGE_TASK_OP, init_sentry, task_transaction
from catalog_importer.workers.api_gate import ApiServerGate
from catalog_importer.workers.image_reconcile import requeue_orphaned_image_tasks
from catalog_importer.workers.image_runner import process_image_message
from catalog_importer.workers.stream_consumer import claim_or_read, ensure_consumer_group

log = logging.getLogger("catalog_importer.image_worker")
shutdown_event = asyncio.Event()


def _pool_size(concurrency: int) -> int:
    """Соединений с запасом на все задачи разом плюс главный цикл.

    Задача держит до двух соединений одновременно: лок товара на всё время
    доводки и короткие заходы своего heartbeat. Ещё одно нужно главному циклу
    (сверка очереди) и одно — `_finish_job_if_images_complete` после лока.
    Раньше пул был 4 при параллельности 4, и четыре лока занимали его целиком
    (20 сентября 2026, см. `image_runner._ProductChanges`).
    """
    return 2 * max(1, int(concurrency)) + 2


async def build_deps():
    settings = get_settings()
    try:
        pool = await create_postgres_pool(
            settings,
            min_size=1,
            max_size=_pool_size(settings.image_worker_concurrency),
        )
    except PostgresStartupError as exc:
        log.error(str(exc))
        raise

    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    http = httpx.AsyncClient(
        base_url=settings.api_server_url,
        headers={"X-Admin-Token": settings.resolved_api_server_admin_token},
        timeout=10.0,
    )
    api = ApiServerClient(http, batch_timeout_s=settings.api_batch_timeout_s)
    api_gate = ApiServerGate(
        api,
        poll_s=settings.api_gate_poll_s,
        max_poll_s=settings.api_gate_max_poll_s,
    )
    # Клиент с повтором подключения: картинки Transistor лежат на том же
    # сервере, что роняет половину подключений (`services/http_connect.py`).
    image_http = http_connect.new_client(follow_redirects=True)
    await s3.init_client(settings)
    drive_key = settings.resolved_google_drive_api_key
    return SimpleNamespace(
        pool=pool,
        redis=redis,
        transistor_login=settings.resolved_transistor_login,
        transistor_password=settings.resolved_transistor_password,
        api=api,
        api_gate=api_gate,
        image_http=image_http,
        storage=s3,
        image_stream_name=settings.image_stream_name,
        image_consumer_group=settings.image_worker_consumer_group,
        image_task_lease_ttl_s=settings.image_task_lease_ttl_s,
        image_task_heartbeat_s=settings.image_task_heartbeat_s,
        reclaim_idle_ms=settings.image_worker_reclaim_idle_ms,
        max_attempts=settings.worker_max_attempts,
        image_worker_concurrency=settings.image_worker_concurrency,
        claim_every=settings.image_worker_claim_every,
        reconcile_every_s=settings.image_reconcile_every_s,
        reconcile_stale_s=settings.image_reconcile_stale_s,
        reconcile_batch=settings.image_reconcile_batch,
        image_download_timeout_s=settings.image_download_timeout_s,
        image_download_max_bytes=settings.image_download_max_mb * 1024 * 1024,
        image_upload_bucket=settings.image_upload_bucket,
        google_drive_client=(
            GoogleDriveClient(
                drive_key,
                service_account_file=settings.resolved_google_drive_sa_file,
                timeout_s=settings.google_drive_timeout_s,
            )
            if drive_key or settings.resolved_google_drive_sa_file
            else None
        ),
    )


async def close_deps(deps) -> None:
    await deps.api_gate.aclose()
    if deps.google_drive_client is not None:
        await deps.google_drive_client.aclose()
    await deps.api.aclose()
    await deps.image_http.aclose()
    await deps.storage.close_client()
    await deps.redis.aclose()
    await deps.pool.close()


def _consumer_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


async def _log_task_results(results: list[None | BaseException]) -> None:
    for result in results:
        if isinstance(result, BaseException):
            log.exception("image task processing failed", exc_info=result)


async def _collect_finished(tasks: set[asyncio.Task[None]]) -> None:
    done = {task for task in tasks if task.done()}
    if not done:
        return
    tasks.difference_update(done)
    await _log_task_results(await asyncio.gather(*done, return_exceptions=True))


async def _wait_for_slot(
    tasks: set[asyncio.Task[None]],
    *,
    concurrency: int,
) -> None:
    await _collect_finished(tasks)
    while len(tasks) >= concurrency:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        tasks.difference_update(done)
        await _log_task_results(await asyncio.gather(*done, return_exceptions=True))


async def _wait_for_gate(gate, stop: asyncio.Event) -> None:
    """Ждать api-server, но не глуше сигнала остановки.

    Само `gate.wait()` про остановку не знает, а выкат гасит контейнер
    ровно тогда, когда api-server недоступен: ждать в этот момент нечего.
    """
    waits = {
        asyncio.ensure_future(gate.wait()),
        asyncio.ensure_future(stop.wait()),
    }
    try:
        await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for fut in waits:
            fut.cancel()


async def _reconcile_if_due(deps, last_run: float) -> float:
    """Сверка очереди с базой — на простое, не чаще раза в `reconcile_every_s`.

    Стрим пуст ровно в этот момент, а значит `pending` в базе означает
    потерянную запись, а не очередь впереди. Разбирая очередь, сверку звать
    нельзя: задача может честно ждать часами.
    """
    now = time.monotonic()
    if now - last_run < deps.reconcile_every_s:
        return last_run
    try:
        await requeue_orphaned_image_tasks(deps)
    except Exception:
        log.exception("сверка очереди с базой не прошла")
    return now


async def _traced_image_message(deps, *, consumer_id: str, message) -> None:
    # Транзакция внутри задачи, а не вокруг create_task: задачи идут
    # параллельно, и у каждой должна быть своя область (job_id, трасса).
    with task_transaction(message.fields, op=IMAGE_TASK_OP, name="image.process"):
        await process_image_message(deps, consumer_id=consumer_id, message=message)


async def run_worker() -> None:
    deps = await build_deps()
    active: set[asyncio.Task[None]] = set()
    try:
        await ensure_consumer_group(
            deps.redis,
            stream=deps.image_stream_name,
            group=deps.image_consumer_group,
        )
        consumer = _consumer_id()
        concurrency = max(1, int(deps.image_worker_concurrency))
        log.info(
            "image worker started: consumer=%s concurrency=%s",
            consumer,
            concurrency,
        )
        # Перед первым чтением: контейнер поднимается вместе с api-server и
        # успевает прочитать очередь раньше, чем тот начнёт отвечать.
        await deps.api_gate.ensure_ready()

        tick = 0
        # Первая сверка — сразу, как только очередь опустеет.
        last_reconcile = float("-inf")
        while not shutdown_event.is_set():
            await _wait_for_slot(active, concurrency=concurrency)
            if shutdown_event.is_set():
                break
            if not deps.api_gate.is_open:
                await _wait_for_gate(deps.api_gate, shutdown_event)
                if shutdown_event.is_set():
                    break

            # Разбор pending — не каждый круг: иначе одно сообщение, которое
            # не удаётся подтвердить, не пускает воркера к новым вовсе.
            message = await claim_or_read(
                deps.redis,
                stream=deps.image_stream_name,
                group=deps.image_consumer_group,
                consumer=consumer,
                min_idle_ms=deps.reclaim_idle_ms,
                block_ms=2000,
                claim_first=tick % max(1, int(deps.claim_every)) == 0,
            )
            tick += 1
            if message is None:
                last_reconcile = await _reconcile_if_due(deps, last_reconcile)
                continue

            active.add(
                asyncio.create_task(
                    _traced_image_message(
                        deps,
                        consumer_id=consumer,
                        message=message,
                    )
                )
            )
    finally:
        if active:
            await _log_task_results(
                await asyncio.gather(*active, return_exceptions=True)
            )
        await close_deps(deps)
        log.info("image worker stopped")


def _install_signal_handlers(loop: asyncio.AbstractEventLoop) -> None:
    def _set():
        log.info("image worker shutdown signal received")
        shutdown_event.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, _set)
        except NotImplementedError:
            signal.signal(sig, lambda *_: _set())


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    # Воркер тянет каждую картинку и дёргает api-server по ней же — на INFO это
    # строка httpx на файл и на запрос. Ошибки (WARNING+) остаются видны.
    for noisy in ("httpx", "httpcore", "botocore", "aiobotocore", "boto3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    init_sentry(get_settings(), component="image-worker")
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    _install_signal_handlers(loop)
    try:
        loop.run_until_complete(run_worker())
    finally:
        loop.close()


if __name__ == "__main__":
    main()
