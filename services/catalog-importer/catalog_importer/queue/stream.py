from redis.asyncio import Redis

from catalog_importer.utils.sentry import trace_fields


async def enqueue_import(
    redis: Redis,
    *,
    stream: str,
    job_id: str,
    phase: str,
    company_id: int,
) -> str:
    return await redis.xadd(
        stream,
        # Заголовки трассы — чтобы воркер продолжил трассу того, кто поставил
        # задачу (catalog_importer/utils/sentry.py). Без трассы полей нет.
        {"job_id": job_id, "phase": phase, "company_id": str(company_id), **trace_fields()},
        maxlen=10_000,
        approximate=True,
    )


async def enqueue_image_task(
    redis: Redis,
    *,
    stream: str,
    image_task_id: str,
    job_id: str,
    company_id: int,
) -> str:
    return await redis.xadd(
        stream,
        {
            "image_task_id": image_task_id,
            "job_id": job_id,
            "company_id": str(company_id),
            **trace_fields(),
        },
        maxlen=100_000,
        approximate=True,
    )


async def enqueue_image_tasks(
    redis: Redis,
    *,
    stream: str,
    tasks: list[dict],
) -> int:
    enqueued = 0
    for task in tasks:
        await enqueue_image_task(
            redis,
            stream=stream,
            image_task_id=str(task["id"]),
            job_id=str(task["job_id"]),
            company_id=int(task["company_id"]),
        )
        enqueued += 1
    return enqueued


def _field_value(fields: dict, key: str) -> str | None:
    if key in fields:
        return str(fields[key])
    encoded = key.encode()
    if encoded in fields:
        value = fields[encoded]
        return value.decode() if isinstance(value, bytes) else str(value)
    return None


async def delete_import_entries_by_job_id(
    redis: Redis,
    *,
    stream: str,
    job_id: str,
    batch_size: int = 500,
) -> int:
    return await _delete_entries_by_job_id(
        redis,
        stream=stream,
        job_id=job_id,
        batch_size=batch_size,
    )


async def delete_image_entries_by_job_id(
    redis: Redis,
    *,
    stream: str,
    job_id: str,
    batch_size: int = 500,
) -> int:
    return await _delete_entries_by_job_id(
        redis,
        stream=stream,
        job_id=job_id,
        batch_size=batch_size,
    )


async def _delete_entries_by_job_id(
    redis: Redis,
    *,
    stream: str,
    job_id: str,
    batch_size: int,
) -> int:
    start = "-"
    deleted = 0

    while True:
        entries = await redis.xrange(stream, min=start, max="+", count=batch_size)
        if not entries:
            return deleted

        ids = []
        for entry_id, fields in entries:
            if _field_value(fields, "job_id") == job_id:
                ids.append(entry_id)

        if ids:
            deleted += await redis.xdel(stream, *ids)

        if len(entries) < batch_size:
            return deleted

        start = f"({entries[-1][0]}"
