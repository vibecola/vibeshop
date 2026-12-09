from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from catalog_importer.config import get_settings
from catalog_importer.utils.logging import get_logger

logger = get_logger("health")

router = APIRouter()


class HealthResponse(BaseModel):
    status: str
    service: str
    database: str
    redis: str


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> JSONResponse:
    """Живость сервиса вместе с его зависимостями.

    Раньше ручка отвечала «ok» безусловно, то есть подтверждала ровно факт
    старта процесса. Этого мало для `--wait` в deploy/deploy.sh: контейнер,
    поднявшийся без базы, считался бы удачным выкатом, а автооткат — не нужным.

    БД — единственное, что переводит ответ в 503: без неё импортёр не может ни
    принять файл, ни отдать статус задания. Redis отмечается отдельно, но код
    ответа не меняет — так же, как у api-server: недоступная очередь означает,
    что задания не разъезжаются по воркерам, но уже принятые данные целы, а
    откат выката из-за моргнувшего Redis увёл бы прод на прошлый образ по
    причине, которая к образу отношения не имеет.
    """
    settings = get_settings()

    # getattr, а не прямое обращение: state заполняет lifespan, и без него
    # (тесты, кривой старт) ручка обязана ответить «disconnected», а не 500.
    database = "disconnected"
    pool = getattr(request.app.state, "db_pool", None)
    if pool is not None:
        try:
            async with pool.acquire() as conn:
                await conn.execute("SELECT 1")
            database = "connected"
        except Exception as exc:
            logger.error(f"Проверка БД не прошла: {exc}")

    redis_status = "degraded"
    redis = getattr(request.app.state, "redis", None)
    if redis is not None:
        try:
            await redis.ping()
            redis_status = "connected"
        except Exception as exc:
            logger.warning(f"Проверка Redis не прошла: {exc}")

    healthy = database == "connected"
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "status": "ok" if healthy else "unhealthy",
            "service": settings.service_name,
            "database": database,
            "redis": redis_status,
        },
    )
