import logging
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, Response, UploadFile

from catalog_importer.api.schemas import (
    CancelImagesResponse,
    CancelJobResponse,
    CatalogExportRequest,
    CategoryMappingBatchRequest,
    CategoryMappingListResponse,
    CategoryMappingResponse,
    CategoryMappingUpsertRequest,
    CategoryRetargetBackRequest,
    CategoryRetargetRequest,
    CategoryRetargetResponse,
    CompaniesWithImportersResponse,
    CompanyImportersResponse,
    FeedProbeRequest,
    FeedProbeResponse,
    FeedSourceCreate,
    FeedSourceListResponse,
    FeedSourceResponse,
    FeedSourceUpdate,
    ImportersResponse,
    JobAcceptedResponse,
    JobDeleteResponse,
    JobStatusResponse,
    RuleSuggestionsResponse,
    SetCompanyCustomImporterRequest,
)
from catalog_importer.config import get_settings
from catalog_importer.importers.registry import UnknownImporterError
from catalog_importer.importers.source_rules import SourceRuleError
from catalog_importer.services import catalog_export, intake
from catalog_importer.workers.errors import BusinessError, RetriableError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/import", tags=["import"])


def _client_ip(request: Request) -> str | None:
    """IP инициатора запроса для аудита. За обратным прокси берём первый хоп
    из X-Forwarded-For, иначе — адрес TCP-соединения."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip() or None
    return request.client.host if request.client else None


def _deps(request: Request) -> intake.Deps:
    settings = get_settings()
    upload_dir = getattr(
        settings,
        "upload_dir_path",
        Path(settings.upload_dir).resolve(),
    )
    return intake.Deps(
        pool=request.app.state.db_pool,
        redis=request.app.state.redis,
        api_client=request.app.state.api_client,
        upload_dir=upload_dir,
        max_upload_mb=settings.max_upload_mb,
        feed_max_mb=getattr(settings, "feed_max_mb", 256),
        stream_name=settings.import_stream_name,
        image_stream_name=settings.image_stream_name,
        feed_fetch_timeout_s=getattr(settings, "feed_fetch_timeout_s", 120),
        google_drive_client=getattr(request.app.state, "google_drive_client", None),
        google_drive_limits=getattr(settings, "google_drive_limits", None),
        transistor_login=getattr(settings, "resolved_transistor_login", ""),
        transistor_password=getattr(settings, "resolved_transistor_password", ""),
    )


def _http_exception(exc: Exception) -> HTTPException:
    mapping = {
        # Причину отказа придумывает `_validate_upload` и придумывает её для
        # экрана: «формат «mtmltd» принимает только .txt» человеку говорит, что
        # делать, а «unsupported file» — что он неправ.
        intake.BadFile: (400, str(exc) or "unsupported file"),
        intake.FileTooLargeError: (413, "file too large"),
        intake.CompanyDenied: (403, str(exc) or "company access denied"),
        intake.ApiServerDown: (502, str(exc) or "api-server unavailable"),
        intake.JobNotFound: (404, "job not found"),
        intake.ValidateNotDone: (409, "validate not finished"),
        intake.AlreadyApplied: (409, "already applied"),
        intake.FileExpired: (410, "file expired"),
        intake.EnqueueFailed: (500, "enqueue failed"),
        intake.JobNotQueued: (409, "only queued jobs can be deleted"),
        intake.JobNotFailed: (409, "only failed jobs can be archived"),
        intake.CancelNotAllowed: (
            409,
            str(exc) or "cancel is not allowed for this job",
        ),
        intake.ImageCancelNotAllowed: (
            409,
            str(exc) or "image cancellation is not allowed for this job",
        ),
        intake.ImporterNotFound: (404, str(exc) or "importer not found"),
        intake.DefaultImporterNotCustom: (
            400,
            str(exc) or "default importer cannot be assigned as custom",
        ),
        intake.FeedSourceNotFound: (404, "feed source not found"),
        intake.BadFeedUrl: (400, str(exc) or "unsupported feed url"),
        intake.FeedAlreadyExists: (409, str(exc) or "feed already exists"),
        intake.FeedSyncTooSoon: (429, str(exc) or "feed synced too recently"),
        intake.CategoryMappingNotFound: (404, "category mapping not found"),
        intake.RerunNotAllowed: (409, str(exc) or "rerun is not allowed for this job"),
        # Слаг из настроек источника: опечатка — это неверное поле, а не
        # пропавший объект, поэтому 400, а не 404.
        UnknownImporterError: (400, str(exc) or "unknown importer"),
        SourceRuleError: (400, str(exc) or "invalid source rule"),
    }
    status_code, detail = mapping.get(type(exc), (500, None))
    if status_code == 500 and detail is None:
        logger.exception("unhandled error in import route: %s", exc)
        detail = f"{type(exc).__name__}: {exc}"
    return HTTPException(status_code=status_code, detail=detail)


@router.post("/validate", status_code=202, response_model=JobAcceptedResponse)
async def validate_import(
    request: Request,
    company_id: int = Form(...),
    file: UploadFile = File(...),
    importer_slug: str | None = Form(default=None),
) -> dict:
    try:
        return await intake.start_validate(
            _deps(request),
            company_id=company_id,
            upload=file,
            requested_slug=importer_slug,
            request_ip=_client_ip(request),
        )
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.post("/apply", status_code=202, response_model=JobAcceptedResponse)
async def apply_import(
    request: Request,
    company_id: int | None = Form(default=None),
    job_id: UUID | None = Form(default=None),
    file: UploadFile | None = File(default=None),
    importer_slug: str | None = Form(default=None),
    delete_missing: bool = Form(default=True),
) -> dict:
    if job_id is not None and file is not None:
        raise HTTPException(400, "pass either job_id or file, not both")
    if job_id is None:
        raise HTTPException(400, "apply requires a validated job_id")
    if file is not None:
        raise HTTPException(400, "pass job_id without file")

    deps = _deps(request)
    try:
        return await intake.start_apply_by_job(
            deps,
            job_id=job_id,
            delete_missing=delete_missing,
            request_ip=_client_ip(request),
        )
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.get("/status/{job_id}", response_model=JobStatusResponse)
async def get_status(request: Request, job_id: UUID) -> dict:
    payload = await intake.get_status(_deps(request), job_id)
    if payload is None:
        raise HTTPException(404, "job not found")
    return payload


@router.get("/importers", response_model=ImportersResponse)
async def list_importers() -> dict:
    """Реестр парсеров. Читается из памяти процесса, в БД ходить не за чем."""
    return intake.list_available_importers()


@router.get(
    "/admin/importers/companies",
    response_model=CompaniesWithImportersResponse,
)
async def list_companies_with_importers(request: Request) -> dict:
    """Компании со своим парсером — обратный запрос к остальным ручкам раздела.

    Стоит до `/companies/{company_id}/importers` по смыслу, а не по разбору
    путей: под `/admin/...` динамический сегмент не подставится, там префикс
    фиксированный.
    """
    return await intake.list_companies_with_importers(_deps(request))


@router.post("/companies/{company_id}/export")
async def export_company_catalog(
    request: Request, company_id: int, body: CatalogExportRequest
) -> Response:
    """Каталог компании файлом официального шаблона (.xlsx).

    Товары берутся у api-server постранично, названия папок — из
    сопоставлений. Права проверяет api-server, этот сервис наружу не смотрит.
    """
    try:
        result = await catalog_export.export_catalog(
            request.app.state.db_pool,
            request.app.state.api_client,
            company_id,
            category_ids=body.category_ids,
            include_uncategorized=body.include_uncategorized,
        )
    except catalog_export.ExportTooLarge as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except (RetriableError, BusinessError) as exc:
        logger.error("выгрузка каталога компании %s не собрана: %s", company_id, exc)
        raise HTTPException(status_code=502, detail="api-server unavailable") from exc
    return Response(
        content=result.content,
        media_type=catalog_export.XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{result.filename}"',
            "X-Export-Products": str(result.products),
            "X-Export-Skipped": str(result.skipped),
        },
    )


@router.get(
    "/companies/{company_id}/importers",
    response_model=CompanyImportersResponse,
)
async def list_company_importers(request: Request, company_id: int) -> dict:
    return await intake.list_company_importers(_deps(request), company_id)


@router.put(
    "/admin/companies/{company_id}/custom-importer",
    response_model=CompanyImportersResponse,
)
async def set_company_custom_importer(
    request: Request,
    company_id: int,
    payload: SetCompanyCustomImporterRequest,
) -> dict:
    try:
        return await intake.set_company_custom_importer(
            _deps(request),
            company_id=company_id,
            importer_slug=payload.importer_slug,
        )
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.delete(
    "/admin/companies/{company_id}/custom-importer",
    response_model=CompanyImportersResponse,
)
async def delete_company_custom_importer(request: Request, company_id: int) -> dict:
    try:
        return await intake.delete_company_custom_importer(_deps(request), company_id)
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.put(
    "/admin/companies/{company_id}/importers/{importer_slug}/access",
    response_model=CompanyImportersResponse,
)
async def grant_company_importer_access(
    request: Request,
    company_id: int,
    importer_slug: str,
) -> dict:
    try:
        return await intake.grant_company_importer_access(
            _deps(request),
            company_id=company_id,
            importer_slug=importer_slug,
        )
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.delete(
    "/admin/companies/{company_id}/importers/{importer_slug}/access",
    response_model=CompanyImportersResponse,
)
async def revoke_company_importer_access(
    request: Request,
    company_id: int,
    importer_slug: str,
) -> dict:
    try:
        return await intake.revoke_company_importer_access(
            _deps(request),
            company_id=company_id,
            importer_slug=importer_slug,
        )
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.get("/uploads/active", response_model=list[JobStatusResponse])
async def list_active_uploads(
    request: Request,
    company_id: int | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    return await intake.list_active_uploads(
        _deps(request),
        company_id=company_id,
        limit=limit,
        offset=offset,
    )


@router.get("/uploads/completed", response_model=list[JobStatusResponse])
async def list_completed_uploads(
    request: Request,
    company_id: int | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[dict]:
    return await intake.list_completed_uploads(
        _deps(request),
        company_id=company_id,
        limit=limit,
        offset=offset,
    )


@router.post("/uploads/{job_id}/archive", response_model=JobStatusResponse)
async def archive_failed_upload(request: Request, job_id: UUID) -> dict:
    try:
        return await intake.archive_failed_upload(_deps(request), job_id)
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.delete("/jobs/{job_id}", response_model=JobDeleteResponse)
async def delete_job(request: Request, job_id: UUID) -> dict:
    try:
        return await intake.delete_queued_job(_deps(request), job_id)
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.post("/jobs/{job_id}/rerun", status_code=202, response_model=JobAcceptedResponse)
async def rerun_job(request: Request, job_id: UUID) -> dict:
    """Повторный запуск xlsx-импорта из завершённой джобы без повторной загрузки
    файла: создаёт новую validate-джобу с тем же файлом/параметрами. 410, если
    файл уже вычищен ретеншном; 409 для фид-джоб (те ресинкаются планировщиком)."""
    try:
        return await intake.rerun_job(
            _deps(request),
            job_id,
            request_ip=_client_ip(request),
        )
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.post("/jobs/{job_id}/cancel", response_model=CancelJobResponse)
async def cancel_job(request: Request, job_id: UUID) -> dict:
    try:
        return await intake.cancel_job(_deps(request), job_id)
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.post("/jobs/{job_id}/cancel-images", response_model=CancelImagesResponse)
async def cancel_job_images(request: Request, job_id: UUID) -> dict:
    try:
        return await intake.cancel_job_images(_deps(request), job_id)
    except Exception as exc:
        raise _http_exception(exc) from exc


# --- Источники фидов (автосинк по URL) -------------------------------------


@router.get(
    "/companies/{company_id}/feeds",
    response_model=FeedSourceListResponse,
)
async def list_feed_sources(request: Request, company_id: int) -> dict:
    try:
        feeds = await intake.list_feed_sources(_deps(request), company_id)
        return {"company_id": company_id, "feeds": feeds}
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.post(
    "/companies/{company_id}/feeds",
    status_code=201,
    response_model=FeedSourceResponse,
)
async def create_feed_source(
    request: Request,
    company_id: int,
    payload: FeedSourceCreate,
) -> dict:
    try:
        return await intake.create_feed_source(
            _deps(request),
            company_id=company_id,
            url=str(payload.url),
            interval_hours=payload.interval_hours,
            importer_slug=payload.importer_slug,
            delete_missing=payload.delete_missing,
            enabled=payload.enabled,
            title=payload.title,
        )
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.post(
    "/companies/{company_id}/feeds/probe",
    response_model=FeedProbeResponse,
)
async def probe_feed_url(
    request: Request,
    company_id: int,
    payload: FeedProbeRequest,
) -> dict:
    """Что мы прочитаем по этой ссылке. Ничего не записывает.

    Единственная ручка раздела без последствий, и это её главное свойство:
    экран зовёт её ДО создания источника, а значит имеет право звать сколько
    угодно раз. Сегодня узнать то же самое можно только создав источник и
    дождавшись прогона — так и появились девять фидов на один магазин.
    """
    try:
        return await intake.probe_feed_url(
            _deps(request),
            company_id=company_id,
            url=str(payload.url),
            format_only=payload.format_only,
        )
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.patch("/feeds/{feed_source_id}", response_model=FeedSourceResponse)
async def update_feed_source(
    request: Request,
    feed_source_id: UUID,
    payload: FeedSourceUpdate,
) -> dict:
    fields = payload.model_dump(exclude_unset=True)
    if "url" in fields and fields["url"] is not None:
        fields["url"] = str(fields["url"])
    try:
        return await intake.update_feed_source(_deps(request), feed_source_id, **fields)
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.delete("/feeds/{feed_source_id}", status_code=204)
async def delete_feed_source(request: Request, feed_source_id: UUID) -> None:
    try:
        await intake.delete_feed_source(_deps(request), feed_source_id)
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.get(
    "/feeds/{feed_source_id}/rule-suggestions",
    response_model=RuleSuggestionsResponse,
)
async def suggest_feed_rules(request: Request, feed_source_id: UUID) -> dict:
    """Что предложить источнику, посчитанное на его последнем скачанном фиде.

    Ничего не меняет: экран выбора правила стоит на этой ручке, а предпросмотр
    с последствиями не нажимают.
    """
    try:
        return await intake.suggest_feed_rules(_deps(request), feed_source_id)
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.post("/feeds/{feed_source_id}/sync", response_model=FeedSourceResponse)
async def sync_feed_now(request: Request, feed_source_id: UUID) -> dict:
    try:
        return await intake.sync_feed_now(_deps(request), feed_source_id)
    except Exception as exc:
        raise _http_exception(exc) from exc


# --- Маппинг категорий поставщика на категории каталога --------------------


@router.get(
    "/companies/{company_id}/category-mappings",
    response_model=CategoryMappingListResponse,
)
async def list_category_mappings(
    request: Request,
    company_id: int,
    unmapped: bool | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    try:
        mappings = await intake.list_category_mappings(
            _deps(request),
            company_id,
            unmapped=unmapped,
            limit=limit,
            offset=offset,
        )
        return {"company_id": company_id, "mappings": mappings}
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.post(
    "/companies/{company_id}/category-mappings",
    response_model=CategoryMappingResponse,
)
async def upsert_category_mapping(
    request: Request,
    company_id: int,
    payload: CategoryMappingUpsertRequest,
) -> dict:
    try:
        return await intake.upsert_category_mapping(
            _deps(request),
            company_id,
            source_path=payload.source_path,
            target_category_id=payload.target_category_id,
        )
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.post(
    "/companies/{company_id}/category-mappings/batch",
    response_model=CategoryMappingListResponse,
)
async def upsert_category_mappings_batch(
    request: Request,
    company_id: int,
    payload: CategoryMappingBatchRequest,
) -> dict:
    try:
        mappings = await intake.upsert_category_mappings_batch(
            _deps(request),
            company_id,
            source_paths=payload.source_paths,
            target_category_id=payload.target_category_id,
        )
        return {"company_id": company_id, "mappings": mappings}
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.delete(
    "/companies/{company_id}/category-mappings/{mapping_id}",
    response_model=CategoryMappingResponse,
)
async def delete_category_mapping(
    request: Request,
    company_id: int,
    mapping_id: int,
) -> dict:
    try:
        return await intake.delete_category_mapping(_deps(request), company_id, mapping_id)
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.post("/companies/{company_id}/feeds/suspend")
async def suspend_company_feeds(request: Request, company_id: int) -> dict:
    """Аккаунт компании удалён — её фиды останавливаются, но не удаляются."""
    try:
        return await intake.suspend_company_feeds(_deps(request), company_id)
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.delete("/companies/{company_id}/feeds")
async def purge_company_feeds(request: Request, company_id: int) -> dict:
    """Аккаунт удалён окончательно — фиды и сопоставление папок сносятся."""
    try:
        return await intake.purge_company_feeds(_deps(request), company_id)
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.post("/companies/{company_id}/feeds/resume")
async def resume_company_feeds(request: Request, company_id: int) -> dict:
    """Аккаунт восстановлен — фиды возвращаются в то состояние, что было."""
    try:
        return await intake.resume_company_feeds(_deps(request), company_id)
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.post("/category-mappings/retarget", response_model=CategoryRetargetResponse)
async def retarget_category_mappings(
    request: Request,
    payload: CategoryRetargetRequest,
) -> dict:
    try:
        mapping_ids = await intake.retarget_category_mappings(
            _deps(request),
            from_category_id=payload.from_category_id,
            to_category_id=payload.to_category_id,
        )
        return {"retargeted": len(mapping_ids), "mapping_ids": mapping_ids}
    except Exception as exc:
        raise _http_exception(exc) from exc


@router.post("/category-mappings/retarget-back", response_model=CategoryRetargetResponse)
async def retarget_category_mappings_back(
    request: Request,
    payload: CategoryRetargetBackRequest,
) -> dict:
    """Откат слияния: вернуть перечисленные папки с цели на источник.

    Свой адрес, а не флаг в `retarget`: см. `CategoryRetargetBackRequest`.
    """
    try:
        mapping_ids = await intake.retarget_category_mappings(
            _deps(request),
            from_category_id=payload.from_category_id,
            to_category_id=payload.to_category_id,
            mapping_ids=payload.mapping_ids,
        )
        return {"retargeted": len(mapping_ids), "mapping_ids": mapping_ids}
    except Exception as exc:
        raise _http_exception(exc) from exc
