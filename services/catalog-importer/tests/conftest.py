import itertools
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio


def _has_db_env() -> bool:
    return bool(os.getenv("DB_HOST")) or os.path.exists("/tmp/pg-up")


@pytest_asyncio.fixture
async def pg_pool():
    from catalog_importer.config import get_settings
    settings = get_settings()
    try:
        pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=2)
    except Exception as exc:
        pytest.skip(f"PostgreSQL недоступен: {exc}")
        return
    try:
        yield pool
    finally:
        await pool.close()


# Идентификаторы компаний для тестов: случайное начало, дальше строго по
# шагу. Случайное число из десяти тысяч давало столкновения внутри одного
# прогона — сотня тестов на десять тысяч значений роняет их по дню рождения, и
# суд ошибался не там, где менялся код. Шаг в десять оставляет место соседям:
# часть тестов берёт `fresh_company_id + 1` как «чужую компанию».
_company_ids = itertools.count(
    9_000_000 + int.from_bytes(uuid4().bytes[:3], "big") % 10_000, 10
)


# Таблицы с `company_id`, где тест может оставить строку за собой. Порядок — от
# детей к родителям: у части из них внешний ключ на `jobs`/`feed_sources`.
# `feed_source_skus` сюда не входит: компании у неё нет, строки уходят каскадом
# вместе с источником.
_COMPANY_TABLES = (
    "category_mappings",
    # Связи загрузок файлом (`feed_source_id IS NULL`) каскадом с источником не
    # уходят — их чистит только этот список.
    "category_path_sources",
    "feed_sources",
    "jobs",
)


@pytest_asyncio.fixture
async def fresh_company_id(pg_pool) -> int:
    """Свободный id компании — свободный НА САМОМ ДЕЛЕ.

    Диапазон один на все прогоны, и запуск, упавший на середине, оставляет
    строки за собой. Следующий прогон брал тот же id и видел чужие строки:
    падало не то, что менялось, и не там, где менялось. Поэтому id не просто
    выдаётся, а очищается — вместе с соседним, который часть тестов берёт как
    «чужую компанию».
    """
    company_id = next(_company_ids)
    for table in _COMPANY_TABLES:
        await pg_pool.execute(
            f"DELETE FROM catalog_import.{table} WHERE company_id = ANY($1::int[])",
            [company_id, company_id + 1],
        )
    return company_id


@pytest_asyncio.fixture
async def redis_client():
    url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    from redis.asyncio import Redis
    client = Redis.from_url(url, decode_responses=True)
    try:
        await client.ping()
    except Exception as exc:
        pytest.skip(f"Redis недоступен: {exc}")
        return
    try:
        yield client
    finally:
        await client.aclose()


@pytest_asyncio.fixture
async def fresh_stream(redis_client):
    name = f"test:catalog_import:imports:{os.getpid()}:{id(redis_client)}"
    yield name
    try:
        await redis_client.delete(name)
    except Exception:
        pass


@pytest_asyncio.fixture
async def insert_job(pg_pool):
    created = []

    async def _create(
        *,
        company_id,
        status="queued",
        attempt=0,
        lease_offset_s=None,
        worker_id=None,
        phase="validate",
        feed_source_id=None,
    ):
        job_id = uuid4()
        await pg_pool.execute(
            """
            INSERT INTO catalog_import.jobs
                (id, company_id, phase, status, importer_slug, file_path,
                 source_filename, attempt, worker_id, lease_expires_at, queued_at,
                 feed_source_id)
            VALUES ($1, $2, $3, $4, 'xlsx', '/tmp/x', 'x.xlsx', $5, $6, $7, now(), $8)
            """,
            job_id,
            company_id,
            phase,
            status,
            attempt,
            worker_id,
            None
            if lease_offset_s is None
            else datetime.now(UTC) + timedelta(seconds=lease_offset_s),
            feed_source_id,
        )
        created.append(job_id)
        return job_id

    yield _create

    for job_id in reversed(created):
        await pg_pool.execute("DELETE FROM catalog_import.jobs WHERE id=$1", job_id)
