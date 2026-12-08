"""
Роутер для управления импортом товаров.

Проксирует запросы в syncdb-сервис с X-Admin-Token.
Доступ: только company и admin.
"""

from contextlib import asynccontextmanager
from typing import Annotated

import asyncpg
import httpx
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, Field, model_validator

from app.config import settings
from app.database import get_db_pool
from app.models.catalog_export import ExportOverviewResponse, ExportScope
from app.redis import SafeRedis, get_redis
from app.repositories.catalog_export import CatalogExportRepository
from app.repositories.categories import CategoryRepository
from app.repositories.category_placement import CategoryPlacementRepository
from app.repositories.companies import CompanyRepository
from app.repositories.products import ProductRepository
from app.services.catalog_export import CatalogExportService
from app.services.category_placement import CategoryPlacementService
from app.services.companies import CompanyService
from app.services.import_categories import ImportCategoryService
from app.utils import security
from app.utils.admin_auth import AdminUserDep
from app.utils.category_paths import category_paths
from app.utils.logging import get_logger

router = APIRouter(prefix="/import", tags=["Import"])
logger = get_logger("routers.imports")
_syncdb_client: httpx.AsyncClient | None = None


# ---------------------------------------------------------------------------
# Dependencies
# ---------------------------------------------------------------------------


def get_company_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> CompanyRepository:
    return CompanyRepository(pool)


def get_company_service(
    repo: CompanyRepository = Depends(get_company_repository),
) -> CompanyService:
    return CompanyService(repo)


CompanyServiceDep = Annotated[CompanyService, Depends(get_company_service)]


def get_category_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> CategoryRepository:
    return CategoryRepository(pool)


CategoryRepositoryDep = Annotated[CategoryRepository, Depends(get_category_repository)]


def get_import_category_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> ImportCategoryService:
    return ImportCategoryService(ProductRepository(pool), pool)


ImportCategoryServiceDep = Annotated[ImportCategoryService, Depends(get_import_category_service)]


def get_category_placement_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
    redis: SafeRedis = Depends(get_redis),
) -> CategoryPlacementService:
    return CategoryPlacementService(CategoryPlacementRepository(pool), CategoryRepository(pool), redis, pool)


CategoryPlacementServiceDep = Annotated[CategoryPlacementService, Depends(get_category_placement_service)]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _syncdb_headers() -> dict:
    return {"X-Admin-Token": settings.ADMIN_TOKEN}


@asynccontextmanager
async def _syncdb_client_context():
    global _syncdb_client

    if not isinstance(httpx.AsyncClient, type):
        async with httpx.AsyncClient() as client:
            yield client
        return

    if _syncdb_client is None or _syncdb_client.is_closed:
        _syncdb_client = httpx.AsyncClient()

    yield _syncdb_client


async def close_syncdb_client() -> None:
    global _syncdb_client

    if _syncdb_client is not None:
        await _syncdb_client.aclose()
        _syncdb_client = None


def _require_company_or_admin(current_user: dict) -> dict:
    """Разрешает доступ только company и admin. Остальные получают 403."""
    if current_user.get("user_type") not in ("company", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Недостаточно прав. Требуется роль company или admin.",
        )
    return current_user


async def _assert_job_access(
    *,
    user: dict,
    company_service: CompanyService,
    job: dict,
) -> None:
    if user["user_type"] != "company":
        return
    company_id = await _company_id_for_user(user, company_service)
    if job.get("company_id") is not None and job["company_id"] != company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No access to this job.",
        )


async def _fetch_job_status(client: httpx.AsyncClient, job_id: str) -> dict:
    resp = await client.get(
        f"{settings.SYNCDB_URL}/import/status/{job_id}",
        headers=_syncdb_headers(),
        timeout=30.0,
    )
    return _parse_syncdb_response(resp)


async def _scoped_company_id(
    user: dict,
    company_service: CompanyService,
    company_id: int | None,
) -> int | None:
    if user["user_type"] == "company":
        return await _company_id_for_user(user, company_service)
    return company_id


async def _company_id_for_user(user: dict, company_service: CompanyService) -> int:
    if user.get("company_id") is not None:
        return int(user["company_id"])
    return await company_service.get_company_id_by_user_id(user["id"])


async def _resolve_company_id(
    user: dict,
    company_service: CompanyService,
    form_company_id: int | None,
) -> int:
    """
    Определяет company_id:
    - admin → обязателен в теле запроса
    - company → запрашивается из БД по user_id
    """
    if user["user_type"] == "admin":
        if form_company_id is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Администратор должен передать company_id.",
            )
        return form_company_id

    return await _company_id_for_user(user, company_service)


async def _resolve_validate_company_id(
    user: dict,
    company_service: CompanyService,
    form_company_id: int | None,
) -> int:
    if form_company_id is not None:
        security.check_admin(user, "валидировать импорт для выбранной компании")
        return form_company_id

    if user["user_type"] != "company":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Только компании могут валидировать импорт без company_id.",
        )

    return await _company_id_for_user(user, company_service)


def _raise_syncdb_error(resp: httpx.Response, importer_slug: str | None = None):
    logger.error("syncdb вернул ошибку %d: %s", resp.status_code, resp.text[:500])
    if importer_slug:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                f"Ошибка импортера '{importer_slug}'. "
                "Сервис импорта не смог обработать файл этим импортером."
            ),
        )
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail="Ошибка сервиса импорта.",
    )


def _parse_syncdb_response(
    resp: httpx.Response,
    importer_slug: str | None = None,
) -> dict:
    """Безопасно парсит JSON-ответ от syncdb. Кидает 502 если тело пустое или не JSON."""
    if resp.status_code >= 500:
        _raise_syncdb_error(resp, importer_slug=importer_slug)

    if resp.status_code >= 400:
        # Прокидываем ошибки 4xx от syncdb как есть
        try:
            body = resp.json()
            detail = (
                body.get("detail", resp.text[:500]) if isinstance(body, dict) else resp.text[:500]
            )
        except Exception:
            detail = resp.text[:500]
        if not isinstance(detail, (str, int, float, bool, list, dict, type(None))):
            detail = str(detail)
        raise HTTPException(status_code=resp.status_code, detail=detail)

    try:
        return resp.json()
    except Exception:
        logger.error(
            "syncdb вернул не-JSON ответ (status=%d, content-type=%s): %s",
            resp.status_code,
            resp.headers.get("content-type", "unknown"),
            resp.text[:500],
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Сервис импорта вернул некорректный ответ.",
        )


async def _assign_after_save(
    service: ImportCategoryService,
    company_id: int,
    rows: list[dict],
    category_id: int | None,
) -> None:
    """Поставить/снять категорию товарам сохранённых папок.

    Зовётся только после ответа catalog-importer 2xx: не сохранил — товары не
    трогаем. Упало здесь — сопоставление уже сохранено, повтор того же запроса
    идемпотентен, а ближайший импорт тоже разложит товары по очереди.
    """
    norms = [row["source_path_norm"] for row in rows if row.get("source_path_norm")]
    if rows and not norms:
        # Сохранённые строки без ключа папки — нарушение контракта с
        # catalog-importer: присваивать не по чему, и товары молча остались бы
        # со старой категорией. Ответ всё равно отдаём — сопоставление сохранено.
        logger.warning(
            "catalog-importer вернул сопоставления без source_path_norm (компания %s, строк %d): "
            "категория товарам не присвоена",
            company_id,
            len(rows),
        )
    try:
        await service.assign(company_id, norms, category_id)
    except Exception as exc:
        logger.error("присвоение категории после сопоставления упало: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Сопоставление сохранено, но товары не обновились. Повторите.",
        ) from exc


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------


class PlacementRequest(BaseModel):
    """Положить группы на полку (`category_id`) или вернуть их к папке (`follow_folder`)."""

    group_ids: list[int] = Field(..., min_length=1, max_length=1000)
    category_id: int | None = Field(default=None, ge=1)
    follow_folder: bool = False

    @model_validator(mode="after")
    def _exactly_one_action(self) -> "PlacementRequest":
        if self.follow_folder == (self.category_id is not None):
            raise ValueError("Укажите полку или вернуть к папке — что-то одно.")
        return self


class ApplyRequest(BaseModel):
    job_id: str
    company_id: int | None = None
    no_delete: bool = False


class SetCompanyCustomImporterRequest(BaseModel):
    importer_slug: str


class FeedCreateRequest(BaseModel):
    """Создание источника фида (автовыгрузка по URL).

    enabled=false — разовый импорт: планировщик такой фид не запускает,
    синхронизация только вручную через /feeds/{id}/sync.
    """

    url: str
    interval_hours: int = Field(default=24, ge=1)
    # Необязательная подпись источника: по ссылке видно только storepartuid, а
    # перейти по ней нельзя — Tilda режет запросы по Referer.
    title: str | None = Field(default=None, max_length=120)
    # None — парсер определяет сам catalog-importer по URL (yml / tilda).
    # Жёсткий дефолт "yml" здесь ломал бы автодетект: он приезжал бы как явное
    # переопределение и Tilda-ссылка уходила бы в YML-парсер.
    importer_slug: str | None = None
    delete_missing: bool = True
    enabled: bool = True


class FeedProbeRequest(BaseModel):
    """Ссылка, про которую спрашивают до создания источника (NEC-545)."""

    url: str
    # Только формат, по первым килобайтам. Полный ответ качает фид целиком и
    # разбирает его — до полуминуты, и всё это время на экране ничего.
    format_only: bool = False


class FeedUpdateRequest(BaseModel):
    url: str | None = None
    title: str | None = Field(default=None, max_length=120)
    interval_hours: int | None = Field(default=None, ge=1)
    enabled: bool | None = None
    delete_missing: bool | None = None


class CategoryMappingUpsertRequest(BaseModel):
    """Апсерт линка «путь категории поставщика → наша категория».

    target_category_id=None означает pending (снять маппинг / оставить в очереди).
    Непустой target_category_id валидируется на api-server до проксирования
    в importer: категория должна существовать и не быть надгробием мержа.
    """

    source_path: str = Field(min_length=1)
    target_category_id: int | None = None


class CategoryMappingBatchRequest(BaseModel):
    """Одна цель для нескольких папок. None — вернуть все в очередь."""

    source_paths: list[str] = Field(min_length=1, max_length=500)
    target_category_id: int | None = None


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


async def _validate_import_for_company(
    *,
    company_id: int,
    file: UploadFile,
    importer_slug: str | None,
) -> dict:
    file_content = await file.read()
    form_data = {"company_id": str(company_id)}
    if importer_slug:
        form_data["importer_slug"] = importer_slug

    async with _syncdb_client_context() as client:
        try:
            resp = await client.post(
                f"{settings.SYNCDB_URL}/import/validate",
                headers=_syncdb_headers(),
                data=form_data,
                files={"file": (file.filename, file_content, file.content_type)},
                timeout=60.0,
            )
        except httpx.RequestError as exc:
            logger.error("Ошибка соединения с syncdb при validate: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    return _parse_syncdb_response(resp, importer_slug=importer_slug)


@router.post("/validate")
async def validate_import(
    company_service: CompanyServiceDep,
    file: UploadFile = File(...),
    company_id: int | None = Form(default=None),
    importer_slug: str | None = Form(default=None),
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company_or_admin(current_user)
    resolved_company_id = await _resolve_validate_company_id(
        user,
        company_service,
        company_id,
    )

    return await _validate_import_for_company(
        company_id=resolved_company_id,
        file=file,
        importer_slug=importer_slug,
    )


@router.post("/apply", status_code=status.HTTP_202_ACCEPTED)
async def apply_import(
    body: ApplyRequest,
    company_service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company_or_admin(current_user)
    resolved_company_id = await _resolve_company_id(user, company_service, body.company_id)

    async with _syncdb_client_context() as client:
        try:
            status_data = await _fetch_job_status(client, body.job_id)
            await _assert_job_access(
                user=user,
                company_service=company_service,
                job=status_data,
            )
            if (
                user["user_type"] == "admin"
                and status_data.get("company_id") is not None
                and status_data["company_id"] != resolved_company_id
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="No access to this job.",
                )
            resp = await client.post(
                f"{settings.SYNCDB_URL}/import/apply",
                headers=_syncdb_headers(),
                data={
                    "job_id": body.job_id,
                    "delete_missing": str(not body.no_delete).lower(),
                },
                timeout=30.0,
            )
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            logger.error("Ошибка соединения с syncdb при apply: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    return _parse_syncdb_response(resp, importer_slug=status_data.get("importer_slug"))


@router.get("/status/{job_id}")
async def get_import_status(
    job_id: str,
    company_service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company_or_admin(current_user)

    async with _syncdb_client_context() as client:
        try:
            resp = await client.get(
                f"{settings.SYNCDB_URL}/import/status/{job_id}",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("Ошибка соединения с syncdb при status: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    data = _parse_syncdb_response(resp)
    if user["user_type"] == "company":
        company_id = await _company_id_for_user(user, company_service)
        if data.get("company_id") is not None and data["company_id"] != company_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Нет доступа к этому job.",
            )
    return data


@router.get("/companies/importers")
async def list_my_company_importers(
    company_service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    if current_user["user_type"] != "company":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Только компании могут просматривать свои импортеры.",
        )
    company_id = await _company_id_for_user(current_user, company_service)

    async with _syncdb_client_context() as client:
        try:
            resp = await client.get(
                f"{settings.SYNCDB_URL}/import/companies/{company_id}/importers",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during company importers list: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Import service is unavailable.",
            )

    return _parse_syncdb_response(resp)


async def _attach_company_briefs(
    rows: list[dict],
    repo: CompanyRepository,
) -> None:
    """Дописать в строки название и логотип компании из `mydb`.

    Тот же приём, что в `_attach_companies` отчёта установок: сервис-источник
    (`catalog-importer`) о `mydb` не знает и знать не должен, поэтому join
    делается здесь, где видны обе стороны.

    Ошибку БД глушим сознательно: настройки импорта — суть ответа, подписи —
    украшение. Список без названий читается по id, списка нет вовсе — не
    читается никак.

    `company: null` означает ровно «компанию по этому id не нашли»: её удалили,
    а настройки импорта в схеме `catalog_import` остались — там нет внешнего
    ключа на `mydb.companies`. Такая строка и есть сигнал, что настройку пора
    убрать, поэтому прятать её нельзя.
    """
    ids = sorted({row["company_id"] for row in rows if row.get("company_id")})
    if not ids:
        return

    try:
        records = await repo.get_brief_by_ids(ids)
    except Exception as e:  # noqa: BLE001 — см. докстринг: список важнее подписей
        logger.error("не удалось получить компании для списка импортеров: %r", e)
        return

    known = {
        r["id"]: {
            "id": r["id"],
            "name": r["name"],
            "logo": r["logo"],
            "logo_thumbnail": r["logo_thumbnail"],
        }
        for r in records
    }
    for row in rows:
        row["company"] = known.get(row.get("company_id"))


@router.get("/importers")
async def list_importers(
    current_user: dict = Depends(security.get_current_user),
):
    """Реестр парсеров catalog-importer — список, из которого админ выбирает.

    Админская: список слагов рассказывает, под какие системы поставщиков у нас
    вообще написаны разборщики, и компании этого знать незачем — ей и так
    отдают только её собственные (`/companies/importers`).
    """
    security.check_admin(current_user, "просматривать список импортеров")

    async with _syncdb_client_context() as client:
        try:
            resp = await client.get(
                f"{settings.SYNCDB_URL}/import/importers",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during importers list: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Import service is unavailable.",
            )

    return _parse_syncdb_response(resp)


@router.get("/admin/importers/companies")
async def list_companies_with_importers(
    company_repo: CompanyRepository = Depends(get_company_repository),
    current_user: dict = Depends(security.get_current_user),
):
    """Компании со своим парсером, с названиями из `mydb`.

    Join живёт здесь по той же причине, что и в отчёте установок: catalog-importer
    ходит в базу под своим пользователем и схемы `mydb` не видит вовсе, а держать
    у него копию названий значило бы расхождение при каждом переименовании.

    Сбой запроса названий список не роняет: `company: null` — это «подписи не
    приехали», и экран покажет голый id. Настройки импорта важнее подписей, а
    вот подменять их выдуманным названием нельзя.
    """
    security.check_admin(current_user, "просматривать импортеры компаний")

    async with _syncdb_client_context() as client:
        try:
            resp = await client.get(
                f"{settings.SYNCDB_URL}/import/admin/importers/companies",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error(
                "syncdb connection error during companies importers list: %s", exc
            )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Import service is unavailable.",
            )

    data = _parse_syncdb_response(resp)
    rows = data.get("companies") or [] if isinstance(data, dict) else []
    await _attach_company_briefs(rows, company_repo)
    return data


@router.get("/companies/{company_id}/importers")
async def list_company_importers(
    company_id: int,
    current_user: dict = Depends(security.get_current_user),
):
    security.check_admin(current_user, "просматривать импортеры компании")

    async with _syncdb_client_context() as client:
        try:
            resp = await client.get(
                f"{settings.SYNCDB_URL}/import/companies/{company_id}/importers",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during company importers list: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Import service is unavailable.",
            )

    return _parse_syncdb_response(resp)


@router.put("/admin/companies/{company_id}/custom-importer")
async def set_company_custom_importer(
    company_id: int,
    body: SetCompanyCustomImporterRequest,
    current_user: dict = Depends(security.get_current_user),
):
    security.check_admin(current_user, "назначать кастомный импортер компании")

    async with _syncdb_client_context() as client:
        try:
            resp = await client.put(
                f"{settings.SYNCDB_URL}/import/admin/companies/{company_id}/custom-importer",
                headers=_syncdb_headers(),
                json={"importer_slug": body.importer_slug},
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during custom importer set: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Import service is unavailable.",
            )

    return _parse_syncdb_response(resp)


@router.delete("/admin/companies/{company_id}/custom-importer")
async def delete_company_custom_importer(
    company_id: int,
    current_user: dict = Depends(security.get_current_user),
):
    security.check_admin(current_user, "удалять кастомный импортер компании")

    async with _syncdb_client_context() as client:
        try:
            resp = await client.delete(
                f"{settings.SYNCDB_URL}/import/admin/companies/{company_id}/custom-importer",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during custom importer delete: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Import service is unavailable.",
            )

    return _parse_syncdb_response(resp)


@router.put("/admin/companies/{company_id}/importers/{importer_slug}/access")
async def grant_company_importer_access(
    company_id: int,
    importer_slug: str,
    current_user: dict = Depends(security.get_current_user),
):
    security.check_admin(current_user, "назначать доступ к импортеру компании")

    async with _syncdb_client_context() as client:
        try:
            resp = await client.put(
                f"{settings.SYNCDB_URL}/import/admin/companies/{company_id}"
                f"/importers/{importer_slug}/access",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during importer access grant: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Import service is unavailable.",
            )

    return _parse_syncdb_response(resp)


@router.delete("/admin/companies/{company_id}/importers/{importer_slug}/access")
async def revoke_company_importer_access(
    company_id: int,
    importer_slug: str,
    current_user: dict = Depends(security.get_current_user),
):
    security.check_admin(current_user, "отключать доступ к импортеру компании")

    async with _syncdb_client_context() as client:
        try:
            resp = await client.delete(
                f"{settings.SYNCDB_URL}/import/admin/companies/{company_id}"
                f"/importers/{importer_slug}/access",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during importer access revoke: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Import service is unavailable.",
            )

    return _parse_syncdb_response(resp)


@router.get("/uploads/active")
async def list_active_uploads(
    company_service: CompanyServiceDep,
    company_id: int | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company_or_admin(current_user)
    scoped_company_id = await _scoped_company_id(user, company_service, company_id)
    params = {"limit": limit, "offset": offset}
    if scoped_company_id is not None:
        params["company_id"] = scoped_company_id

    async with _syncdb_client_context() as client:
        try:
            resp = await client.get(
                f"{settings.SYNCDB_URL}/import/uploads/active",
                headers=_syncdb_headers(),
                params=params,
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during active uploads: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Import service is unavailable.",
            )

    return _parse_syncdb_response(resp)


@router.get("/uploads/completed")
async def list_completed_uploads(
    company_service: CompanyServiceDep,
    company_id: int | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company_or_admin(current_user)
    scoped_company_id = await _scoped_company_id(user, company_service, company_id)
    params = {"limit": limit, "offset": offset}
    if scoped_company_id is not None:
        params["company_id"] = scoped_company_id

    async with _syncdb_client_context() as client:
        try:
            resp = await client.get(
                f"{settings.SYNCDB_URL}/import/uploads/completed",
                headers=_syncdb_headers(),
                params=params,
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during completed uploads: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Import service is unavailable.",
            )

    return _parse_syncdb_response(resp)


@router.post("/uploads/{job_id}/archive")
async def archive_import_upload(
    job_id: str,
    company_service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company_or_admin(current_user)

    async with _syncdb_client_context() as client:
        try:
            status_data = await _fetch_job_status(client, job_id)
            await _assert_job_access(
                user=user,
                company_service=company_service,
                job=status_data,
            )
            resp = await client.post(
                f"{settings.SYNCDB_URL}/import/uploads/{job_id}/archive",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during archive upload: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Import service is unavailable.",
            )

    return _parse_syncdb_response(resp)


@router.delete("/jobs/{job_id}")
async def delete_import_job(
    job_id: str,
    company_service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company_or_admin(current_user)

    async with _syncdb_client_context() as client:
        try:
            status_data = await _fetch_job_status(client, job_id)
            await _assert_job_access(
                user=user,
                company_service=company_service,
                job=status_data,
            )
            resp = await client.delete(
                f"{settings.SYNCDB_URL}/import/jobs/{job_id}",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during delete job: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Import service is unavailable.",
            )

    return _parse_syncdb_response(resp)


@router.post("/jobs/{job_id}/cancel")
async def cancel_import_job(
    job_id: str,
    company_service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company_or_admin(current_user)

    async with _syncdb_client_context() as client:
        try:
            status_data = await _fetch_job_status(client, job_id)
            await _assert_job_access(
                user=user,
                company_service=company_service,
                job=status_data,
            )
            resp = await client.post(
                f"{settings.SYNCDB_URL}/import/jobs/{job_id}/cancel",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            logger.error("Ошибка соединения с syncdb при cancel: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    return _parse_syncdb_response(resp)


@router.post("/jobs/{job_id}/rerun", status_code=status.HTTP_202_ACCEPTED)
async def rerun_import_job(
    job_id: str,
    company_service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Повторный запуск xlsx-импорта из завершённой джобы без повторной загрузки
    файла (сценарий «применить маппинг категорий»). Доступ к джобе проверяется
    так же, как у cancel/delete; сам rerun (только xlsx, не фиды; 410 если файл
    вычищен ретеншном) валидирует importer."""
    user = _require_company_or_admin(current_user)

    async with _syncdb_client_context() as client:
        try:
            status_data = await _fetch_job_status(client, job_id)
            await _assert_job_access(
                user=user,
                company_service=company_service,
                job=status_data,
            )
            resp = await client.post(
                f"{settings.SYNCDB_URL}/import/jobs/{job_id}/rerun",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            logger.error("Ошибка соединения с syncdb при rerun: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    return _parse_syncdb_response(resp)


@router.post("/jobs/{job_id}/cancel-images")
async def cancel_import_images(
    job_id: str,
    company_service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company_or_admin(current_user)

    async with _syncdb_client_context() as client:
        try:
            status_resp = await client.get(
                f"{settings.SYNCDB_URL}/import/status/{job_id}",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
            status_data = _parse_syncdb_response(status_resp)
            if user["user_type"] == "company":
                company_id = await _company_id_for_user(user, company_service)
                if (
                    status_data.get("company_id") is not None
                    and status_data["company_id"] != company_id
                ):
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Нет доступа к этой задаче импорта.",
                    )

            cancel_resp = await client.post(
                f"{settings.SYNCDB_URL}/import/jobs/{job_id}/cancel-images",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            logger.error(
                "Ошибка соединения с syncdb при cancel-images: %s",
                exc,
            )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    return _parse_syncdb_response(cancel_resp)


# ---------------------------------------------------------------------------
# Источники фидов (автовыгрузка YML по URL)
# ---------------------------------------------------------------------------


def _require_company(current_user: dict) -> dict:
    """Фиды (company-маршруты) доступны только компаниям."""
    if current_user.get("user_type") != "company":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Только компании могут управлять автовыгрузкой по URL.",
        )
    return current_user


async def _fetch_company_feeds(
    client: httpx.AsyncClient,
    company_id: int,
) -> dict:
    resp = await client.get(
        f"{settings.SYNCDB_URL}/import/companies/{company_id}/feeds",
        headers=_syncdb_headers(),
        timeout=30.0,
    )
    return _parse_syncdb_response(resp)


async def _assert_feed_access(
    client: httpx.AsyncClient,
    company_id: int,
    feed_source_id: str,
) -> None:
    """Убеждаемся, что фид принадлежит компании пользователя.

    В пути PATCH/DELETE/sync есть только feed_source_id, поэтому проверяем
    членство через список фидов компании (отдельного get-эндпоинта нет)."""
    data = await _fetch_company_feeds(client, company_id)
    feeds = data.get("feeds", []) if isinstance(data, dict) else []
    if not any(str(feed.get("id")) == str(feed_source_id) for feed in feeds):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Источник фида не найден.",
        )


@router.get("/companies/feeds")
async def list_company_feeds(
    company_service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company(current_user)
    company_id = await _company_id_for_user(user, company_service)

    async with _syncdb_client_context() as client:
        try:
            return await _fetch_company_feeds(client, company_id)
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during feeds list: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )


@router.post("/companies/feeds", status_code=status.HTTP_201_CREATED)
async def create_company_feed(
    body: FeedCreateRequest,
    company_service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company(current_user)
    company_id = await _company_id_for_user(user, company_service)

    async with _syncdb_client_context() as client:
        try:
            resp = await client.post(
                f"{settings.SYNCDB_URL}/import/companies/{company_id}/feeds",
                headers=_syncdb_headers(),
                json=body.model_dump(),
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during feed create: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    return _parse_syncdb_response(resp)


async def _probe_feed(
    client: httpx.AsyncClient,
    company_id: int,
    url: str,
    *,
    format_only: bool = False,
) -> dict:
    resp = await client.post(
        f"{settings.SYNCDB_URL}/import/companies/{company_id}/feeds/probe",
        headers=_syncdb_headers(),
        json={"url": url, "format_only": format_only},
        # Проба скачивает фид целиком: у importer на неё свой потолок в
        # полминуты, и наш таймаут обязан быть больше него, иначе api-server
        # оборвёт ответ, который уже готов.
        #
        # Полминуты — это потолок на ОДНУ операцию httpx, а не на весь разбор.
        # Выгрузка Arlight — 112 МБ товаров плюс четыре справочника, и вместе с
        # разбором это минуты: на 60 s api-server рвал соединение, наружу шёл
        # 504, а экран его показать не может — ответа нет вовсе, кнопка
        # крутится. Держим меньше, чем proxy_read_timeout 300s у nginx на этой
        # ручке: тогда наверх уедет наш JSON с причиной, а не HTML-страница
        # шлюза.
        timeout=240.0,
    )
    return _parse_syncdb_response(resp)


@router.post("/companies/feeds/probe")
async def probe_company_feed(
    body: FeedProbeRequest,
    company_service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Что мы прочитаем по этой ссылке. Ничего не создаёт.

    Единственная ручка раздела без последствий, поэтому её и можно нажимать
    сколько угодно раз. До неё узнать, что внутри фида, можно было только
    создав источник и дождавшись прогона — так у компании 41 и появились девять
    источников на один магазин, каждый с delete_missing.
    """
    user = _require_company(current_user)
    company_id = await _company_id_for_user(user, company_service)

    async with _syncdb_client_context() as client:
        try:
            return await _probe_feed(
                client, company_id, body.url, format_only=body.format_only
            )
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during feed probe: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )


@router.post("/admin/companies/{company_id}/feeds/probe")
async def admin_probe_company_feed(
    company_id: int,
    body: FeedProbeRequest,
    current_user: dict = Depends(security.get_current_user),
):
    """Та же проба, но про названную компанию: у админа сессии компании нет."""
    security.check_admin(current_user, "проверять ссылку выгрузки")

    async with _syncdb_client_context() as client:
        try:
            return await _probe_feed(
                client, company_id, body.url, format_only=body.format_only
            )
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during admin feed probe: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )


@router.patch("/feeds/{feed_source_id}")
async def update_company_feed(
    feed_source_id: str,
    body: FeedUpdateRequest,
    company_service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company_or_admin(current_user)

    async with _syncdb_client_context() as client:
        try:
            if user["user_type"] == "company":
                company_id = await _company_id_for_user(user, company_service)
                await _assert_feed_access(client, company_id, feed_source_id)
            resp = await client.patch(
                f"{settings.SYNCDB_URL}/import/feeds/{feed_source_id}",
                headers=_syncdb_headers(),
                json=body.model_dump(exclude_unset=True),
                timeout=30.0,
            )
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during feed update: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    return _parse_syncdb_response(resp)


@router.delete("/feeds/{feed_source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_company_feed(
    feed_source_id: str,
    company_service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company_or_admin(current_user)

    async with _syncdb_client_context() as client:
        try:
            if user["user_type"] == "company":
                company_id = await _company_id_for_user(user, company_service)
                await _assert_feed_access(client, company_id, feed_source_id)
            resp = await client.delete(
                f"{settings.SYNCDB_URL}/import/feeds/{feed_source_id}",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during feed delete: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    if resp.status_code >= 400:
        _parse_syncdb_response(resp)
    return None


@router.post("/feeds/{feed_source_id}/sync")
async def sync_company_feed(
    feed_source_id: str,
    company_service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company_or_admin(current_user)

    async with _syncdb_client_context() as client:
        try:
            if user["user_type"] == "company":
                company_id = await _company_id_for_user(user, company_service)
                await _assert_feed_access(client, company_id, feed_source_id)
            resp = await client.post(
                f"{settings.SYNCDB_URL}/import/feeds/{feed_source_id}/sync",
                headers=_syncdb_headers(),
                timeout=60.0,
            )
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during feed sync: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    return _parse_syncdb_response(resp)


# ---------------------------------------------------------------------------
# Admin feed endpoints — управление фидами по company_id
# ---------------------------------------------------------------------------


@router.get("/admin/companies/{company_id}/feeds")
async def admin_list_company_feeds(
    company_id: int,
    current_user: dict = Depends(security.get_current_user),
):
    security.check_admin(current_user, "просматривать фиды компании")

    async with _syncdb_client_context() as client:
        try:
            return await _fetch_company_feeds(client, company_id)
        except HTTPException:
            raise
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during admin feeds list: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )


@router.post("/admin/companies/{company_id}/feeds", status_code=status.HTTP_201_CREATED)
async def admin_create_company_feed(
    company_id: int,
    body: FeedCreateRequest,
    current_user: dict = Depends(security.get_current_user),
):
    security.check_admin(current_user, "создавать фиды для компании")

    async with _syncdb_client_context() as client:
        try:
            resp = await client.post(
                f"{settings.SYNCDB_URL}/import/companies/{company_id}/feeds",
                headers=_syncdb_headers(),
                json=body.model_dump(),
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during admin feed create: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    return _parse_syncdb_response(resp)


# ---------------------------------------------------------------------------
# Маппинг категорий поставщика → наши category_id (обвязка для фронта)
#
# importer владеет самими маппингами; api-server владеет деревом категорий,
# поэтому:
#   - list/upsert/delete проксируются в importer со скоупом по company_id;
#   - target_category_id валидируется здесь (существует + не надгробие мержа)
#     до проксирования — importer дерево категорий не знает;
#   - дерево наших категорий (id + полный путь) отдаётся из своей БД.
# ---------------------------------------------------------------------------


async def _validate_target_category(
    repo: CategoryRepository,
    target_category_id: int,
) -> None:
    """Цель маппинга должна существовать; удалённую объединением называем по имени цели.

    Объединённой категории в таблице нет (миграция 168), но её id ещё может
    прийти из открытого экрана — отвечаем, во что она превратилась, а не голым
    «не найдена». Отклоняем до importer.

    Намеренная асимметрия (по дизайну): здесь требуется только «существует»,
    is_verified НЕ проверяется — в отличие от /category-tree, который отдаёт лишь
    верифицированные. Это осознанно: цель маппинга — любая реальная категория.
    Не «чините».
    """
    state = await repo.get_merge_state(target_category_id)
    if state is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Категория id={target_category_id} не найдена.",
        )
    if state["merged_into_id"] is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Категория id={target_category_id} объединена с id={state['merged_into_id']} "
                "и не может быть целью маппинга — выберите её."
            ),
        )


@router.get("/category-tree")
async def get_category_tree_for_mapping(
    repo: CategoryRepositoryDep,
    current_user: dict = Depends(security.get_current_user),
) -> list[dict]:
    """Плоский список наших категорий (id + полный путь корень→лист) для UI
    выбора цели маппинга. Только верифицированные, не-надгробия."""
    _require_company_or_admin(current_user)

    rows = await repo.get_all(verified_only=True)
    paths = category_paths(rows)
    return [{"id": row["id"], "path": paths[row["id"]]} for row in rows]


@router.get("/companies/category-mappings")
async def list_category_mappings(
    company_service: CompanyServiceDep,
    unmapped: bool | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company(current_user)
    company_id = await _company_id_for_user(user, company_service)

    params: dict = {"limit": limit, "offset": offset}
    if unmapped is not None:
        params["unmapped"] = unmapped

    async with _syncdb_client_context() as client:
        try:
            resp = await client.get(
                f"{settings.SYNCDB_URL}/import/companies/{company_id}/category-mappings",
                headers=_syncdb_headers(),
                params=params,
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during mappings list: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    return _parse_syncdb_response(resp)


@router.post("/companies/category-mappings")
async def upsert_category_mapping(
    body: CategoryMappingUpsertRequest,
    company_service: CompanyServiceDep,
    category_repo: CategoryRepositoryDep,
    import_categories: ImportCategoryServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company(current_user)
    company_id = await _company_id_for_user(user, company_service)

    # Валидация цели — до проксирования. None = pending, валидировать нечего.
    if body.target_category_id is not None:
        await _validate_target_category(category_repo, body.target_category_id)

    async with _syncdb_client_context() as client:
        try:
            resp = await client.post(
                f"{settings.SYNCDB_URL}/import/companies/{company_id}/category-mappings",
                headers=_syncdb_headers(),
                json={
                    "source_path": body.source_path,
                    "target_category_id": body.target_category_id,
                },
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during mapping upsert: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    data = _parse_syncdb_response(resp)
    await _assign_after_save(import_categories, company_id, [data], body.target_category_id)
    return data


async def _proxy_batch(
    company_id: int,
    body: CategoryMappingBatchRequest,
    category_repo: CategoryRepository,
    import_categories: ImportCategoryService,
) -> dict:
    if body.target_category_id is not None:
        await _validate_target_category(category_repo, body.target_category_id)
    async with _syncdb_client_context() as client:
        try:
            resp = await client.post(
                f"{settings.SYNCDB_URL}/import/companies/{company_id}/category-mappings/batch",
                headers=_syncdb_headers(),
                json={"source_paths": body.source_paths,
                      "target_category_id": body.target_category_id},
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during mapping batch: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )
    data = _parse_syncdb_response(resp)
    await _assign_after_save(
        import_categories, company_id, data.get("mappings", []), body.target_category_id
    )
    return data


@router.post("/companies/category-mappings/batch")
async def upsert_category_mappings_batch(
    body: CategoryMappingBatchRequest,
    company_service: CompanyServiceDep,
    category_repo: CategoryRepositoryDep,
    import_categories: ImportCategoryServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company(current_user)
    company_id = await _company_id_for_user(user, company_service)
    return await _proxy_batch(company_id, body, category_repo, import_categories)


@router.delete(
    "/companies/category-mappings/{mapping_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_category_mapping(
    mapping_id: int,
    company_service: CompanyServiceDep,
    import_categories: ImportCategoryServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company(current_user)
    company_id = await _company_id_for_user(user, company_service)

    async with _syncdb_client_context() as client:
        try:
            # company_id в пути → importer сам 404-ит чужой маппинг.
            resp = await client.delete(
                f"{settings.SYNCDB_URL}/import/companies/{company_id}"
                f"/category-mappings/{mapping_id}",
                headers=_syncdb_headers(),
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during mapping delete: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    if resp.status_code == 204:
        # Старый catalog-importer (до Task 4) отвечает без тела: папку, которую
        # он удалил, назвать некому. Товары этой папки поправит ближайший импорт.
        return None
    data = _parse_syncdb_response(resp)
    await _assign_after_save(import_categories, company_id, [data], None)
    return None


# ---------------------------------------------------------------------------
# Admin mapping endpoints — та же очередь сопоставления, но по company_id
#
# Company-версии выше резолвят компанию из сессии, поэтому админу они не
# годятся: он разбирает очередь чужой компании из админки.
# ---------------------------------------------------------------------------


@router.get("/admin/companies/{company_id}/category-mappings")
async def admin_list_category_mappings(
    company_id: int,
    unmapped: bool | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: AdminUserDep = None,
):

    params: dict = {"limit": limit, "offset": offset}
    if unmapped is not None:
        params["unmapped"] = unmapped

    async with _syncdb_client_context() as client:
        try:
            resp = await client.get(
                f"{settings.SYNCDB_URL}/import/companies/{company_id}/category-mappings",
                headers=_syncdb_headers(),
                params=params,
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during admin mappings list: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    return _parse_syncdb_response(resp)


@router.post("/admin/companies/{company_id}/category-mappings")
async def admin_upsert_category_mapping(
    company_id: int,
    body: CategoryMappingUpsertRequest,
    category_repo: CategoryRepositoryDep,
    import_categories: ImportCategoryServiceDep,
    current_user: AdminUserDep,
):

    # Валидация цели — до проксирования. None = pending, валидировать нечего.
    if body.target_category_id is not None:
        await _validate_target_category(category_repo, body.target_category_id)

    async with _syncdb_client_context() as client:
        try:
            resp = await client.post(
                f"{settings.SYNCDB_URL}/import/companies/{company_id}/category-mappings",
                headers=_syncdb_headers(),
                json={
                    "source_path": body.source_path,
                    "target_category_id": body.target_category_id,
                },
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during admin mapping upsert: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    data = _parse_syncdb_response(resp)
    await _assign_after_save(import_categories, company_id, [data], body.target_category_id)
    return data


@router.post("/admin/companies/{company_id}/category-mappings/batch")
async def admin_upsert_category_mappings_batch(
    company_id: int,
    body: CategoryMappingBatchRequest,
    category_repo: CategoryRepositoryDep,
    import_categories: ImportCategoryServiceDep,
    current_user: AdminUserDep,
):
    return await _proxy_batch(company_id, body, category_repo, import_categories)


# ---------------------------------------------------------------------------
# Раскладка товаров папки по полкам
#
# Папку сопоставили с разделом, а не с полкой: товары лежат в узле. Обзор папки
# отдаёт подсказки полок по названию, запись кладёт группы на полку с пометкой
# 'manual', и импорт их больше не двигает (миграция 170). Кабинет берёт компанию
# из сессии, админка — из пути, как у очереди категорий.
# ---------------------------------------------------------------------------


async def _folder_mappings(company_id: int) -> dict[str, dict]:
    """Сопоставления компании по ключу папки — у importer, той же ручкой списка, что и очередь."""
    async with _syncdb_client_context() as client:
        try:
            resp = await client.get(
                f"{settings.SYNCDB_URL}/import/companies/{company_id}/category-mappings",
                headers=_syncdb_headers(),
                params={"limit": 500, "offset": 0},
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during placement lookup: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )
    data = _parse_syncdb_response(resp)
    return {
        row["source_path_norm"]: row
        for row in data.get("mappings", [])
        if row.get("source_path_norm")
    }


async def _placement_overview(
    service: CategoryPlacementService, company_id: int, folder: str, section_id: int | None
) -> dict:
    mappings = await _folder_mappings(company_id)
    row = mappings.get(folder)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Папка не найдена в выгрузке компании.",
        )
    return await service.overview(
        company_id, folder, row.get("source_path_raw") or folder, row.get("target_category_id"), section_id
    )


async def _placement_write(service: CategoryPlacementService, company_id: int, body: PlacementRequest) -> dict:
    if body.follow_folder:
        mappings = await _folder_mappings(company_id)
        targets = {norm: row.get("target_category_id") for norm, row in mappings.items()}
        return await service.follow_folder(company_id, body.group_ids, targets)
    return await service.place(company_id, body.group_ids, body.category_id)


@router.get("/companies/category-mappings/placement")
async def get_placement(
    company_service: CompanyServiceDep,
    service: CategoryPlacementServiceDep,
    folder: str = Query(..., min_length=1),
    section_id: int | None = Query(default=None, ge=1),
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company(current_user)
    company_id = await _company_id_for_user(user, company_service)
    return await _placement_overview(service, company_id, folder, section_id)


@router.post("/companies/category-mappings/placement")
async def write_placement(
    body: PlacementRequest,
    company_service: CompanyServiceDep,
    service: CategoryPlacementServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company(current_user)
    company_id = await _company_id_for_user(user, company_service)
    return await _placement_write(service, company_id, body)


@router.get("/companies/category-mappings/placement-summary")
async def get_placement_summary(
    company_service: CompanyServiceDep,
    service: CategoryPlacementServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    user = _require_company(current_user)
    company_id = await _company_id_for_user(user, company_service)
    return await service.summary(company_id)


@router.get("/admin/companies/{company_id}/category-mappings/placement")
async def admin_get_placement(
    company_id: int,
    service: CategoryPlacementServiceDep,
    current_user: AdminUserDep,
    folder: str = Query(..., min_length=1),
    section_id: int | None = Query(default=None, ge=1),
):
    return await _placement_overview(service, company_id, folder, section_id)


@router.post("/admin/companies/{company_id}/category-mappings/placement")
async def admin_write_placement(
    company_id: int,
    body: PlacementRequest,
    service: CategoryPlacementServiceDep,
    current_user: AdminUserDep,
):
    return await _placement_write(service, company_id, body)


@router.get("/admin/companies/{company_id}/category-mappings/placement-summary")
async def admin_get_placement_summary(
    company_id: int,
    service: CategoryPlacementServiceDep,
    current_user: AdminUserDep,
):
    return await service.summary(company_id)


# ---------------------------------------------------------------------------
# Выгрузка каталога в официальный шаблон
#
# Файл собирает catalog-importer: там шаблон и названия папок поставщика. Здесь
# права и проверка выбора. Товар, чья категория идёт от папки, выгружается
# названием папки — после загрузки файла обратно он остаётся в ней и следует за
# её сопоставлением. Товар, которому категорию выбрал человек, — пометкой
# `[#id] Путь`, и импорт ставит ему ровно эту категорию.
# ---------------------------------------------------------------------------

_XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_EXPORT_TIMEOUT_S = 180.0
# Заголовки ответа импортёра, которые доезжают до клиента.
_EXPORT_PASS_HEADERS = ("content-disposition", "x-export-products", "x-export-skipped")


def get_catalog_export_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> CatalogExportService:
    return CatalogExportService(CatalogExportRepository(pool), CategoryRepository(pool))


CatalogExportServiceDep = Annotated[CatalogExportService, Depends(get_catalog_export_service)]


def _export_scope(category_ids: list[int], uncategorized: bool | None) -> ExportScope:
    # Без категорий в запросе — весь каталог, товары без категории тоже.
    # С категориями — только они, пока товары без категории не попросили явно.
    # `category_id=0` — «ни одной категории»: иначе «только товары без
    # категории» не выразить, пустой список уже значит «все».
    if uncategorized is None:
        uncategorized = not category_ids
    picked = list(dict.fromkeys(cid for cid in category_ids if cid > 0))
    return ExportScope(
        category_ids=picked if category_ids else None,
        include_uncategorized=uncategorized,
    )


async def _export_file(service: CatalogExportService, company_id: int, scope: ExportScope) -> Response:
    await service.check_scope(scope.category_ids)
    async with _syncdb_client_context() as client:
        try:
            resp = await client.post(
                f"{settings.SYNCDB_URL}/import/companies/{company_id}/export",
                headers=_syncdb_headers(),
                json=scope.model_dump(),
                timeout=_EXPORT_TIMEOUT_S,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during export: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )
    if resp.status_code >= 400:
        _parse_syncdb_response(resp)
    headers = {name: resp.headers[name] for name in _EXPORT_PASS_HEADERS if name in resp.headers}
    return Response(content=resp.content, media_type=_XLSX_MEDIA_TYPE, headers=headers)


@router.get("/companies/export/categories", response_model=ExportOverviewResponse)
async def export_categories(
    company_service: CompanyServiceDep,
    service: CatalogExportServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Категории, в которых у компании есть товары, — из чего выбирать выгрузку."""
    user = _require_company(current_user)
    company_id = await _company_id_for_user(user, company_service)
    return await service.overview(company_id)


@router.get("/companies/export")
async def export_catalog(
    company_service: CompanyServiceDep,
    service: CatalogExportServiceDep,
    category_id: list[int] = Query(default=[]),
    uncategorized: bool | None = Query(default=None),
    current_user: dict = Depends(security.get_current_user),
):
    """Каталог компании файлом официального шаблона (.xlsx)."""
    user = _require_company(current_user)
    company_id = await _company_id_for_user(user, company_service)
    return await _export_file(service, company_id, _export_scope(category_id, uncategorized))


@router.get("/admin/companies/{company_id}/export/categories", response_model=ExportOverviewResponse)
async def admin_export_categories(
    company_id: int,
    service: CatalogExportServiceDep,
    current_user: AdminUserDep,
):
    return await service.overview(company_id)


@router.get("/admin/companies/{company_id}/export")
async def admin_export_catalog(
    company_id: int,
    service: CatalogExportServiceDep,
    current_user: AdminUserDep,
    category_id: list[int] = Query(default=[]),
    uncategorized: bool | None = Query(default=None),
):
    return await _export_file(service, company_id, _export_scope(category_id, uncategorized))


# ---------------------------------------------------------------------------
# Правила источника (NEC-547)
#
# Соглашение конкретного магазина — где у него лежит цена, что считать осью
# варианта — как данные, а не как форк парсера. Слаг остаётся про ФОРМАТ,
# правила про СОГЛАШЕНИЕ; разница практическая: формат заводится выкладкой,
# соглашение галочкой здесь.
#
# Обе ручки админские. Выбор поля — часть разговора о том, что у магазина в
# выгрузке, а не настройка вроде интервала синхронизации: компания видит
# результат, но правило не трогает.
# ---------------------------------------------------------------------------


class FeedRulesRequest(BaseModel):
    rules: dict


@router.get("/admin/feeds/{feed_source_id}/rule-suggestions")
async def admin_feed_rule_suggestions(
    feed_source_id: str,
    current_user: dict = Depends(security.get_current_user),
):
    """Что предложить источнику, посчитанное на его последнем скачанном фиде.

    Ничего не меняет. Система не понимает, где у магазина цена, и не делает
    вид: ответ — измерение («шаблон добавит 123 цены, вот примеры»), а решение
    за человеком.
    """
    security.check_admin(current_user, "подбирать правила источника")

    async with _syncdb_client_context() as client:
        try:
            resp = await client.get(
                f"{settings.SYNCDB_URL}/import/feeds/{feed_source_id}/rule-suggestions",
                headers=_syncdb_headers(),
                timeout=60.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during rule suggestions: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    return _parse_syncdb_response(resp)


@router.patch("/admin/feeds/{feed_source_id}/rules")
async def admin_set_feed_rules(
    feed_source_id: str,
    body: FeedRulesRequest,
    current_user: dict = Depends(security.get_current_user),
):
    """Записать правило на источник.

    Отдельный адрес, а не общий PATCH фида: общий доступен компании (интервал,
    название, режим удаления), и правило, приехавшее тем же телом, оказалось бы
    доступно ей заодно.
    """
    security.check_admin(current_user, "менять правила источника")

    async with _syncdb_client_context() as client:
        try:
            resp = await client.patch(
                f"{settings.SYNCDB_URL}/import/feeds/{feed_source_id}",
                headers=_syncdb_headers(),
                json={"rules": body.rules},
                timeout=30.0,
            )
        except httpx.RequestError as exc:
            logger.error("syncdb connection error during feed rules update: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Сервис импорта недоступен.",
            )

    return _parse_syncdb_response(resp)
