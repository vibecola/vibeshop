from __future__ import annotations

from contextlib import asynccontextmanager
from uuid import UUID

import asyncpg


@asynccontextmanager
async def company_advisory_lock(pool: asyncpg.Pool, *, company_id: int):
    key = f"catalog_import:company:{company_id}"
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", key)
        yield


async def try_session_advisory_lock(conn: asyncpg.Connection, key: str) -> bool:
    """Сессионный pg_try_advisory_lock на конкретном соединении.

    В отличие от xact-локов, держится до явного unlock или закрытия соединения —
    подходит для лидер-лока планировщика, который удерживается между тиками."""
    return bool(await conn.fetchval("SELECT pg_try_advisory_lock(hashtext($1))", key))


async def session_advisory_unlock(conn: asyncpg.Connection, key: str) -> bool:
    return bool(await conn.fetchval("SELECT pg_advisory_unlock(hashtext($1))", key))


@asynccontextmanager
async def product_image_completion_lock(
    pool: asyncpg.Pool,
    *,
    job_id: UUID,
    product_id: int,
):
    key = f"catalog_import:image_product:{job_id}:{product_id}"
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", key)
        yield conn
