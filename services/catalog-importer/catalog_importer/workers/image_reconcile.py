from __future__ import annotations

import logging

from catalog_importer.queue.stream import enqueue_image_tasks
from catalog_importer.workers.pipeline import image_tasks

log = logging.getLogger("catalog_importer.image_worker")


async def requeue_orphaned_image_tasks(deps) -> int:
    """Вернуть в очередь задачи, которые из неё выпали.

    У стрима `catalog_import:images` стоит `maxlen=100_000`, и XADD вытесняет
    самые старые записи — непрочитанные в том числе. Каталог на шестьдесят
    тысяч фотографий, залитый поверх недокачанного, выбивал остаток
    предыдущего: задачи оставались `pending` навсегда, а прогон — навсегда в
    `downloading_images`. Так у одного поставщика осиротели 29 351 задача.

    Звать это можно только когда стрим пуст: тогда `pending` в базе означает
    ровно одно — записи нет. Пока очередь разбирается, задача может честно
    ждать своей очереди часами, и сверка приняла бы её за потерянную.

    Отсюда же следует, что длина каталога больше ни на что не влияет: даже
    если вытеснит всё, база помнит задачи целиком, и они вернутся сами.
    """
    tasks = await image_tasks.list_orphaned_image_tasks(
        deps.pool,
        stale_seconds=deps.reconcile_stale_s,
        limit=deps.reconcile_batch,
    )
    if not tasks:
        return 0

    enqueued = await enqueue_image_tasks(
        deps.redis,
        stream=deps.image_stream_name,
        tasks=tasks,
    )
    await image_tasks.mark_image_tasks_requeued(
        deps.pool,
        [task["id"] for task in tasks],
    )
    log.warning(
        "сверка с базой: %s задач на фото выпали из очереди и поставлены заново",
        enqueued,
    )
    return enqueued
