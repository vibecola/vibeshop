from __future__ import annotations

import uuid

from catalog_importer.queue.stream import enqueue_import
from catalog_importer.services import jobs as job_repo


async def enqueue_apply(deps, validate_job: dict) -> uuid.UUID:
    """Ставит apply-задачу из успешно завершённой validate-задачи (авто-apply).

    Используется планировщиком фидов: validate-задача с auto_apply=True по
    завершении сама порождает apply. Наследует importer_slug/file_path/
    source_filename/feed_source_id и delete_missing от validate-задачи (которая
    получила их от источника фида). Работает напрямую через job_repo + стрим,
    без intake (тому нужен UploadFile).
    """
    new_job_id = uuid.uuid4()
    company_id = validate_job["company_id"]
    await job_repo.insert_job(
        deps.pool,
        job_id=new_job_id,
        company_id=company_id,
        phase="apply",
        importer_slug=validate_job["importer_slug"],
        file_path=validate_job["file_path"],
        source_filename=validate_job["source_filename"],
        parent_job_id=validate_job["id"],
        delete_missing=validate_job.get("delete_missing", True),
        feed_source_id=validate_job.get("feed_source_id"),
    )
    await enqueue_import(
        deps.redis,
        stream=deps.stream_name,
        job_id=str(new_job_id),
        phase="apply",
        company_id=company_id,
    )
    return new_job_id
