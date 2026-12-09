from __future__ import annotations

import asyncio
from dataclasses import dataclass

from catalog_importer.services import jobs as job_repo
from catalog_importer.workers.pipeline import image_tasks


@dataclass
class Heartbeat:
    task: asyncio.Task

    async def stop(self) -> None:
        self.task.cancel()
        try:
            await self.task
        except asyncio.CancelledError:
            pass


def start_heartbeat(
    *, pool, job_id, worker_id: str, ttl_s: int, every_s: float
) -> Heartbeat:
    async def _loop():
        try:
            while True:
                await asyncio.sleep(every_s)
                await job_repo.refresh_lease(
                    pool, job_id=job_id, worker_id=worker_id, lease_ttl_s=ttl_s
                )
        except asyncio.CancelledError:
            return

    return Heartbeat(task=asyncio.create_task(_loop()))


def start_image_task_heartbeat(
    *, pool, image_task_id, worker_id: str, ttl_s: int, every_s: float
) -> Heartbeat:
    async def _loop():
        try:
            while True:
                await asyncio.sleep(every_s)
                await image_tasks.refresh_image_task_lease(
                    pool,
                    image_task_id=image_task_id,
                    worker_id=worker_id,
                    lease_ttl_s=ttl_s,
                )
        except asyncio.CancelledError:
            return

    return Heartbeat(task=asyncio.create_task(_loop()))


async def mark_failed(pool, *, job_id, reason: str, code: str | None = None) -> None:
    """Терминальный отказ задачи. `code` — причина в виде, по которому экран
    строит выход (NEC-549): из одного `error_text` он его не выводит, потому что
    «Мы такой формат ещё не знаем» и «Некорректный XML» читаются одинаково, а
    предлагать по ним надо разное.

    Код дописывается в stats, а не заменяет их: сюда приходят и падения поздних
    фаз, у которых статистика уже собрана.
    """
    await job_repo.finish_job(
        pool, job_id=job_id, status="failed", error_text=reason[:500]
    )
    if code:
        await job_repo.merge_stats(pool, job_id=job_id, patch={"error_code": code})
