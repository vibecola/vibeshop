import asyncio
import gzip
import logging
import shutil
import tarfile
import time
from pathlib import Path

import asyncpg

from catalog_importer.config import resolve_project_path
from catalog_importer.services import category_mappings
from catalog_importer.workers.pipeline.image_tasks import delete_terminal_image_tasks

log = logging.getLogger("catalog_importer.cleanup")


async def run_cleanup_once(
    pool: asyncpg.Pool,
    upload_dir: Path,
    *,
    image_tasks_retention_days: int = 30,
    unmapped_category_retention_days: int = 30,
    compress_sources_after_days: int = 1,
) -> None:
    # Исходные файлы импорта НЕ удаляем: они нужны для аудита (доказать, что
    # именно загрузила компания, если она оспаривает удаление товаров).
    # Чистим только зависшие в очереди job и обрывки незавершённых загрузок,
    # а отработавшие файлы лент сжимаем.
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE catalog_import.jobs
               SET status = 'failed',
                   error_text = 'stale queued',
                   finished_at = now(),
                   updated_at = now()
             WHERE status = 'queued'
               AND queued_at < now() - interval '6 hours'
            """
        )

    removed = await delete_terminal_image_tasks(
        pool, older_than_days=image_tasks_retention_days
    )
    if removed:
        log.info("cleanup removed %d terminal image_tasks", removed)

    # Несопоставленные пути от удалённых фидов иначе висят в списке вечно и
    # компания не отличает мёртвые строки от живых (живые обновляют last_seen_at
    # на каждом синке).
    stale_paths = await category_mappings.delete_stale_unmapped(
        pool, older_than_days=unmapped_category_retention_days
    )
    if stale_paths:
        log.info("cleanup removed %d stale unmapped category paths", stale_paths)

    await remove_stale_tmp(upload_dir, older_than_seconds=3600)

    if compress_sources_after_days > 0:
        packed = await compress_finished_feed_sources(
            pool, upload_dir, older_than_days=compress_sources_after_days
        )
        if packed:
            log.info("cleanup compressed %d feed source artifacts", packed)


# Задача «в покое»: файл ей больше не понадобится. Validate автосинка остаётся
# в `awaiting_apply` навсегда — её закрывает появление apply-ребёнка, а не
# смена статуса, поэтому одного списка статусов мало. `awaiting_apply` без
# ребёнка ждёт подтверждения человека и файл читает; `downloading_images` файл
# уже не читает, но это ещё живая задача, и трогать под ней диск незачем.
_FEED_ARTIFACTS_AT_REST_SQL = """
WITH paths AS (
    SELECT j.file_path,
           array_agg(j.id) AS job_ids,
           bool_and(
               j.status IN (
                   'done', 'done_with_warnings', 'images_cancelled',
                   'cancelled', 'failed'
               )
               OR (
                   j.status = 'awaiting_apply'
                   AND EXISTS (
                       SELECT 1
                         FROM catalog_import.jobs AS child
                        WHERE child.parent_job_id = j.id
                          AND child.phase = 'apply'
                   )
               )
           ) AS at_rest,
           max(COALESCE(j.finished_at, j.updated_at)) AS touched_at
      FROM catalog_import.jobs AS j
     WHERE j.feed_source_id IS NOT NULL
     GROUP BY j.file_path
)
SELECT p.file_path
  FROM paths AS p
 WHERE p.at_rest
   AND p.touched_at < now() - make_interval(days => $1)
   AND NOT EXISTS (
       SELECT 1
         FROM catalog_import.feed_sources AS s
        WHERE s.last_job_id = ANY(p.job_ids)
   )
"""


async def compress_finished_feed_sources(
    pool: asyncpg.Pool, upload_dir: Path, *, older_than_days: int
) -> int:
    """Сжимает исходные файлы завершённых задач автосинка. Возвращает число сжатых.

    Файлы хранятся для аудита и не удаляются — но аудиту нужно содержимое, а не
    несжатый вид. Выгрузка на 112 МБ, меняющаяся каждый день, клала в том по
    120 МБ в сутки, и за три месяца он занял 3,9 ГБ из 30 на диске прода.

    Только задачи лент. Загрузку файлом (`feed_source_id IS NULL`) можно
    перезапустить из завершённой задачи (`rerun_job`), и она читает файл по
    исходному пути; к тому же xlsx — уже zip, сжимать его нечем. Файл последней
    задачи каждой ленты тоже остаётся как есть: по нему строятся подсказки
    правил (`intake._last_feed_file`).

    Рядом с `x.yml` появляется `x.yml.gz`, вместо папки задачи — `<job>.tar.gz`.
    `file_path` в базе не меняется: по нему архив и находится.
    """
    rows = await pool.fetch(_FEED_ARTIFACTS_AT_REST_SQL, older_than_days)
    root = upload_dir.resolve()
    packed = 0
    for row in rows:
        artifact = _artifact_of(resolve_project_path(row["file_path"]), root)
        if artifact is None or not artifact.exists():
            continue
        try:
            await asyncio.to_thread(_compress_artifact, artifact)
        except OSError as exc:
            log.warning("cleanup compress failed for %s: %s", artifact, exc)
            continue
        packed += 1
    return packed


def _artifact_of(path: Path, root: Path) -> Path | None:
    """Что лежит в каталоге загрузок под задачей: сам файл или папка задачи.

    Формат из нескольких файлов и снимок Диска кладутся в папку `<job_id>/`, и
    `file_path` указывает внутрь неё. Всё, что не лежит в каталоге загрузок на
    первом или втором уровне, не наше — `None`, и такой путь не трогаем.
    """
    path = path.resolve()
    if path.parent == root:
        return path
    if path.parent.parent == root:
        return path.parent
    return None


def _compress_artifact(artifact: Path) -> None:
    # Сначала архив под временным именем, потом переименование, потом удаление
    # исходника: обрыв на любом шаге оставляет либо исходник, либо готовый
    # архив. Обрывок `.tmp.*` подберёт `remove_stale_tmp`.
    if artifact.is_dir():
        final = artifact.with_name(f"{artifact.name}.tar.gz")
        tmp = artifact.with_name(f".tmp.{final.name}")
        with tarfile.open(tmp, "w:gz") as archive:
            archive.add(artifact, arcname=artifact.name)
        tmp.replace(final)
        shutil.rmtree(artifact)
        return

    final = artifact.with_name(f"{artifact.name}.gz")
    tmp = artifact.with_name(f".tmp.{final.name}")
    with artifact.open("rb") as source, gzip.open(tmp, "wb") as target:
        shutil.copyfileobj(source, target, length=1024 * 1024)
    tmp.replace(final)
    artifact.unlink()


async def remove_stale_tmp(upload_dir: Path, *, older_than_seconds: int) -> None:
    if not upload_dir.is_dir():
        return

    threshold = time.time() - older_than_seconds
    for path in upload_dir.glob(".tmp.*"):
        try:
            if path.stat().st_mtime < threshold:
                path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("cleanup tmp unlink failed for %s: %s", path, exc)


async def cleanup_loop(
    pool: asyncpg.Pool,
    upload_dir: Path,
    interval_s: int = 21_600,
    *,
    image_tasks_retention_days: int = 30,
    unmapped_category_retention_days: int = 30,
    compress_sources_after_days: int = 1,
) -> None:
    while True:
        try:
            await run_cleanup_once(
                pool,
                upload_dir,
                image_tasks_retention_days=image_tasks_retention_days,
                unmapped_category_retention_days=unmapped_category_retention_days,
                compress_sources_after_days=compress_sources_after_days,
            )
        except Exception:
            log.exception("cleanup iteration failed")
        await asyncio.sleep(interval_s)
