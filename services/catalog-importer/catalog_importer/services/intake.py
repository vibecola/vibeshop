from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import asyncpg
from asyncpg.exceptions import UniqueViolationError
from fastapi import UploadFile
from redis.asyncio import Redis

from catalog_importer.clients.api_server import (
    ApiServerClient,
    ApiServerUnavailable,
    CompanyAccessDenied,
)
from catalog_importer.config import resolve_project_path
from catalog_importer.importers.common.category_path import normalize_path
from catalog_importer.importers.registry import (
    UnknownImporterError,
    get_import_parser,
    list_import_parsers,
)
from catalog_importer.importers.sonandsova import SONANDSOVA_SLUG
from catalog_importer.importers.xlsx.product_row import ImportValidationError
from catalog_importer.queue.cancel import set_cancel_flag
from catalog_importer.queue.stream import (
    delete_image_entries_by_job_id,
    delete_import_entries_by_job_id,
    enqueue_import,
)
from catalog_importer.services import category_mappings as category_mapping_repo
from catalog_importer.services import (
    company_settings,
    feed_probe,
    feed_sniff,
    feed_url,
    image_failures,
    job_reindex,
    rule_preview,
    transistor_auth,
)
from catalog_importer.services import feed_sources as feed_repo
from catalog_importer.services import jobs as job_repo
from catalog_importer.services.importer_resolver import (
    DEFAULT_IMPORTER_SLUG,
    resolve_importer_slug,
)
from catalog_importer.storage.uploads import FileTooLarge, save_upload
from catalog_importer.workers.pipeline import image_tasks

log = logging.getLogger("catalog_importer.intake")


class BadFile(Exception):
    pass


class FileTooLargeError(Exception):
    pass


class CompanyDenied(Exception):
    pass


class ApiServerDown(Exception):
    pass


class JobNotFound(Exception):
    pass


class ValidateNotDone(Exception):
    pass


class AlreadyApplied(Exception):
    pass


class FileExpired(Exception):
    pass


class EnqueueFailed(Exception):
    pass


class JobNotQueued(Exception):
    pass


class JobNotFailed(Exception):
    pass


class ImageCancelNotAllowed(Exception):
    pass


class ImporterNotFound(Exception):
    pass


class DefaultImporterNotCustom(Exception):
    pass


class CancelNotAllowed(Exception):
    pass


class FeedSourceNotFound(Exception):
    pass


class BadFeedUrl(Exception):
    pass


class FeedSyncTooSoon(Exception):
    pass


class FeedAlreadyExists(Exception):
    pass


class CategoryMappingNotFound(Exception):
    pass


class RerunNotAllowed(Exception):
    pass


@dataclass
class Deps:
    pool: asyncpg.Pool
    redis: Redis
    api_client: ApiServerClient | object
    upload_dir: Path
    max_upload_mb: int
    stream_name: str
    # Потолок тела фида — отдельно от загрузки формой: выгрузка Transistor
    # весит 112 МБ, а форму режет ещё и nginx.
    feed_max_mb: int = 256
    image_stream_name: str = "catalog_import:images"
    feed_fetch_timeout_s: int = 120
    google_drive_client: object | None = None
    google_drive_limits: object | None = None
    # Учётные данные дилерского кабинета Transistor. Пустые — обычное дело:
    # парсер выдан не всем, и остальные фиды об этом знать не должны.
    transistor_login: str = ""
    transistor_password: str = ""


def _job_file_path(file_path: str) -> Path:
    return resolve_project_path(file_path)


def _stats_with_cancellation(job: dict, *, stage: str) -> dict:
    """Возвращает stats джобы с пометкой об отмене (этап + время).

    Нужно, чтобы отмена на любом этапе (queue/validate/apply/images) не
    терялась, а фиксировалась в истории импортов и было видно, где именно
    импорт прервали.
    """
    raw = job.get("stats")
    if isinstance(raw, str):
        stats = json.loads(raw)
    else:
        stats = dict(raw or {})
    stats["cancellation"] = {
        "stage": stage,
        "cancelled_at": datetime.now(UTC).isoformat(),
    }
    return stats


def _validate_upload(upload: UploadFile, slug: str) -> None:
    """Годится ли файл выбранному формату.

    Проверка идёт ПО ПАРСЕРУ, а не по общему списку из двух расширений, и это
    та же мысль, что в `parse_file`: формат знает, что он читает. Общий список
    отвечал на вопрос «бывает ли такое у нас вообще» и потому ошибался в обе
    стороны. Текстовый прайс, залитый под официальным шаблоном, проходил сюда и
    падал позже английской строкой из `parse_file`; .json от Tilda получал
    «only .xlsx and .txt files are allowed», хотя дело не в файле, а в том, что
    такой формат приезжает по ссылке.

    Сообщения отсюда доезжают до экрана целиком (см. `_http_exception`),
    поэтому они на русском и называют, что делать.
    """
    try:
        parser = get_import_parser(slug)
    except UnknownImporterError as exc:
        # Слаг мог остаться в настройках компании после того, как парсер убрали
        # из реестра. Сказать это сразу честнее, чем завести задачу, которая
        # умрёт в воркере.
        raise BadFile(f"формат «{slug}» больше не поддерживается") from exc

    accepted = parser.upload_extensions
    if not accepted:
        raise BadFile(
            f"формат «{slug}» приезжает по ссылке, файлом его загрузить нельзя"
        )

    filename = (upload.filename or "").lower()
    if not any(filename.endswith(ext) for ext in accepted):
        expected = " или ".join(accepted)
        raise BadFile(f"формат «{slug}» принимает только {expected}")

    content_type = (upload.content_type or "").lower().split(";")[0].strip()
    allowed = {
        "",
        "application/octet-stream",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "text/plain",
    }
    if content_type not in allowed:
        raise BadFile(f"файл пришёл с неожиданным типом: {content_type}")


async def _check_access(deps: Deps, company_id: int) -> None:
    try:
        await deps.api_client.check_company_access(company_id)
    except CompanyAccessDenied as exc:
        raise CompanyDenied(str(exc)) from exc
    except ApiServerUnavailable as exc:
        raise ApiServerDown(str(exc)) from exc


async def _enqueue_or_fail(
    deps: Deps,
    *,
    job_id: uuid.UUID,
    phase: str,
    company_id: int,
) -> None:
    try:
        await enqueue_import(
            deps.redis,
            stream=deps.stream_name,
            job_id=str(job_id),
            phase=phase,
            company_id=company_id,
        )
    except Exception as exc:
        await job_repo.mark_enqueue_failed(deps.pool, job_id, str(exc))
        raise EnqueueFailed(str(exc)) from exc


async def _accepted_payload(
    deps: Deps,
    *,
    job_id: uuid.UUID,
    phase: str,
    importer_slug: str,
    validate_job_id: uuid.UUID | None = None,
) -> dict:
    job = await job_repo.get_job(deps.pool, job_id)
    queue_position = await job_repo.queue_position(deps.pool, job)
    return {
        "job_id": str(job_id),
        "phase": phase,
        "status": "queued",
        "importer_slug": importer_slug,
        "queue_position": queue_position,
        "validate_job_id": str(validate_job_id) if validate_job_id else None,
    }


async def start_validate(
    deps: Deps,
    *,
    company_id: int,
    upload: UploadFile,
    requested_slug: str | None,
    request_ip: str | None = None,
) -> dict:
    await _check_access(deps, company_id)
    slug = await resolve_importer_slug(
        deps.pool,
        company_id=company_id,
        requested=requested_slug,
    )
    _validate_upload(upload, slug)

    job_id = uuid.uuid4()
    try:
        file_path = await save_upload(
            upload,
            upload_dir=deps.upload_dir,
            job_id=str(job_id),
            max_mb=deps.max_upload_mb,
        )
    except FileTooLarge as exc:
        raise FileTooLargeError(str(exc)) from exc

    await job_repo.insert_job(
        deps.pool,
        job_id=job_id,
        company_id=company_id,
        phase="validate",
        importer_slug=slug,
        file_path=str(file_path),
        source_filename=upload.filename,
        delete_missing=False,
        request_ip=request_ip,
    )
    await _enqueue_or_fail(
        deps,
        job_id=job_id,
        phase="validate",
        company_id=company_id,
    )
    return await _accepted_payload(
        deps,
        job_id=job_id,
        phase="validate",
        importer_slug=slug,
    )


def _company_importers_payload(
    company_id: int,
    custom_slug: str | None,
    access_slugs: list[str] | tuple[str, ...] = (),
) -> dict:
    slugs = [DEFAULT_IMPORTER_SLUG]
    for value in (custom_slug, *access_slugs):
        normalized = (value or "").strip()
        if normalized and normalized not in slugs:
            slugs.append(normalized)
    return {
        "company_id": company_id,
        "importers": [_importer_payload(slug) for slug in slugs],
    }


def _importer_payload(slug: str) -> dict:
    """Один формат так, как его показывает экран загрузки.

    Расширения едут вместе со слагом не для полноты: мастер строит по ним
    `accept` у поля выбора файла и подпись под кнопкой. Пока их тут не было, он
    держал собственный список — и тот разошёлся с сервером сразу в двух местах.

    Слаг, которого нет в реестре, отдаём без расширений, а не роняем список:
    настройка компании может пережить парсер, и увидеть такой формат на экране
    (пустым, без загрузки) полезнее, чем получить пустой список форматов.
    """
    try:
        parser = get_import_parser(slug)
    except UnknownImporterError:
        return {
            "slug": slug,
            "extensions": [],
            "upload_extensions": [],
            "is_default": slug == DEFAULT_IMPORTER_SLUG,
        }
    return {
        "slug": parser.slug,
        "extensions": list(parser.accepted_extensions),
        "upload_extensions": list(parser.upload_extensions),
        "is_default": parser.slug == DEFAULT_IMPORTER_SLUG,
    }


def list_available_importers() -> dict:
    """Реестр парсеров целиком — то, из чего админ выбирает при назначении.

    Расширения отдаются рядом со слагом не для красоты: они единственное, что
    отличает парсеры друг от друга на экране, где ни один слаг ничего не
    говорит («mtmltd» принимает .txt, «tilda» — .json). Назвать их человеческим
    языком здесь нельзя — подписи живут во фронте, а сервис отвечает за то,
    что реально примет `parse_file`.
    """
    return {
        "importers": [
            _importer_payload(parser.slug) for parser in list_import_parsers()
        ],
    }


async def list_companies_with_importers(deps: Deps) -> dict:
    """Компании, которым назначен свой парсер, — для админского списка.

    Строка компании несёт обе стороны настройки: `custom_importer_slug` —
    парсер по умолчанию, `access_slugs` — дополнительно выданные. Сводить их в
    один плоский список, как это делает `_company_importers_payload` для
    мастера, здесь нельзя: экран назначения обязан показывать, что именно
    отменяет действие, а «убрать основной» и «отобрать доступ» — разные ручки.
    """
    return {"companies": await company_settings.list_companies_with_importers(deps.pool)}


async def list_company_importers(deps: Deps, company_id: int) -> dict:
    custom_slug = await company_settings.get_custom_importer_slug(
        deps.pool,
        company_id,
    )
    access_slugs = await company_settings.list_importer_access(deps.pool, company_id)
    return _company_importers_payload(company_id, custom_slug, access_slugs)


async def set_company_custom_importer(
    deps: Deps,
    *,
    company_id: int,
    importer_slug: str,
) -> dict:
    normalized = importer_slug.strip()
    if normalized == DEFAULT_IMPORTER_SLUG:
        raise DefaultImporterNotCustom("default importer cannot be assigned as custom")
    try:
        get_import_parser(normalized)
    except UnknownImporterError as exc:
        raise ImporterNotFound(f"importer not found: {normalized}") from exc

    await company_settings.set_custom_importer_slug(
        deps.pool,
        company_id=company_id,
        importer_slug=normalized,
    )
    return _company_importers_payload(
        company_id,
        normalized,
        await company_settings.list_importer_access(deps.pool, company_id),
    )


async def delete_company_custom_importer(deps: Deps, company_id: int) -> dict:
    await company_settings.delete_custom_importer_slug(deps.pool, company_id)
    return _company_importers_payload(
        company_id,
        None,
        await company_settings.list_importer_access(deps.pool, company_id),
    )


async def grant_company_importer_access(
    deps: Deps,
    *,
    company_id: int,
    importer_slug: str,
) -> dict:
    normalized = importer_slug.strip()
    try:
        get_import_parser(normalized)
    except UnknownImporterError as exc:
        raise ImporterNotFound(f"importer not found: {normalized}") from exc
    await company_settings.grant_importer_access(
        deps.pool,
        company_id=company_id,
        importer_slug=normalized,
    )
    return await list_company_importers(deps, company_id)


async def revoke_company_importer_access(
    deps: Deps,
    *,
    company_id: int,
    importer_slug: str,
) -> dict:
    await company_settings.revoke_importer_access(
        deps.pool,
        company_id=company_id,
        importer_slug=importer_slug.strip(),
    )
    return await list_company_importers(deps, company_id)


async def start_apply_by_job(
    deps: Deps,
    *,
    job_id: uuid.UUID,
    delete_missing: bool,
    request_ip: str | None = None,
) -> dict:
    job = await job_repo.get_job(deps.pool, job_id)
    if job is None:
        raise JobNotFound()
    if job["phase"] != "validate" or job["status"] != "awaiting_apply":
        raise ValidateNotDone()
    if await job_repo.has_apply_child(deps.pool, job_id):
        raise AlreadyApplied()
    if not _job_file_path(job["file_path"]).exists():
        raise FileExpired()

    await _check_access(deps, job["company_id"])
    return await enqueue_apply_for_validated(
        deps,
        job,
        delete_missing=delete_missing,
        request_ip=request_ip,
    )


async def enqueue_apply_for_validated(
    deps: Deps,
    validate_job: dict,
    *,
    delete_missing: bool,
    request_ip: str | None = None,
) -> dict:
    """Создаёт apply-задачу из завершённой validate-задачи и ставит её в стрим.

    Наследует importer_slug/file_path/source_filename/feed_source_id от validate.
    Используется и ручным apply (start_apply_by_job), и авто-apply из воркера.
    """
    company_id = validate_job["company_id"]
    validate_job_id = validate_job["id"]
    new_job_id = uuid.uuid4()
    await job_repo.insert_job(
        deps.pool,
        job_id=new_job_id,
        company_id=company_id,
        phase="apply",
        importer_slug=validate_job["importer_slug"],
        file_path=validate_job["file_path"],
        source_filename=validate_job["source_filename"],
        parent_job_id=validate_job_id,
        delete_missing=delete_missing,
        request_ip=request_ip,
        feed_source_id=validate_job.get("feed_source_id"),
    )
    await _enqueue_or_fail(
        deps,
        job_id=new_job_id,
        phase="apply",
        company_id=company_id,
    )
    return await _accepted_payload(
        deps,
        job_id=new_job_id,
        phase="apply",
        importer_slug=validate_job["importer_slug"],
        validate_job_id=validate_job_id,
    )


async def rerun_job(
    deps: Deps,
    job_id: uuid.UUID,
    *,
    request_ip: str | None = None,
) -> dict:
    """Повторно запускает xlsx-импорт из завершённой джобы {job_id}, не требуя
    повторной загрузки файла.

    Сценарий: xlsx-импорт surf-ит непокрытые пути категорий, пользователь их
    маппит и хочет прогнать импорт заново. Планировщика (как у фидов) для xlsx
    нет, поэтому rerun создаёт НОВУЮ validate-джобу с тем же
    file_path/importer_slug/delete_missing. Фид-джобы ресинкаются планировщиком —
    для них rerun запрещён. Если файл уже вычищен ретеншном — 410 и джоба не
    создаётся.
    """
    job = await job_repo.get_job(deps.pool, job_id)
    if job is None:
        raise JobNotFound()
    if job.get("feed_source_id") is not None:
        raise RerunNotAllowed("feed imports re-sync via the scheduler, not rerun")
    if job["status"] in ("queued", "running"):
        raise RerunNotAllowed("cannot rerun a job that is still in progress")

    file_path = job["file_path"]
    if not file_path or not _job_file_path(file_path).exists():
        raise FileExpired()

    await _check_access(deps, job["company_id"])

    new_job_id = uuid.uuid4()
    await job_repo.insert_job(
        deps.pool,
        job_id=new_job_id,
        company_id=job["company_id"],
        phase="validate",
        importer_slug=job["importer_slug"],
        file_path=file_path,
        source_filename=job["source_filename"],
        delete_missing=job["delete_missing"],
        request_ip=request_ip,
    )
    await _enqueue_or_fail(
        deps,
        job_id=new_job_id,
        phase="validate",
        company_id=job["company_id"],
    )
    return await _accepted_payload(
        deps,
        job_id=new_job_id,
        phase="validate",
        importer_slug=job["importer_slug"],
    )


async def start_apply_standalone(
    deps: Deps,
    *,
    company_id: int,
    upload: UploadFile,
    requested_slug: str | None,
    delete_missing: bool,
    request_ip: str | None = None,
) -> dict:
    await _check_access(deps, company_id)
    slug = await resolve_importer_slug(
        deps.pool,
        company_id=company_id,
        requested=requested_slug,
    )
    _validate_upload(upload, slug)

    job_id = uuid.uuid4()
    try:
        file_path = await save_upload(
            upload,
            upload_dir=deps.upload_dir,
            job_id=str(job_id),
            max_mb=deps.max_upload_mb,
        )
    except FileTooLarge as exc:
        raise FileTooLargeError(str(exc)) from exc

    await job_repo.insert_job(
        deps.pool,
        job_id=job_id,
        company_id=company_id,
        phase="apply",
        importer_slug=slug,
        file_path=str(file_path),
        source_filename=upload.filename,
        delete_missing=delete_missing,
        request_ip=request_ip,
    )
    await _enqueue_or_fail(
        deps,
        job_id=job_id,
        phase="apply",
        company_id=company_id,
    )
    return await _accepted_payload(
        deps,
        job_id=job_id,
        phase="apply",
        importer_slug=slug,
    )


def _format_dt(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat().replace("+00:00", "Z")


async def get_status(deps: Deps, job_id: uuid.UUID) -> dict | None:
    job = await job_repo.get_job(deps.pool, job_id)
    if job is None:
        return None

    return await _status_payload(deps, job)


_UNSET = object()
_EMPTY_IMAGE_PROGRESS = {
    "total": 0,
    "uploaded": 0,
    "pending": 0,
    "running": 0,
    "failed": 0,
    "cancelled": 0,
    "remaining": 0,
}


async def _status_payload(deps: Deps, job: dict, *, image_tasks=_UNSET) -> dict:
    apply_child_id = None
    if job["phase"] == "validate":
        apply_child_id = await job_repo.find_apply_child_id(deps.pool, job["id"])

    parent_job_id = job["parent_job_id"]
    failures = None
    if image_tasks is _UNSET:
        image_tasks = (
            await job_repo.image_task_progress(deps.pool, job["id"])
            if job["phase"] == "apply"
            else None
        )
        if image_tasks and image_tasks.get("failed"):
            failures = image_failures.summarize(
                await job_repo.failed_image_groups(deps.pool, job["id"])
            )

    stats_dict = (
        json.loads(job["stats"])
        if not isinstance(job["stats"], (dict, type(None)))
        else job["stats"]
    )
    stats_view = stats_dict or {}

    return {
        "job_id": str(job["id"]),
        "company_id": job["company_id"],
        "phase": job["phase"],
        "status": job["status"],
        "step": job.get("step"),
        "importer_slug": job["importer_slug"],
        "progress": job["progress"],
        "processed_rows": stats_view.get("processed_rows"),
        "total_rows": stats_view.get("total_rows"),
        "preview": stats_view.get("preview"),
        "queue_position": await job_repo.queue_position(deps.pool, job),
        "stats": stats_dict,
        "image_tasks": image_tasks,
        "image_failures": failures,
        "error_text": job["error_text"],
        "source_filename": job["source_filename"],
        "file_available": _file_still_there(job),
        # Из какой ленты приехала задача (NEC-543). Поле было в схеме и никогда
        # не заполнялось: экран выкручивался, ища ленту с совпавшим
        # `last_job_id`, — так узнаётся ровно последний прогон каждой ленты, а
        # вся история до него подписывалась именем временного файла
        # (`drive-manifest.json`, `getproductslist.json`). Своих источников
        # компания в этих именах не узнавала. `None` — загрузка файлом.
        "feed_source_id": (
            str(job["feed_source_id"]) if job.get("feed_source_id") else None
        ),
        "request_ip": job.get("request_ip"),
        "delete_missing": job["delete_missing"] if job["phase"] == "apply" else None,
        "validate_job_id": (
            str(parent_job_id) if job["phase"] == "apply" and parent_job_id else None
        ),
        "apply_job_id": str(apply_child_id) if apply_child_id else None,
        "created_at": _format_dt(job["created_at"]),
        "started_at": _format_dt(job["started_at"]),
        "finished_at": _format_dt(job["finished_at"]),
        "archived_at": _format_dt(job.get("archived_at")),
    }


def _file_still_there(job: dict) -> bool:
    """Лежит ли ещё исходный файл задачи.

    Задача месяцами стоит в `awaiting_apply`, а файл под ней исчезает: том
    пересоздали, каталог загрузок завели заново, снимок Диска не пережил
    переезд. Пульт при этом писал «файл проверен, ждёт вашего подтверждения» и
    показывал кнопку, которая отвечала 410 «file expired» — по-английски и уже
    после нажатия. Отличить одно от другого по статусу нельзя: статус говорит,
    чем кончилась ПРОВЕРКА, а не что лежит на диске сейчас.

    Пустой `file_path` — не потеря: у такой задачи файла и не было, и пугать
    этим нечего.

    Это `stat` на задачу в списке, и мы его не жалеем: списков тут двадцать
    строк, а цена ошибки — кнопка, которая не может сработать.
    """
    path = job.get("file_path")
    if not path:
        return True
    return _job_file_path(path).exists()


async def list_active_uploads(
    deps: Deps,
    *,
    company_id: int | None,
    limit: int,
    offset: int,
) -> list[dict]:
    jobs = await job_repo.list_active_uploads(
        deps.pool,
        company_id=company_id,
        limit=limit,
        offset=offset,
    )
    return await _status_payloads(deps, jobs)


async def list_completed_uploads(
    deps: Deps,
    *,
    company_id: int | None,
    limit: int,
    offset: int,
) -> list[dict]:
    jobs = await job_repo.list_completed_uploads(
        deps.pool,
        company_id=company_id,
        limit=limit,
        offset=offset,
    )
    return await _status_payloads(deps, jobs)


async def _status_payloads(deps: Deps, jobs: list[dict]) -> list[dict]:
    """Строит статус-payload для списка job, считая прогресс картинок одним
    батч-запросом вместо запроса на каждую apply-job (убирает N+1)."""
    apply_ids = [job["id"] for job in jobs if job["phase"] == "apply"]
    progress_map = await job_repo.image_task_progress_for_jobs(deps.pool, apply_ids)
    payloads = []
    for job in jobs:
        if job["phase"] == "apply":
            image_tasks = progress_map.get(job["id"], dict(_EMPTY_IMAGE_PROGRESS))
        else:
            image_tasks = None
        payloads.append(await _status_payload(deps, job, image_tasks=image_tasks))
    return payloads


async def archive_failed_upload(deps: Deps, job_id: uuid.UUID) -> dict:
    job = await job_repo.get_job(deps.pool, job_id)
    if job is None:
        raise JobNotFound()
    if job["status"] != "failed":
        raise JobNotFailed()

    archived_job = await job_repo.archive_failed_job(deps.pool, job_id)
    if archived_job is None:
        raise JobNotFound()
    return await _status_payload(deps, archived_job)


async def cancel_job_images(deps: Deps, job_id: uuid.UUID) -> dict:
    job = await job_repo.get_job(deps.pool, job_id)
    if job is None:
        raise JobNotFound()
    if job["phase"] != "apply":
        raise ImageCancelNotAllowed("only apply jobs can cancel image downloads")
    if job["status"] == "images_cancelled":
        progress = await job_repo.image_task_progress(deps.pool, job_id)
        return {
            "job_id": str(job_id),
            "status": "images_cancelled",
            "cancelled": progress["cancelled"],
            "deleted_stream_entries": 0,
            "image_tasks": progress,
        }
    if job["status"] != "downloading_images":
        raise ImageCancelNotAllowed(
            "only jobs with downloading_images status can cancel image downloads"
        )

    cancelled = await image_tasks.cancel_unfinished_image_tasks(
        deps.pool,
        job_id=job_id,
    )
    deleted_stream_entries = await delete_image_entries_by_job_id(
        deps.redis,
        stream=deps.image_stream_name,
        job_id=str(job_id),
    )
    progress = await job_repo.image_task_progress(deps.pool, job_id)

    stats = (
        json.loads(job["stats"])
        if not isinstance(job["stats"], (dict, type(None)))
        else dict(job["stats"] or {})
    )
    image_stats = dict(stats.get("image_tasks") or {})
    image_stats.update(
        {
            "cancelled": True,
            "cancelled_count": progress["cancelled"],
            "deleted_stream_entries": deleted_stream_entries,
        }
    )
    stats["image_tasks"] = image_stats
    stats["cancellation"] = {
        "stage": "images",
        "cancelled_at": datetime.now(UTC).isoformat(),
    }

    transitioned = await job_repo.finish_job_from(
        deps.pool,
        job_id=job_id,
        expected_status="downloading_images",
        status="images_cancelled",
        stats=stats,
        progress=100,
    )
    # Отмена — такой же конец фото, как последнее скачанное: товары пройдены,
    # что успело — прикреплено, и индекс обновляется один раз как есть. Без
    # этого импорт без finalize (apply при ожидающих фото ресинк не просит) так
    # и не попадал бы в поиск. Если переход раньше сделал воркер, ресинк уже
    # попросил он. Сбой ресинка отмену не отменяет.
    if transitioned:
        try:
            await job_reindex.reindex_job(
                deps.pool,
                deps.api_client,
                job_id=job_id,
                company_id=job["company_id"],
                feed_source_id=job.get("feed_source_id"),
            )
        except Exception:
            log.exception(
                "переиндексация после отмены фото задачи %s не прошла", job_id
            )
    return {
        "job_id": str(job_id),
        "status": "images_cancelled",
        "cancelled": cancelled,
        "deleted_stream_entries": deleted_stream_entries,
        "image_tasks": progress,
    }


async def cancel_job(deps: Deps, job_id: uuid.UUID) -> dict:
    job = await job_repo.get_job(deps.pool, job_id)
    if job is None:
        raise JobNotFound()

    phase = job["phase"]
    status = job["status"]

    if phase == "validate" and status == "awaiting_apply":
        file_path = job["file_path"]
        if file_path and await job_repo.file_reference_count(deps.pool, file_path) <= 1:
            path = _job_file_path(file_path)
            path.unlink(missing_ok=True)
        await job_repo.finish_job(
            deps.pool,
            job_id=job_id,
            status="cancelled",
            stats=_stats_with_cancellation(job, stage="validate"),
        )
        return {"job_id": str(job_id), "status": "cancelled", "cancel_requested": True}

    if phase == "apply" and status == "running":
        await set_cancel_flag(deps.redis, str(job_id))
        return {"job_id": str(job_id), "status": "running", "cancel_requested": True}

    raise CancelNotAllowed(
        f"cancel is only allowed for awaiting_apply or running apply jobs, "
        f"got phase={phase} status={status}"
    )


async def delete_queued_job(deps: Deps, job_id: uuid.UUID) -> dict:
    job = await job_repo.get_job(deps.pool, job_id)
    if job is None:
        raise JobNotFound()
    if job["status"] != "queued":
        raise JobNotQueued()

    deleted_stream_entries = await delete_import_entries_by_job_id(
        deps.redis,
        stream=deps.stream_name,
        job_id=str(job_id),
    )

    deleted_file = False
    file_path = job["file_path"]
    if file_path and await job_repo.file_reference_count(deps.pool, file_path) <= 1:
        path = _job_file_path(file_path)
        deleted_file = path.exists()
        path.unlink(missing_ok=True)

    # Не удаляем строку физически: отмена из очереди должна остаться в истории
    # импортов и не пропадать незамеченной. Помечаем джобу cancelled.
    await job_repo.finish_job(
        deps.pool,
        job_id=job_id,
        status="cancelled",
        stats=_stats_with_cancellation(job, stage="queued"),
    )
    return {
        "job_id": str(job_id),
        "status": "cancelled",
        "deleted_from_db": False,
        "deleted_stream_entries": deleted_stream_entries,
        "deleted_file": deleted_file,
    }


_MANUAL_SYNC_COOLDOWN = timedelta(minutes=2)

# --- Управление источниками фидов (автосинк по URL) ------------------------
#
# Лимит ручного синка был час — он мешал чинить фид: поставщик правит выгрузку,
# а повторить импорт нельзя ещё час. Вместо него короткий кулдаун: скачивание
# идёт ПРЯМО в HTTP-обработчике (для Tilda это до _MAX_SLICES последовательных
# запросов по FEED_FETCH_TIMEOUT_S каждый), поэтому цикл по кнопке занимал бы
# воркеры API надолго. Company advisory lock здесь не защита — он серилизует
# задачи воркера, а не фетч в API.


async def create_feed_source(
    deps: Deps,
    *,
    company_id: int,
    url: str,
    interval_hours: int,
    importer_slug: str | None = None,
    delete_missing: bool = True,
    enabled: bool = True,
    title: str | None = None,
) -> dict:
    """Заводит источник.

    Ссылку, формат которой мы не читаем, источником не делаем вовсе: проба
    отвечает об этом до сохранения. Молчащий источник в списке обещал бы
    работу, которой никто не ведёт.
    """
    await _check_access(deps, company_id)
    slug = await _resolve_feed_slug(deps, company_id, url, importer_slug)
    await _check_personal_feed_access(deps, company_id, slug)
    normalized = feed_url.normalize_feed_url(url, slug)
    if slug == feed_url.APPHOME_COMMERCE_ML_SLUG:
        # AppHome присылает CommerceML с СодержитТолькоИзменения=true. Отсутствие
        # товара в одном снимке не доказывает удаление, поэтому delete_missing
        # для этого источника всегда выключен.
        delete_missing = False
    try:
        source = await feed_repo.create(
            deps.pool,
            company_id=company_id,
            url=normalized,
            # Показываем компании ссылку в том виде, в каком она её вставила:
            # канонический url нужен для UNIQUE и запроса, а не для глаз.
            raw_url=url.strip(),
            title=_clean_feed_title(title),
            interval_hours=interval_hours,
            importer_slug=slug,
            delete_missing=delete_missing,
            enabled=enabled,
        )
    except UniqueViolationError as exc:
        # Без этого UNIQUE (company_id, url) выходил наружу 500-й с текстом SQL.
        raise FeedAlreadyExists("этот фид уже добавлен") from exc

    # Первый синк — сразу, той же просьбой, что и кнопка «Синхронизировать
    # сейчас». Без неё источник «только по кнопке» не скачивался вовсе, а
    # остальные ждали тика планировщика без единого статуса — компания нажимала
    # «Добавить» и видела карточку, в которой ничего не происходит. Просьба же
    # сразу даёт `queued`, и экран может показать, что работа пошла.
    queued = await feed_repo.request_sync_now(deps.pool, source["id"])
    return queued or source


# Потолок длины названия: это подпись в карточке, а не описание.
_MAX_FEED_TITLE_LEN = 120


def _clean_feed_title(title: str | None) -> str | None:
    """Название необязательное: пустая строка и пробелы — это «нет названия»,
    иначе на карточке вместо ссылки отрисуется пустое место."""
    cleaned = (title or "").strip()
    return cleaned[:_MAX_FEED_TITLE_LEN] or None


async def _resolve_feed_slug(
    deps: Deps,
    company_id: int,
    url: str,
    requested: str | None,
) -> str:
    """Парсер фида: явно указанный, иначе определённый по URL и компании."""
    slug = (requested or "").strip()
    if not slug:
        slug = await _apply_company_fork(
            deps, company_id, feed_url.detect_importer_slug(url)
        )
    try:
        feed_url.validate_feed_url(url, slug)
    except feed_url.FeedUrlError as exc:
        raise BadFeedUrl(str(exc)) from exc
    return slug


async def _apply_company_fork(deps: Deps, company_id: int, base_slug: str) -> str:
    """Подменить базовый парсер покомпанийным форком, если он выдан компании.

    Выдать доступ к форку — необходимое условие, но не достаточное: ссылка
    магазина на Tilda ни в одном символе не отличается от чужой, и по URL форк
    не опознаётся. Без этой подмены компания добавляла бы фид, получала базовый
    `tilda` — и всё, ради чего форк написан, просто не запускалось бы.

    Обратное направление тоже важно: пока форк не выдан, компания получает
    базовый парсер, даже если знает его слаг (это проверяет
    `_check_personal_feed_access`).
    """
    candidates = feed_url.forks_of(base_slug)
    if not candidates:
        return base_slug

    granted = sorted(
        set(await company_settings.list_importer_access(deps.pool, company_id))
        & candidates
    )
    if not granted:
        return base_slug
    if len(granted) > 1:
        # Два форка одного формата — ошибка выдачи прав, а не выбор. Молча взять
        # любой значит читать каталог чужими правилами: у форка своё понимание
        # полей, и результат будет не ошибкой, а неверными данными.
        raise CompanyDenied(
            "компании выдано несколько персональных парсеров для одного формата "
            f"({', '.join(granted)}) — оставьте один"
        )
    return granted[0]


# Парсеры, написанные под соглашения ОДНОГО магазина. Такой слаг нельзя просто
# указать в запросе: он читает поля не так, как их читает формат вообще, и на
# чужом каталоге даст молча неверные данные — например `sonandsova` достаёт цену
# из текста краткого описания, чего никакой другой магазин на Tilda не имеет в
# виду. Доступ выдаётся явно, через `company_importer_access`.
#
# У `transistor` причина другая и более жёсткая: чужой каталог этим парсером
# просто не прочитается (корень не тот), зато сама выгрузка качается из-под
# НАШЕГО дилерского логина, лежащего в секретах сервиса. Слаг приходит в
# запросе, так что без этой проверки любая компания платформы назвала бы его и
# получила дилерский каталог Arlight, скачанный нашим аккаунтом.
_PERSONAL_FEED_SLUGS: dict[str, str] = {
    feed_url.APPHOME_COMMERCE_ML_SLUG: "AppHome CommerceML",
    SONANDSOVA_SLUG: "Son and Sova",
    "transistor": "Transistor (Arlight)",
}


async def _check_personal_feed_access(deps: Deps, company_id: int, slug: str) -> None:
    label = _PERSONAL_FEED_SLUGS.get(slug)
    if label is None:
        return
    allowed = await company_settings.has_importer_access(
        deps.pool,
        company_id=company_id,
        importer_slug=slug,
    )
    if not allowed:
        raise CompanyDenied(
            f"персональный источник {label} не подключён этой компании"
        )


async def list_feed_sources(deps: Deps, company_id: int) -> list[dict]:
    await _check_access(deps, company_id)
    return await feed_repo.list_by_company(deps.pool, company_id)


async def _get_feed_source_or_404(deps: Deps, feed_source_id: uuid.UUID) -> dict:
    source = await feed_repo.get(deps.pool, feed_source_id)
    if source is None:
        raise FeedSourceNotFound()
    return source


def _check_source_rules(slug: str | None, rules) -> None:
    """Правила проверяются при записи, а не на ближайшей синхронизации.

    Молча записанное правило с опечаткой живёт до первого прогона и роняет его
    текстом про разбор — то есть беда приходит через час и не там, где её
    сделали. `rule_kwargs` и есть та проверка, которую делает воркер; зовём её
    в момент нажатия «Сохранить».

    Проверяем под тот парсер, который у источника БУДЕТ: смена ссылки переводит
    его на другой автодетектом, и правила Tilda, оставшиеся у ушедшего в yml
    источника, иначе доживают до синка.

    Неизвестный слаг тут не наша забота: его ловит `_resolve_feed_slug`, а
    падать на нём вторым сообщением значило бы прятать первое.
    """
    if not rules or not slug:
        return
    try:
        get_import_parser(slug).rule_kwargs(rules)
    except UnknownImporterError:
        return


async def update_feed_source(
    deps: Deps,
    feed_source_id: uuid.UUID,
    **fields,
) -> dict:
    source = await _get_feed_source_or_404(deps, feed_source_id)
    await _check_access(deps, source["company_id"])
    # Сменили URL — парсер переопределяем по новой ссылке: иначе фид Tilda,
    # переставленный на YML (или наоборот), молча уходил бы в чужой парсер.
    if "title" in fields:
        fields["title"] = _clean_feed_title(fields["title"])

    new_url = fields.get("url")
    if new_url:
        # Если у источника стоял слаг, отличный от автодетекта СТАРОГО URL, это
        # ручное переопределение — сохраняем его. Иначе фид, заведённый явно как
        # lighttech, после правки ссылки тихо вернулся бы к yml и упал на разборе.
        stored_slug = (source.get("importer_slug") or "").strip()
        was_manual = bool(stored_slug) and stored_slug != feed_url.detect_importer_slug(
            source.get("url") or ""
        )
        requested = fields.get("importer_slug") or (stored_slug if was_manual else None)
        slug = await _resolve_feed_slug(
            deps, source["company_id"], new_url, requested
        )
        await _check_personal_feed_access(deps, source["company_id"], slug)
        fields["importer_slug"] = slug
        fields["url"] = feed_url.normalize_feed_url(new_url, slug)
        fields["raw_url"] = new_url.strip()
        if slug == feed_url.APPHOME_COMMERCE_ML_SLUG:
            fields["delete_missing"] = False
    elif source.get("importer_slug") == feed_url.APPHOME_COMMERCE_ML_SLUG:
        await _check_personal_feed_access(
            deps,
            source["company_id"],
            feed_url.APPHOME_COMMERCE_ML_SLUG,
        )
        fields["delete_missing"] = False

    _check_source_rules(
        fields.get("importer_slug") or source.get("importer_slug"),
        fields["rules"] if "rules" in fields else source.get("rules"),
    )

    try:
        updated = await feed_repo.update(deps.pool, feed_source_id, **fields)
    except UniqueViolationError as exc:
        raise FeedAlreadyExists("у компании уже есть фид с такой ссылкой") from exc
    if updated is None:
        raise FeedSourceNotFound()
    return updated


async def delete_feed_source(deps: Deps, feed_source_id: uuid.UUID) -> None:
    source = await _get_feed_source_or_404(deps, feed_source_id)
    await _check_access(deps, source["company_id"])
    await feed_repo.delete(deps.pool, feed_source_id)


async def suspend_company_feeds(deps: Deps, company_id: int) -> dict:
    """Остановить фиды компании, чей аккаунт удалён. Зовёт api-server.

    Доступ компании здесь не проверяется: она удалена, и проверка ответила бы
    отказом на ту самую операцию, ради которой удаление сюда и пришло.
    """
    suspended = await feed_repo.suspend_for_company(deps.pool, company_id)
    return {"company_id": company_id, "feeds": suspended}


async def purge_company_feeds(deps: Deps, company_id: int) -> dict:
    """Снести фиды и сопоставление папок компании: месяц на восстановление истёк.

    Доступ не проверяется по той же причине, что в `suspend_company_feeds`.
    """
    removed = await feed_repo.purge_for_company(deps.pool, company_id)
    return {"company_id": company_id, **removed}


async def resume_company_feeds(deps: Deps, company_id: int) -> dict:
    """Вернуть фиды компании в работу: аккаунт восстановлен."""
    resumed = await feed_repo.resume_for_company(deps.pool, company_id)
    return {"company_id": company_id, "feeds": resumed}


async def sync_feed_now(deps: Deps, feed_source_id: uuid.UUID) -> dict:
    source = await _get_feed_source_or_404(deps, feed_source_id)
    await _check_access(deps, source["company_id"])
    await _check_personal_feed_access(
        deps,
        source["company_id"],
        source.get("importer_slug") or "",
    )

    last_sync_at = source.get("last_sync_at")
    if last_sync_at is not None and last_sync_at + _MANUAL_SYNC_COOLDOWN > datetime.now(UTC):
        minutes = int(_MANUAL_SYNC_COOLDOWN.total_seconds() // 60)
        raise FeedSyncTooSoon(f"синхронизация была меньше {minutes} мин назад")

    # Не держим HTTP-запрос на сетевом обходе/скачивании фида. Намерение
    # сохраняется в БД и подхватывается планировщиком, в том числе после рестарта.
    queued = await feed_repo.request_sync_now(deps.pool, feed_source_id)
    if queued is None:
        raise FeedSourceNotFound()
    return queued


# --- Правила источника (NEC-547) -------------------------------------------


# --- Проба ссылки (NEC-545) -------------------------------------------------

# Сколько ждём пробу. Отдельно от `feed_fetch_timeout_s` (две минуты): там за
# ответом никто не сидит, а здесь сидит человек, нажавший «Проверить ссылку».
# Фид, не отдавшийся за полминуты, по кнопке проверить всё равно нельзя —
# честнее сказать «сейчас не открылось», чем держать вкладку.
_PROBE_TIMEOUT_S = 30


async def probe_feed_url(
    deps: Deps, *, company_id: int, url: str, format_only: bool = False
) -> dict:
    """Что мы прочитаем по этой ссылке — до того, как источник создан.

    Ничего не пишет. Смысл ровно в этом: сегодня единственный способ узнать,
    что внутри фида, — завести источник и дождаться прогона, и компания 41,
    так и не поняв, работает ли общий фид, завела девять источников по одному
    на категорию. Каждый с `delete_missing`, каждый удаляющий чужие товары.

    Тупики возвращаются ответом, а не исключением. Пробу нажимают ради ответа,
    и «400 Bad Request» на ней означал бы отказ разговаривать ровно там, где
    человек и пришёл спросить.

    `format_only` — первый из двух шагов: только «что это за формат», по первым
    килобайтам. Полный ответ качает фид целиком и разбирает его, до полуминуты,
    и всё это время на экране ничего. Незнакомый формат до второго шага не
    доходит вовсе.
    """
    cleaned = (url or "").strip()
    if not cleaned:
        raise BadFeedUrl("вставьте ссылку на выгрузку")
    stage = feed_probe.STAGE_FORMAT if format_only else feed_probe.STAGE_FULL

    # Проба ходит по сети от нашего имени: без проверки компании это открытая
    # качалка, которой можно скачать что угодно чужими руками.
    await _check_access(deps, company_id)

    if feed_url.detect_importer_slug(cleaned) == feed_url.APPHOME_COMMERCE_ML_SLUG:
        # Папка Диска — это не файл, и качалки под неё у пробы нет. Молчаливая
        # ошибка скачивания сказала бы «ссылка не открылась» про ссылку,
        # которая открывается прекрасно.
        return _probed(
            cleaned,
            feed_probe.answer(
                feed_probe.DRIVE_FOLDER,
                stage=stage,
                message=(
                    "Это папка Google Диска. Такие выгрузки подключает поддержка: "
                    "напишите нам, и мы всё настроим."
                ),
            ),
        )

    try:
        slug = await _resolve_feed_slug(deps, company_id, cleaned, None)
    except BadFeedUrl as exc:
        # В ссылке не хватает обязательного параметра. До сети не дошли, и это
        # тот самый ответ, ради которого пробу и нажимают.
        return _probed(
            cleaned,
            feed_probe.answer(feed_probe.BAD_URL, message=str(exc), stage=stage),
        )

    known = _known_by_address(deps, cleaned, slug)
    if known is not None:
        return _probed(cleaned, known)

    try:
        cookie = await _session_cookie(deps, cleaned)
    except transistor_auth.TransistorAuthRetriable as exc:
        return _probed(
            cleaned,
            feed_probe.answer(feed_probe.FETCH_RETRY, message=str(exc), stage=stage),
        )
    except transistor_auth.TransistorAuthFailed as exc:
        # Не «фид вернул 403»: беда в нашей настройке или в пароле, и человеку
        # надо сказать именно это — со своей ссылкой он ничего не сделает.
        return _probed(
            cleaned,
            feed_probe.answer(feed_probe.FETCH_FAILED, message=str(exc), stage=stage),
        )

    answer = await feed_probe.probe(
        cleaned,
        slug=slug,
        dest_dir=deps.upload_dir,
        max_mb=deps.feed_max_mb,
        timeout_s=_PROBE_TIMEOUT_S,
        format_only=format_only,
        cookie=cookie,
    )
    return _probed(cleaned, answer)


def _known_by_address(deps: Deps, url: str, slug: str) -> dict | None:
    """Ответ пробы, если формат виден по самому адресу.

    Выгрузка Transistor опознаётся по хосту, и открывать её ради этого не
    нужно: замерено на живой ссылке — даже первые байты сервер отдаёт 11–21
    секунду, потому что собирает файл на 112 МБ. Человек всё это ждёт, чтобы
    просто сохранить источник, а на проде запрос вдобавок упирался в таймаут
    шлюза и возвращался 504, который экран показать не может.

    Товары считаются при первой синхронизации — там на это есть время и своя
    очередь. Про это сказано вслух: молчание про числа читается как
    «товаров нет».

    `None` — адрес ничего не говорит, и надо смотреть внутрь, как раньше.
    Узнавание по хосту остаётся исключением для одного поставщика: у прочих
    ссылка одного магазина не отличается от ссылки другого.
    """
    if feed_url.detect_importer_slug(url) != feed_url.TRANSISTOR_SLUG:
        return None
    if slug != feed_url.TRANSISTOR_SLUG:
        # Слаг переопределили руками — значит и разбирать просили не этим
        # парсером, и наше знание про хост тут ни при чём.
        return None

    if transistor_auth.needs_session(url) and not (
        deps.transistor_login.strip() and deps.transistor_password.strip()
    ):
        # Про отсутствующий пароль честнее сказать сейчас: проверка бесплатная,
        # а иначе беда всплывёт через сутки первой неудачной синхронизацией.
        return feed_probe.answer(
            feed_probe.FETCH_FAILED,
            stage=feed_probe.STAGE_FORMAT,
            message=(
                "не настроены учётные данные Transistor "
                "(secrets/transistor_login.txt, secrets/transistor_password.txt)"
            ),
        )

    found = feed_sniff.TRANSISTOR
    return feed_probe.answer(
        None,
        found=found,
        slug=slug,
        stage=feed_probe.STAGE_FORMAT,
        message=(
            "Товары посчитаем при первой синхронизации: "
            "выгрузка большая, и качать её ради проверки ссылки незачем"
        ),
    )


async def _session_cookie(deps: Deps, url: str, *, refresh: bool = False) -> str | None:
    """Куки для выгрузок, закрытых авторизацией. Для чужих ссылок — None.

    Решение принимается по хосту (`transistor_auth.needs_session`), поэтому
    ненастроенный дилерский логин остаётся бедой одного поставщика: чужую
    ссылку он не трогает.
    """
    return await transistor_auth.cookie_for_url(
        deps.redis,
        url,
        login=deps.transistor_login,
        password=deps.transistor_password,
        refresh=refresh,
    )


def _probed(url: str, answer: dict) -> dict:
    """Ссылка возвращается вместе с ответом.

    Ответ приходит асинхронно, а на экране к этому времени может стоять уже
    другая ссылка: без эха проба ответила бы про не ту, и человек прочитал бы
    числа чужого магазина как свои.
    """
    return {**answer, "url": url}


def _rule_suggestions(path, slug: str, current) -> tuple[list, list, list]:
    """Всё, что считается по файлу, — одним куском для `asyncio.to_thread`.

    Два разных вопроса, и оба про цену.

    У Tilda правило цену ДОБАВЛЯЕТ: её нет в поле, но она есть в тексте, и мы
    примеряем шаблоны, пока какой-нибудь не начнёт находить.

    У 1С цена есть у всех, вопрос лишь в том, ЧЬЯ она: типов цен в выгрузке
    несколько, и выбрать надо из объявленных самим магазином. Угадывать тут
    нечего, ид типа это GUID — показываем список.

    Ещё два выбора 1С, и мера у них своя: не «сколько цен добавится», а сколько
    остатка лежит на складе и у скольких товаров заполнено поле артикула. Оба —
    варианты, а не готовые правила: складов магазин держит сколько угодно, и
    собрать их в список может только экран.
    """
    found = rule_preview.suggest_price_rules(path, slug)
    found += rule_preview.suggest_price_types(path, slug)
    # Уже включённое правило предлагать не надо: кнопка «включить» под ним
    # ничего не меняет, а список выглядит так, будто выбор ещё не сделан.
    # Проверяем слиянием, а не по имени: правило «ничего не добавляет к
    # текущему набору» и есть определение уже включённого.
    base = dict(current or {})
    found = [item for item in found if {**base, **item["rules"]} != base]

    warehouses = rule_preview.suggest_warehouses(path, slug)
    sku_fields = rule_preview.suggest_sku_fields(path, slug)

    numbers = rule_preview.preview_many(
        path, slug, current=current, candidates=[item["rules"] for item in found]
    )
    suggestions = [
        {
            **counted,
            "rules": item["rules"],
            # Название типа цены, как его назвал сам магазин, и сколько товаров
            # его вообще несут. Тип, объявленный в справочнике и пустой у
            # товаров, встречается постоянно, и выбрав его вслепую, админ
            # обнулил бы каталог.
            "name": item.get("name"),
            "covers": item.get("covers"),
        }
        for item, counted in zip(found, numbers, strict=True)
        if counted is not None
    ]
    return suggestions, warehouses, sku_fields


async def suggest_feed_rules(deps: Deps, feed_source_id: uuid.UUID) -> dict:
    """Что предложить этому источнику, посчитанное на его последнем фиде.

    Система не понимает, где у магазина лежит цена, и делать вид, что понимает,
    нельзя: молча взять не то число хуже, чем не взять никакого. Поэтому ответ —
    измерение, а не догадка: «шаблон „от N ₽“ в описании добавит 123 цены, вот
    примеры», а решает человек.

    Ничего не меняется. Предпросмотр с последствиями не нажимают.
    """
    source = await _get_feed_source_or_404(deps, feed_source_id)
    answer = {
        "feed_source_id": feed_source_id,
        "current_rules": source.get("rules") or {},
        "suggestions": [],
        # Склады и поля артикула лежат отдельно от подсказок по цене, и это не
        # аккуратность, а честность меры: правило склада цену не меняет, и
        # пройдя через `preview_rules`, оно показало бы «изменится у 0» —
        # то есть убедило бы админа, что не работает.
        "warehouses": [],
        "sku_fields": [],
        "reason": None,
    }

    path = await _last_feed_file(deps, source)
    if path is None:
        # Синхронизации ещё не было или файл не сохранился. Честный отказ
        # лучше подсказки, выданной ни на чём: по ней человек нажмёт «да».
        answer["reason"] = "no_feed"
        return answer

    slug = source.get("importer_slug") or ""
    current = source.get("rules") or None
    try:
        # Разбор фида — это CPU и десятки мегабайт XML, а мы в обработчике
        # HTTP. Без отдельного потока процесс API на всё это время не отвечает
        # никому: у выгрузки 1С с восемью типами цен счёт идёт на десятки
        # полных разборов.
        suggestions, warehouses, sku_fields = await asyncio.to_thread(
            _rule_suggestions, path, slug, current
        )
    except ImportValidationError:
        # Фид не разбирается вовсе — это другой разговор (формат), и правило
        # его не чинит. Молчим, а не выдумываем.
        answer["reason"] = "unreadable"
        return answer

    answer["warehouses"] = warehouses
    answer["sku_fields"] = sku_fields
    answer["suggestions"] = suggestions
    if not suggestions and not answer["warehouses"] and not answer["sku_fields"]:
        answer["reason"] = "nothing_to_offer"
    return answer


async def _last_feed_file(deps: Deps, source: dict):
    """Файл последней задачи источника, если он ещё на диске.

    Исходные файлы импорта не удаляются (нужны для аудита, см.
    `services/cleanup.py`), поэтому обычно он есть. Но полагаться на это без
    проверки нельзя: том могли пересоздать.
    """
    job_id = source.get("last_job_id")
    if not job_id:
        return None
    job = await job_repo.get_job(deps.pool, job_id)
    if not job or not job.get("file_path"):
        return None
    path = resolve_project_path(job["file_path"])
    return path if path.exists() else None


# --- Маппинг категорий поставщика на категории каталога --------------------


async def list_category_mappings(
    deps: Deps,
    company_id: int,
    *,
    unmapped: bool | None,
    limit: int,
    offset: int,
) -> list[dict]:
    await _check_access(deps, company_id)
    return await category_mapping_repo.list_mappings(
        deps.pool,
        company_id,
        unmapped=unmapped,
        limit=limit,
        offset=offset,
    )


async def upsert_category_mapping(
    deps: Deps,
    company_id: int,
    *,
    source_path: str,
    target_category_id: int | None,
) -> dict:
    await _check_access(deps, company_id)
    # Импортёр не владеет деревом категорий — target_category_id не валидируем
    # (это делает api-server до проксирования).
    return await category_mapping_repo.set_target(
        deps.pool,
        company_id,
        source_path_raw=source_path,
        source_path_norm=normalize_path(source_path),
        target_category_id=target_category_id,
    )


async def upsert_category_mappings_batch(
    deps: Deps,
    company_id: int,
    *,
    source_paths: list[str],
    target_category_id: int | None,
) -> list[dict]:
    await _check_access(deps, company_id)
    return await category_mapping_repo.set_targets_batch(
        deps.pool,
        company_id,
        [(path, normalize_path(path)) for path in source_paths],
        target_category_id=target_category_id,
    )


async def delete_category_mapping(deps: Deps, company_id: int, mapping_id: int) -> dict:
    await _check_access(deps, company_id)
    # Scoped по company_id: по чужому id ничего не удалит → 404.
    deleted = await category_mapping_repo.delete_mapping(deps.pool, company_id, mapping_id)
    if deleted is None:
        raise CategoryMappingNotFound()
    return deleted


async def retarget_category_mappings(
    deps: Deps,
    *,
    from_category_id: int,
    to_category_id: int,
    mapping_ids: list[int] | None = None,
) -> list[int]:
    # Глобальная системная операция (слияние категорий) — без company access check.
    return await category_mapping_repo.retarget(
        deps.pool,
        from_category_id,
        to_category_id,
        mapping_ids,
    )
