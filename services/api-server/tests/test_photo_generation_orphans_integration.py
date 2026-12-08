"""Живая проверка выборки генераций, брошенных прошлым процессом.

Первый проход reaper'а после старта берёт всё в 'processing', что начато до
старта, без порога зависания. Граница «до старта» — единственное, что не даёт
новому процессу схватить задачу, которую он сам начал в первые секунды, и
держится она в SQL, поэтому мок её не проверит.

Всё, что тест вставляет, живёт в транзакции и откатывается.
"""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import asyncpg
import pytest

from app.config import settings
from app.repositories.photo_generation import PhotoGenerationRepository

pytestmark = [pytest.mark.asyncio, pytest.mark.integration]

# services/api-server/tests → BuildShop/secrets
_REPO_SECRETS = Path(__file__).resolve().parents[3] / "secrets"


def _secret(filename: str, fallback: str) -> str:
    path = _REPO_SECRETS / filename
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    return fallback


async def _connect() -> asyncpg.Connection:
    return await asyncpg.connect(
        host=settings.DB_HOST,
        port=settings.DB_PORT,
        user=_secret("db_user.txt", settings.DB_USER),
        password=_secret("db_password.txt", settings.DB_PASSWORD),
        database=_secret("db_name.txt", settings.DB_NAME),
    )


async def _job(
    conn: asyncpg.Connection,
    account_id: int,
    *,
    started_at: datetime,
    polled_at: datetime | None = None,
    status: str = "processing",
) -> int:
    return await conn.fetchval(
        """
        INSERT INTO customer.photo_generation_jobs
            (idempotency_key, account_id, generation_type, status, provider,
             provider_request_id, started_at, provider_polled_at)
        VALUES ($1, $2, 'tryon', $3, 'gptunnel', $4, $5, $6)
        RETURNING id
        """,
        f"it-{uuid.uuid4()}",
        account_id,
        status,
        f"it-task-{uuid.uuid4()}",
        started_at,
        polled_at,
    )


async def test_orphans_are_jobs_started_and_polled_before_boot():
    try:
        conn = await _connect()
    except (OSError, asyncpg.PostgresError) as e:
        pytest.skip(f"БД недоступна: {e}")

    try:
        account_id = await conn.fetchval("SELECT id FROM customer.oauth_accounts LIMIT 1")
        if account_id is None:
            pytest.skip("В базе нет ни одного аккаунта приложения")

        tx = conn.transaction()
        await tx.start()
        try:
            booted_at = datetime.now(UTC)
            before = booted_at - timedelta(minutes=2)
            after = booted_at + timedelta(seconds=1)

            orphan = await _job(conn, account_id, started_at=before)
            # Начата этим процессом уже после старта.
            ours = await _job(conn, account_id, started_at=after)
            # Начата до старта, но этот процесс её уже подхватил и опрашивает.
            adopted = await _job(conn, account_id, started_at=before, polled_at=after)
            # Брошенная давно, но уже завершённая.
            done = await _job(conn, account_id, started_at=before, status="completed")

            # Репозиторию нужен только fetch, а у соединения он такой же, как у пула.
            repo = PhotoGenerationRepository(conn)  # type: ignore[arg-type]
            rows = await repo.list_orphaned_processing_jobs(
                started_before=booted_at, limit=1000
            )
            ids = {row["id"] for row in rows}

            assert orphan in ids
            assert ours not in ids
            assert adopted not in ids
            assert done not in ids
            row = next(r for r in rows if r["id"] == orphan)
            assert row["provider_request_id"].startswith("it-task-")
            assert 100 <= row["age_seconds"] <= 200
        finally:
            await tx.rollback()
    finally:
        await conn.close()
