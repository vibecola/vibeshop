import asyncio
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from redis.asyncio import Redis
from starlette.middleware.base import BaseHTTPMiddleware

from catalog_importer.api.routes.health import router as health_router
from catalog_importer.api.routes.imports import router as imports_router
from catalog_importer.clients.api_server import ApiServerClient
from catalog_importer.config import get_settings
from catalog_importer.services.cleanup import cleanup_loop
from catalog_importer.services.google_drive import GoogleDriveClient
from catalog_importer.services.postgres import PostgresStartupError, create_postgres_pool
from catalog_importer.utils.logging import get_logger
from catalog_importer.utils.sentry import init_sentry

logger = get_logger("main")


class AccessLogMiddleware(BaseHTTPMiddleware):
    """Log requests with processing time."""

    async def dispatch(self, request: Request, call_next):
        start = time.monotonic()
        response = await call_next(request)
        ms = (time.monotonic() - start) * 1000
        client_ip = request.client.host if request.client else "unknown"
        logger.info(
            f'{client_ip} - "{request.method} {request.url.path}" '
            f"{response.status_code} ({ms:.0f}ms)"
        )
        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    try:
        app.state.db_pool = await create_postgres_pool(
            settings,
            # Экран импорта открывает несколько ручек разом (feeds, importers,
            # category-mappings), и каждой нужно своё соединение. На холодном
            # пуле они открываются на лету: сам запрос стоит ~2 мс, а открытие
            # (TCP + SCRAM) через Windows↔Docker — 60-85, из-за чего первый
            # заход на экран занимает сотни мс вместо десятков. Тот же расчёт и
            # то же число, что у api-server (app/database.py); в проде, где
            # импортёр стоит рядом с Postgres в docker-сети, открытие дёшево, а
            # лишние тёплые соединения безвредны.
            min_size=10,
            max_size=20,
        )
    except PostgresStartupError as exc:
        logger.error(str(exc))
        raise
    app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
    http = httpx.AsyncClient(
        base_url=settings.api_server_url,
        headers={"X-Admin-Token": settings.resolved_api_server_admin_token},
        timeout=10.0,
    )
    app.state.api_client = ApiServerClient(http)
    drive_key = settings.resolved_google_drive_api_key
    drive_sa = settings.resolved_google_drive_sa_file
    app.state.google_drive_client = (
        GoogleDriveClient(
            drive_key,
            service_account_file=drive_sa,
            timeout_s=settings.google_drive_timeout_s,
        )
        if drive_key or drive_sa
        else None
    )
    cleanup_task = asyncio.create_task(
        cleanup_loop(
            app.state.db_pool,
            settings.upload_dir_path,
            image_tasks_retention_days=settings.image_tasks_retention_days,
            compress_sources_after_days=settings.feed_source_compress_after_days,
        )
    )
    try:
        yield
    finally:
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass
        await app.state.api_client.aclose()
        if app.state.google_drive_client is not None:
            await app.state.google_drive_client.aclose()
        await app.state.redis.aclose()
        await app.state.db_pool.close()


def create_app() -> FastAPI:
    settings = get_settings()
    # До создания приложения: FastAPI-интеграция встраивается при init и
    # продолжает трассу api-server из входящего sentry-trace (NEC-589).
    init_sentry(settings, component="api")
    application = FastAPI(title=settings.service_name, lifespan=lifespan)
    application.add_middleware(AccessLogMiddleware)
    application.include_router(health_router)
    application.include_router(imports_router)
    return application


app = create_app()
