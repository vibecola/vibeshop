from __future__ import annotations

from uuid import UUID

from redis.asyncio import Redis

_PREFIX = "catalog_import:cancel:"
_TTL = 3600


def _key(job_id: str | UUID) -> str:
    return f"{_PREFIX}{job_id}"


async def set_cancel_flag(redis: Redis, job_id: str | UUID) -> None:
    await redis.set(_key(job_id), "1", ex=_TTL)


async def check_cancel_flag(redis: Redis, job_id: str | UUID) -> bool:
    return bool(await redis.exists(_key(job_id)))


async def clear_cancel_flag(redis: Redis, job_id: str | UUID) -> None:
    await redis.delete(_key(job_id))
