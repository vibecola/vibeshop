from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import socket
from types import SimpleNamespace

import httpx
from redis.asyncio import Redis

from catalog_importer.clients.api_server import ApiServerClient
from catalog_importer.config import get_settings
from catalog_importer.importers.registry import get_import_parser
from catalog_importer.services.google_drive import GoogleDriveClient
from catalog_importer.services.postgres import PostgresStartupError, create_postgres_pool
from catalog_importer.utils.sentry import IMPORT_TASK_OP, init_sentry, task_transaction
from catalog_importer.workers.runner import process_message
from catalog_importer.workers.scheduler import run_scheduler
from catalog_importer.workers.stream_consumer import claim_or_read, ensure_consumer_group

log = logging.getLogger("catalog_importer.worker")
shutdown_event = asyncio.Event()


async def build_deps():
    settings = get_settings()
    try:
        pool = await create_postgres_pool(settings, min_size=1, max_size=4)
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
    drive_key = settings.resolved_google_drive_api_key
    return SimpleNamespace(
        pool=pool,
        redis=redis,
        transistor_login=settings.resolved_transistor_login,
        transistor_password=settings.resolved_transistor_password,
        api=api,
        get_parser=get_import_parser,
        batch_size=settings.api_batch_size,
        stream_name=settings.import_stream_name,
        image_stream_name=settings.image_stream_name,
        consumer_group=settings.worker_consumer_group,
        lease_ttl_s=settings.worker_lease_ttl_s,
        heartbeat_s=settings.worker_heartbeat_s,
        reclaim_idle_ms=settings.worker_reclaim_idle_ms,
        max_attempts=settings.worker_max_attempts,
        upload_dir=settings.upload_dir_path,
        max_upload_mb=settings.max_upload_mb,
        feed_max_mb=getattr(settings, "feed_max_mb", 256),
        feed_fetch_timeout_s=settings.feed_fetch_timeout_s,
        scheduler_tick_s=settings.scheduler_tick_s,
        scheduler_enabled=settings.scheduler_enabled,
        google_drive_client=(
            GoogleDriveClient(
                drive_key,
                service_account_file=settings.resolved_google_drive_sa_file,
                timeout_s=settings.google_drive_timeout_s,
            )
            if drive_key or settings.resolved_google_drive_sa_file
            else None
        ),
        google_drive_limits=settings.google_drive_limits,
    )


async def close_deps(deps) -> None:
    if deps.google_drive_client is not None:
        await deps.google_drive_client.aclose()
    await deps.api.aclose()
    await deps.redis.aclose()
    await deps.pool.close()


def _consumer_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


async def run_worker() -> None:
    deps = await build_deps()
    scheduler_task: asyncio.Task | None = None
    try:
        await ensure_consumer_group(deps.redis, stream=deps.stream_name, group=deps.consumer_group)
        if getattr(deps, "scheduler_enabled", False):
            scheduler_task = asyncio.create_task(run_scheduler(deps, shutdown_event))
            log.info("планировщик фидов запущен рядом с консьюмером")
        consumer = _consumer_id()
        log.info("воркер запущен: consumer=%s", consumer)
        while not shutdown_event.is_set():
            message = await claim_or_read(
                deps.redis,
                stream=deps.stream_name,
                group=deps.consumer_group,
                consumer=consumer,
                min_idle_ms=deps.reclaim_idle_ms,
                block_ms=2000,
            )
            if message is None:
                continue
            phase = message.fields.get("phase", "unknown")
            with task_transaction(message.fields, op=IMPORT_TASK_OP, name=f"import.{phase}"):
                await process_message(deps, consumer_id=consumer, message=message)
    finally:
        if scheduler_task is not None:
            scheduler_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await scheduler_task
        await close_deps(deps)
        log.info("воркер остановлен")


def _install_signal_handlers(loop: asyncio.AbstractEventLoop) -> None:
    def _set():
        log.info("получен сигнал остановки")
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
    # На INFO httpx печатает строку на каждый батч к api-server и каждую
    # закачку фида — шум. Ошибки (WARNING+) остаются видны.
    for noisy in ("httpx", "httpcore", "botocore", "aiobotocore", "boto3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    init_sentry(get_settings(), component="import-worker")
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    _install_signal_handlers(loop)
    try:
        loop.run_until_complete(run_worker())
    finally:
        loop.close()


if __name__ == "__main__":
    main()
