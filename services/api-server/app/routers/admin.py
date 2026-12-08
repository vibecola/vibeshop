"""
Admin-роутер: управление Typesense, просмотр проектов и товаров.

Все эндпоинты требуют роль `admin`.
"""
from __future__ import annotations

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.clients import yandex_cloud
from app.clients.dadata import fetch_daily_usage_status
from app.database import get_db_pool
from app.exceptions import (
    CategoryCyclicReference,
    CategoryExists,
    CategoryMergeConflict,
    CategoryNotFound,
    ImporterUnavailable,
    ProductNotFound,
    TypesensePushError,
)
from app.models.admin_stats import (
    AdminRegistrationStatsResponse,
    DadataUsageResponse,
    YandexCloudBalanceResponse,
)
from app.models.catalog_overview import CatalogOverviewResponse, ProductQualityResponse
from app.models.categories import (
    CategoryApproveRequest,
    CategoryAuditEntry,
    CategoryMergeRequest,
    CategoryMergeRevertRequest,
    CategoryRejectAndCreateRequest,
    CategoryRejectRequest,
    CategorySuggestionResponse,
)
from app.models.invite_codes import InviteCodeCreate, InviteCodeResponse
from app.models.payments import (
    PaymentSettingsResponse,
    PaymentSettingsUpdateRequest,
)
from app.models.products import (
    AdminProductCreate,
    ProductCreate,
    ProductCreateResponse,
    ProductResponse,
)
from app.models.projects import ProjectDetailResponse
from app.models.search_presets import (
    PresetSyncResponse,
    SearchPresetListResponse,
    SearchPresetRow,
    SearchPresetUpsert,
)
from app.models.typesense_admin import (
    ReindexJobStatus,
    TypesenseReindexRequest,
    TypesenseReindexResponse,
    TypesenseSetupRequest,
    TypesenseSetupResponse,
)
from app.models.typesense_stopwords import (
    TypesenseStopwordListResponse,
    TypesenseStopwordSet,
    TypesenseStopwordSyncRequest,
    TypesenseStopwordSyncResponse,
    TypesenseStopwordUpsert,
)
from app.models.typesense_synonyms import (
    TypesenseSynonymListResponse,
    TypesenseSynonymRow,
    TypesenseSynonymSyncRequest,
    TypesenseSynonymSyncResponse,
    TypesenseSynonymUpsert,
)
from app.models.users import (
    AdminEmailBindRequest,
    AdminEmailBindResponse,
    PasswordResetTokenRequest,
    PasswordResetTokenResponse,
)
from app.models.visual_search import (
    VisualSearchThresholdResponse,
    VisualSearchThresholdUpdateRequest,
)
from app.redis import SafeRedis, get_redis
from app.repositories.catalog_overview import CatalogOverviewRepository
from app.repositories.categories import CategoryRepository
from app.repositories.companies import CompanyRepository
from app.repositories.feed_products import ProductFeedRepository
from app.repositories.invite_codes import InviteCodeRepository
from app.repositories.password_reset import PasswordResetRepository
from app.repositories.payments import PaymentsRepository
from app.repositories.product_groups import ProductGroupRepository
from app.repositories.products import ProductRepository
from app.repositories.projects import ProjectRepository
from app.repositories.rooms import RoomRepository
from app.repositories.search_presets import SearchPresetRepository
from app.repositories.typesense_stopwords import TypesenseStopwordRepository
from app.repositories.typesense_synonyms import TypesenseSynonymRepository
from app.repositories.users import UserRepository
from app.repositories.visual_search import VisualSearchRepository
from app.services.admin_analytics import AdminAnalyticsService
from app.services.catalog_overview import CatalogOverviewService
from app.services.categories import CategoryService
from app.services.email_change import EmailChangeService
from app.services.invite_codes import InviteCodeService
from app.services.password_reset import PasswordResetService
from app.services.payments import PaymentsService
from app.services.products import ProductService
from app.services.projects import ProjectNotFound, ProjectService
from app.services.search_presets import SearchPresetService
from app.services.typesense_admin import TypesenseAdminService, get_reindex_job
from app.services.typesense_stopwords import TypesenseStopwordService
from app.services.typesense_synonyms import TypesenseSynonymService
from app.services.visual_search import VisualSearchService
from app.typesense.setup_collections import COLLECTIONS
from app.utils.admin_auth import AdminUserDep as SharedAdminUserDep
from app.utils.admin_auth import audit_actor
from app.utils.logging import get_logger

router = APIRouter(prefix="/admin", tags=["Admin"])
logger = get_logger("routers.admin")


# ─── Dependencies ─────────────────────────────────────────────────────────────

def get_typesense_admin_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> TypesenseAdminService:
    return TypesenseAdminService(pool)


TypesenseAdminServiceDep = Annotated[TypesenseAdminService, Depends(get_typesense_admin_service)]


def get_typesense_stopword_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> TypesenseStopwordService:
    return TypesenseStopwordService(TypesenseStopwordRepository(pool))


TypesenseStopwordServiceDep = Annotated[
    TypesenseStopwordService, Depends(get_typesense_stopword_service)
]


def get_search_preset_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> SearchPresetService:
    return SearchPresetService(SearchPresetRepository(pool))


SearchPresetServiceDep = Annotated[SearchPresetService, Depends(get_search_preset_service)]


def get_typesense_synonym_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> TypesenseSynonymService:
    return TypesenseSynonymService(TypesenseSynonymRepository(pool))


TypesenseSynonymServiceDep = Annotated[
    TypesenseSynonymService, Depends(get_typesense_synonym_service)
]


def require_typesense_collection(collection: str) -> str:
    available = {item["name"] for item in COLLECTIONS}
    if collection not in available:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Неизвестная коллекция Typesense '{collection}'. "
                f"Допустимые значения: {sorted(available)}"
            ),
        )
    return collection


TypesenseCollectionDep = Annotated[str, Depends(require_typesense_collection)]


def get_visual_search_admin_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> VisualSearchService:
    return VisualSearchService(VisualSearchRepository(pool))


VisualSearchAdminServiceDep = Annotated[
    VisualSearchService, Depends(get_visual_search_admin_service)
]


def get_payments_admin_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> PaymentsService:
    # Клиенты эквайринга здесь не нужны — админка правит только настройки,
    # платежи не регистрирует. Поэтому не поднимаем их (и не требуем секретов).
    return PaymentsService(PaymentsRepository(pool), clients={})


PaymentsAdminServiceDep = Annotated[PaymentsService, Depends(get_payments_admin_service)]


def get_invite_code_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> InviteCodeService:
    return InviteCodeService(InviteCodeRepository(pool), UserRepository(pool))

InviteCodeServiceDep = Annotated[InviteCodeService, Depends(get_invite_code_service)]


def get_category_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
    redis: SafeRedis = Depends(get_redis),
) -> CategoryService:
    return CategoryService(CategoryRepository(pool), redis)

CategoryServiceDep = Annotated[CategoryService, Depends(get_category_service)]


def get_project_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> ProjectService:
    return ProjectService(ProjectRepository(pool))

ProjectServiceDep = Annotated[ProjectService, Depends(get_project_service)]


def get_product_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> ProductService:
    return ProductService(
        product_repo=ProductRepository(pool),
        product_group_repo=ProductGroupRepository(pool),
        company_repo=CompanyRepository(pool),
        category_repo=CategoryRepository(pool),
        room_repo=RoomRepository(pool),
    )

ProductServiceDep = Annotated[ProductService, Depends(get_product_service)]


def get_catalog_overview_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> CatalogOverviewService:
    return CatalogOverviewService(CatalogOverviewRepository(pool), ProductFeedRepository(pool))

CatalogOverviewServiceDep = Annotated[CatalogOverviewService, Depends(get_catalog_overview_service)]


def get_admin_analytics_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> AdminAnalyticsService:
    return AdminAnalyticsService(UserRepository(pool))

AdminAnalyticsServiceDep = Annotated[AdminAnalyticsService, Depends(get_admin_analytics_service)]


AdminUserDep = SharedAdminUserDep


# ─── Endpoints ────────────────────────────────────────────────────────────────

@router.post(
    "/typesense/setup-collections",
    response_model=TypesenseSetupResponse,
    summary="Пересоздать коллекции Typesense (drop + create)",
    description=(
        "Удаляет и заново создаёт указанные коллекции Typesense. "
        "Если список коллекций не передан — пересоздаются все коллекции. "
        "**Внимание:** данные в пересоздаваемых коллекциях будут удалены. "
        "После вызова этого эндпоинта необходимо запустить переиндексацию."
    ),
)
async def setup_collections(
    body: TypesenseSetupRequest,
    service: TypesenseAdminServiceDep,
    current_user: AdminUserDep,
) -> TypesenseSetupResponse:
    logger.info(
        f"Запрос на пересоздание коллекций "
        f"| admin_id={current_user['id']} collections={body.collections}"
    )
    return await service.setup_collections(body.collections)


@router.post(
    "/typesense/reindex",
    response_model=TypesenseReindexResponse,
    summary="Полная переиндексация PostgreSQL → Typesense",
    description=(
        "Выполняет полную переиндексацию данных из PostgreSQL в указанные коллекции Typesense. "
        "Если список коллекций не передан — переиндексируются все четыре коллекции "
        "(`products`, `specialists`, `catalog`, `projects`). "
        "Операция выполняется синхронно и возвращает количество проиндексированных документов. "
        "Для больших баз данных время выполнения может составить несколько минут — "
        "увеличьте таймаут HTTP-клиента при необходимости."
    ),
)
async def reindex(
    body: TypesenseReindexRequest,
    service: TypesenseAdminServiceDep,
    current_user: AdminUserDep,
) -> TypesenseReindexResponse:
    logger.info(
        f"Запрос на переиндексацию "
        f"| admin_id={current_user['id']} collections={body.collections}"
    )
    return await service.reindex(body.collections)


@router.post(
    "/typesense/reindex/start",
    response_model=ReindexJobStatus,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Запустить переиндексацию фоном",
    description=(
        "Ставит переиндексацию в фон и сразу возвращает её состояние. "
        "Ход забирают опросом `GET /admin/typesense/reindex/status`. "
        "Работа одна на процесс: запуск поверх идущей отвечает 409. "
        "Это адрес для пульта в админке; синхронный "
        "`POST /admin/typesense/reindex` остаётся для скриптов."
    ),
)
async def start_reindex(
    body: TypesenseReindexRequest,
    service: TypesenseAdminServiceDep,
    current_user: AdminUserDep,
) -> ReindexJobStatus:
    job = get_reindex_job()
    if job.running:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Переиндексация уже идёт. Дождитесь её окончания.",
        )
    logger.info(
        f"Запуск фоновой переиндексации "
        f"| admin_id={current_user['id']} collections={body.collections}"
    )
    # Служба живёт запрос, а пул внутри неё — всё приложение, поэтому фоновая
    # работа переживает ответ, ради которого службу создали.
    return job.start(
        service,
        body.collections,
        started_by=current_user.get("username") or current_user.get("email"),
    )


@router.get(
    "/typesense/reindex/status",
    response_model=ReindexJobStatus,
    summary="Ход фоновой переиндексации",
    description=(
        "Состояние последней работы: идёт или закончена, сколько документов "
        "прошло по каждой коллекции. После перезапуска api-server отвечает "
        "`idle`: состояние живёт в памяти процесса."
    ),
)
async def reindex_status(current_user: AdminUserDep) -> ReindexJobStatus:
    return get_reindex_job().status()


# ─── Typesense Stopwords ─────────────────────────────────────────────────────

@router.get(
    "/typesense/stopwords",
    response_model=TypesenseStopwordListResponse,
    summary="Получить все наборы стоп-слов Typesense",
)
async def list_typesense_stopwords(
    service: TypesenseStopwordServiceDep,
    current_user: AdminUserDep,
    source: str = Query("both", pattern="^(both|db|typesense)$"),
) -> TypesenseStopwordListResponse:
    return TypesenseStopwordListResponse(
        stopwords=await service.list_all(source=source)
    )


@router.post(
    "/typesense/stopwords/sync",
    response_model=TypesenseStopwordSyncResponse,
    summary="Синхронизировать стоп-слова с выбором источника истины",
)
async def sync_typesense_stopwords(
    body: TypesenseStopwordSyncRequest,
    service: TypesenseStopwordServiceDep,
    current_user: AdminUserDep,
) -> TypesenseStopwordSyncResponse:
    logger.info(
        f"Синхронизация стоп-слов | admin_id={current_user['id']} "
        f"source={body.source} delete_missing={body.delete_missing}"
    )
    return await service.sync(
        source=body.source,
        delete_missing=body.delete_missing,
    )


@router.get(
    "/typesense/stopwords/{name}",
    response_model=TypesenseStopwordSet,
    summary="Получить набор стоп-слов Typesense",
)
async def get_typesense_stopwords(
    name: str,
    service: TypesenseStopwordServiceDep,
    current_user: AdminUserDep,
) -> TypesenseStopwordSet:
    result = await service.get(name)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Набор стоп-слов '{name}' не найден",
        )
    return result


@router.put(
    "/typesense/stopwords/{name}",
    response_model=TypesenseStopwordSet,
    summary="Создать или полностью обновить набор стоп-слов Typesense",
)
async def upsert_typesense_stopwords(
    name: str,
    body: TypesenseStopwordUpsert,
    service: TypesenseStopwordServiceDep,
    current_user: AdminUserDep,
) -> TypesenseStopwordSet:
    logger.info(
        f"Upsert набора стоп-слов '{name}' | admin_id={current_user['id']}"
    )
    try:
        return await service.upsert(
            name,
            body.model_dump(exclude_none=True),
            updated_by=current_user["id"] or None,
        )
    except TypesensePushError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@router.delete(
    "/typesense/stopwords/{name}",
    summary="Удалить набор стоп-слов Typesense",
)
async def delete_typesense_stopwords(
    name: str,
    service: TypesenseStopwordServiceDep,
    current_user: AdminUserDep,
) -> dict:
    logger.info(
        f"Удаление набора стоп-слов '{name}' | admin_id={current_user['id']}"
    )
    if not await service.delete(name):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Набор стоп-слов '{name}' не найден",
        )
    return {"deleted": name}


# ─── Search Presets ────────────────────────────────────────────────────────────

@router.get(
    "/typesense/presets",
    response_model=SearchPresetListResponse,
    summary="Список пресетов поиска (БД и/или Typesense)",
    description=(
        "source=both (по умолчанию) объединяет БД и Typesense с флагами "
        "in_db/in_typesense/values_match — чтобы видеть расхождения. "
        "source=db — только БД, source=typesense — только Typesense."
    ),
)
async def list_search_presets(
    service: SearchPresetServiceDep,
    current_user: AdminUserDep,
    source: str = Query("both", pattern="^(both|db|typesense)$"),
) -> SearchPresetListResponse:
    rows = await service.list_presets(source=source)
    return SearchPresetListResponse(presets=rows)


@router.get(
    "/typesense/presets/{name}",
    response_model=SearchPresetRow,
    summary="Один пресет из БД",
)
async def get_search_preset(
    name: str,
    service: SearchPresetServiceDep,
    current_user: AdminUserDep,
) -> SearchPresetRow:
    row = await service.get(name)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"Пресет '{name}' не найден")
    return SearchPresetRow(name=row["name"], value=row["value"], in_db=True)


@router.put(
    "/typesense/presets/{name}",
    response_model=SearchPresetRow,
    summary="Создать/обновить пресет (БД + Typesense)",
)
async def upsert_search_preset(
    name: str,
    body: SearchPresetUpsert,
    service: SearchPresetServiceDep,
    current_user: AdminUserDep,
) -> SearchPresetRow:
    logger.info(f"Upsert пресета '{name}' | admin_id={current_user['id']}")
    try:
        row = await service.upsert(
            name,
            # exclude_none — иначе незаполненные sort_by/facet_by/filter_by уедут
            # в Typesense как явный null, и он ответит 400 на каждый поиск по пресету.
            body.value.model_dump(exclude_none=True),
            updated_by=current_user["id"] or None,
        )
    except TypesensePushError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))
    return SearchPresetRow(name=row["name"], value=row["value"], in_db=True)


@router.delete(
    "/typesense/presets/{name}",
    summary="Удалить пресет (БД + Typesense)",
)
async def delete_search_preset(
    name: str,
    service: SearchPresetServiceDep,
    current_user: AdminUserDep,
) -> dict:
    logger.info(f"Удаление пресета '{name}' | admin_id={current_user['id']}")
    await service.delete(name)
    return {"deleted": name}


@router.post(
    "/typesense/presets/import",
    response_model=PresetSyncResponse,
    summary="Синхронизировать БД из Typesense",
)
async def import_search_presets(
    service: SearchPresetServiceDep,
    current_user: AdminUserDep,
    delete_missing: bool = Query(
        False,
        description="Удалить из БД пресеты, которых нет в Typesense",
    ),
) -> PresetSyncResponse:
    logger.info(
        f"Синхронизация БД из Typesense | admin_id={current_user['id']} "
        f"delete_missing={delete_missing}"
    )
    return await service.import_from_typesense(delete_missing=delete_missing)


@router.post(
    "/typesense/presets/resync",
    response_model=PresetSyncResponse,
    summary="Синхронизировать Typesense из БД",
)
async def resync_search_presets(
    service: SearchPresetServiceDep,
    current_user: AdminUserDep,
    delete_missing: bool = Query(
        False,
        description="Удалить из Typesense пресеты, которых нет в БД",
    ),
) -> PresetSyncResponse:
    logger.info(
        f"Синхронизация Typesense из БД | admin_id={current_user['id']} "
        f"delete_missing={delete_missing}"
    )
    return await service.resync(delete_missing=delete_missing)


# ─── Typesense Synonyms ──────────────────────────────────────────────────────

@router.get(
    "/typesense/synonyms/{collection}",
    response_model=TypesenseSynonymListResponse,
    summary="Список синонимов коллекции из БД и/или Typesense",
)
async def list_typesense_synonyms(
    collection: TypesenseCollectionDep,
    service: TypesenseSynonymServiceDep,
    current_user: AdminUserDep,
    source: str = Query("both", pattern="^(both|db|typesense)$"),
) -> TypesenseSynonymListResponse:
    rows = await service.list_synonyms(collection, source=source)
    return TypesenseSynonymListResponse(synonyms=rows)


@router.post(
    "/typesense/synonyms/{collection}/sync",
    response_model=TypesenseSynonymSyncResponse,
    summary="Синхронизировать синонимы с выбором источника истины",
)
async def sync_typesense_synonyms(
    collection: TypesenseCollectionDep,
    body: TypesenseSynonymSyncRequest,
    service: TypesenseSynonymServiceDep,
    current_user: AdminUserDep,
) -> TypesenseSynonymSyncResponse:
    logger.info(
        f"Синхронизация синонимов | admin_id={current_user['id']} "
        f"collection={collection} source={body.source} "
        f"delete_missing={body.delete_missing}"
    )
    return await service.sync(
        collection,
        source=body.source,
        delete_missing=body.delete_missing,
    )


@router.get(
    "/typesense/synonyms/{collection}/{name}",
    response_model=TypesenseSynonymRow,
    summary="Один набор синонимов из БД",
)
async def get_typesense_synonym(
    collection: TypesenseCollectionDep,
    name: str,
    service: TypesenseSynonymServiceDep,
    current_user: AdminUserDep,
) -> TypesenseSynonymRow:
    row = await service.get(collection, name)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Синоним '{name}' в коллекции '{collection}' не найден",
        )
    return TypesenseSynonymRow(**row, in_db=True)


@router.put(
    "/typesense/synonyms/{collection}/{name}",
    response_model=TypesenseSynonymRow,
    summary="Создать или обновить набор синонимов в БД и Typesense",
)
async def upsert_typesense_synonym(
    collection: TypesenseCollectionDep,
    name: str,
    body: TypesenseSynonymUpsert,
    service: TypesenseSynonymServiceDep,
    current_user: AdminUserDep,
) -> TypesenseSynonymRow:
    logger.info(
        f"Upsert синонима '{name}' | admin_id={current_user['id']} "
        f"collection={collection}"
    )
    try:
        row = await service.upsert(
            collection,
            name,
            body.value.model_dump(exclude_none=True),
            updated_by=current_user["id"] or None,
        )
    except TypesensePushError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    return TypesenseSynonymRow(**row, in_db=True)


@router.delete(
    "/typesense/synonyms/{collection}/{name}",
    summary="Удалить набор синонимов из БД и Typesense",
)
async def delete_typesense_synonym(
    collection: TypesenseCollectionDep,
    name: str,
    service: TypesenseSynonymServiceDep,
    current_user: AdminUserDep,
) -> dict:
    logger.info(
        f"Удаление синонима '{name}' | admin_id={current_user['id']} "
        f"collection={collection}"
    )
    await service.delete(collection, name)
    return {"deleted": name, "collection": collection}


@router.put(
    "/typesense/synonym-sets/{set_name}/items/{name}",
    response_model=TypesenseSynonymRow,
    summary="Обновить элемент произвольного synonym set в Typesense",
)
async def upsert_typesense_synonym_set_item(
    set_name: str,
    name: str,
    body: TypesenseSynonymUpsert,
    service: TypesenseSynonymServiceDep,
    current_user: AdminUserDep,
) -> TypesenseSynonymRow:
    logger.info(
        f"Upsert synonym set item | admin_id={current_user['id']} "
        f"set={set_name} item={name}"
    )
    return await service.upsert_set_item(
        set_name, name, body.value.model_dump(exclude_none=True)
    )


@router.delete(
    "/typesense/synonym-sets/{set_name}/items/{name}",
    summary="Удалить элемент из произвольного synonym set в Typesense",
)
async def delete_typesense_synonym_set_item(
    set_name: str,
    name: str,
    service: TypesenseSynonymServiceDep,
    current_user: AdminUserDep,
) -> dict:
    logger.info(
        f"Delete synonym set item | admin_id={current_user['id']} "
        f"set={set_name} item={name}"
    )
    await service.delete_set_item(set_name, name)
    return {"deleted": name, "set_name": set_name}


@router.post(
    "/typesense/synonym-sets/{set_name}/collections/{collection}",
    summary="Привязать synonym set к коллекции Typesense",
)
async def bind_typesense_synonym_set(
    set_name: str,
    collection: TypesenseCollectionDep,
    service: TypesenseSynonymServiceDep,
    current_user: AdminUserDep,
) -> dict:
    logger.info(
        f"Bind synonym set | admin_id={current_user['id']} "
        f"set={set_name} collection={collection}"
    )
    synonym_sets = await service.set_collection_link(
        set_name, collection, linked=True
    )
    return {
        "set_name": set_name,
        "collection": collection,
        "linked": True,
        "synonym_sets": synonym_sets,
    }


@router.delete(
    "/typesense/synonym-sets/{set_name}/collections/{collection}",
    summary="Отвязать synonym set от коллекции Typesense",
)
async def unbind_typesense_synonym_set(
    set_name: str,
    collection: TypesenseCollectionDep,
    service: TypesenseSynonymServiceDep,
    current_user: AdminUserDep,
) -> dict:
    logger.info(
        f"Unbind synonym set | admin_id={current_user['id']} "
        f"set={set_name} collection={collection}"
    )
    synonym_sets = await service.set_collection_link(
        set_name, collection, linked=False
    )
    return {
        "set_name": set_name,
        "collection": collection,
        "linked": False,
        "synonym_sets": synonym_sets,
    }


@router.get(
    "/visual-search/similarity-threshold",
    response_model=VisualSearchThresholdResponse,
    summary="Получить порог схожести фотопоиска",
)
async def get_visual_search_similarity_threshold(
    service: VisualSearchAdminServiceDep,
    current_user: AdminUserDep,
) -> VisualSearchThresholdResponse:
    return await service.get_similarity_threshold()


@router.put(
    "/visual-search/similarity-threshold",
    response_model=VisualSearchThresholdResponse,
    summary="Изменить порог схожести фотопоиска",
)
async def update_visual_search_similarity_threshold(
    body: VisualSearchThresholdUpdateRequest,
    service: VisualSearchAdminServiceDep,
    current_user: AdminUserDep,
) -> VisualSearchThresholdResponse:
    return await service.update_similarity_threshold(
        similarity_threshold_percent=body.similarity_threshold_percent,
        admin_id=current_user.get("id"),
    )


@router.get(
    "/payments/settings",
    response_model=PaymentSettingsResponse,
    summary="Получить настройки пополнения баланса",
)
async def get_payment_settings(
    service: PaymentsAdminServiceDep,
    current_user: AdminUserDep,
) -> PaymentSettingsResponse:
    return await service.get_settings()


@router.put(
    "/payments/settings",
    response_model=PaymentSettingsResponse,
    summary="Изменить минимальную сумму пополнения",
)
async def update_payment_settings(
    body: PaymentSettingsUpdateRequest,
    service: PaymentsAdminServiceDep,
    current_user: AdminUserDep,
) -> PaymentSettingsResponse:
    # Обновление частичное — логируем только реально переданные поля,
    # иначе в логе появляется «-> None» для нетронутой настройки.
    changes = []
    if body.topup_min_kopecks is not None:
        changes.append(f"минимум -> {body.topup_min_kopecks} коп.")
    if body.topup_enabled is not None:
        changes.append(
            f"пополнение -> {'включено' if body.topup_enabled else 'выключено'}"
        )
    logger.info(
        f"Настройки пополнения: {', '.join(changes)} "
        f"| admin_id={current_user['id']}"
    )
    return await service.update_settings(body, admin_id=current_user.get("id"))


# ─── Invite Codes ──────────────────────────────────────────────────────────────

@router.post(
    "/invite-codes",
    response_model=list[InviteCodeResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Создать инвайт-коды",
    description=(
        "Генерирует один или несколько инвайт-кодов за один запрос. "
        "Токены создаются автоматически и возвращаются в ответе — сохраните их, повторно получить нельзя.\n\n"
        "**target_type** — тип пользователя: `specialist` (по умолчанию) или `company`\n\n"
        "**role** — роль специалиста (`expert` / `master`), обязательна для `specialist`, запрещена для `company`\n\n"
        "**company_name** — необязательное название компании.\n\n"
        "**count** — количество кодов (от 1 до 100, по умолчанию 1)."
    ),
)
async def create_invite_codes(
    body: InviteCodeCreate,
    service: InviteCodeServiceDep,
    current_user: AdminUserDep,
) -> list[InviteCodeResponse]:
    results = await service.create_invite_codes(body.target_type, body.role, body.company_name, body.count)
    return [InviteCodeResponse(**r) for r in results]


@router.get(
    "/invite-codes",
    summary="Список инвайт-кодов по компаниям",
    description=(
        "Возвращает все инвайт-коды, сгруппированные по компаниям. "
        "Ключи — названия компаний, значения — массивы кодов. "
        "Коды без привязки к компании находятся под ключом `\"без компании\"`.\n\n"
        "Поле `is_used` показывает, был ли код применён. "
        "Поле `used_at` — дата применения (null если ещё не использован)."
    ),
)
async def list_invite_codes(
    service: InviteCodeServiceDep,
    current_user: AdminUserDep,
) -> dict:
    return await service.list_invite_codes_grouped()


@router.delete(
    "/invite-codes/{code_id}",
    status_code=status.HTTP_200_OK,
    summary="Удалить инвайт-код",
    description=(
        "Удаляет инвайт-код по его `id`. "
        "Можно удалять как неиспользованные, так и уже использованные коды. "
        "Возвращает `404`, если код с таким `id` не найден."
    ),
)
async def delete_invite_code(
    code_id: int,
    service: InviteCodeServiceDep,
    current_user: AdminUserDep,
) -> dict:
    msg = await service.delete_invite_code(code_id)
    return {"status": "success", "message": msg}


# ─── Category Suggestions ─────────────────────────────────────────────────────

@router.get(
    "/categories/suggestions",
    response_model=list[CategorySuggestionResponse],
    summary="Список предложенных категорий",
    description="Возвращает все неверифицированные категории, предложенные компаниями.",
)
async def list_category_suggestions(
    service: CategoryServiceDep,
    current_user: AdminUserDep,
) -> list[CategorySuggestionResponse]:
    rows = await service.get_suggestions()
    return [CategorySuggestionResponse(**r) for r in rows]


@router.post(
    "/categories/{category_id}/approve",
    summary="Одобрить предложенную категорию",
    description=(
        "Устанавливает `is_verified=true`. Категория становится публичной, "
        "все компании могут её использовать. Товары в категории проходят стандартную проверку видимости."
    ),
)
async def approve_category(
    category_id: int,
    service: CategoryServiceDep,
    body: CategoryApproveRequest = None,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user: AdminUserDep = None,
) -> dict:
    parent_id = body.parent_id if body else None
    # Сервисный токен приходит синтетическим админом с id 0, а verified_by_user_id
    # ссылается на mydb.users: ноль ронял одобрение по внешнему ключу (500).
    # Машина подтвердила — пользователя нет, журнал подписан «service».
    verified_by = None if current_user.get("service") else current_user["id"]
    try:
        result = await service.approve_category(
            category_id, verified_by, pool, parent_id=parent_id, actor=audit_actor(current_user),
        )
    except CategoryCyclicReference as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    if not result:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Категория не найдена или уже верифицирована",
        )
    logger.info(
        f"Категория одобрена | category_id={category_id} admin_id={current_user['id']}"
    )
    return {"status": "success", "category": result}


@router.post(
    "/categories/{category_id}/reject",
    summary="Отклонить предложенную категорию",
    description=(
        "Переносит все карточки товара из отклонённого предложения в указанную категорию "
        "(`redirect_to_category_id`), затем удаляет предложение. Обратимо: операция "
        "заводит запись объединения, откат — `/categories/merges/{merge_id}/revert`. "
        "Отклонять можно только непроверенные предложения; проверенную категорию "
        "каталога объединяют через `/categories/{id}/merge`. "
        "`products_moved` — карточки товара (`productgroup`), а не отдельные варианты."
    ),
)
async def reject_category(
    category_id: int,
    body: CategoryRejectRequest,
    service: CategoryServiceDep,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user: AdminUserDep = None,
) -> dict:
    try:
        # Счёт идёт по товарным ГРУППАМ (карточкам): обратимое объединение
        # двигает productgroup, а не отдельные товары. Имя поля в ответе
        # историческое — фронт показывает его как «карточки товара».
        group_ids = await service.reject_category(
            category_id, body.redirect_to_category_id, pool,
            actor=audit_actor(current_user),
        )
    except CategoryCyclicReference as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except CategoryMergeConflict as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

    logger.info(
        f"Предложение отклонено | category_id={category_id} "
        f"redirect_to={body.redirect_to_category_id} "
        f"product_groups_moved={len(group_ids)} admin_id={current_user['id']}"
    )
    return {
        "status": "success",
        "products_moved": len(group_ids),
        "redirect_to_category_id": body.redirect_to_category_id,
    }


@router.post(
    "/categories/{category_id}/reject-and-create",
    summary="Отклонить категорию, создать новую и перенаправить товары",
    description=(
        "Создаёт новую верифицированную категорию, переносит все товары из отклонённой "
        "в новую категорию, затем удаляет отклонённую."
    ),
)
async def reject_and_create_category(
    category_id: int,
    body: CategoryRejectAndCreateRequest,
    service: CategoryServiceDep,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user: AdminUserDep = None,
) -> dict:
    try:
        result = await service.reject_and_create_category(
            category_id, body.name, body.parent_id, body.sort_order, current_user["id"], pool
        )
    except CategoryCyclicReference as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except CategoryExists as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

    logger.info(
        f"Категория отклонена с созданием новой | rejected_id={category_id} "
        f"new_category_id={result['new_category']['id']} "
        f"products_moved={result['products_moved']} admin_id={current_user['id']}"
    )
    return result


# ─── Category Merge (обратимое объединение) ─────────────────────────────────────

@router.post(
    "/categories/{category_id}/merge",
    summary="Объединить категорию в целевую (обратимо)",
    description=(
        "Переносит все карточки товара из категории-источника в целевую (`target_id`) и "
        "удаляет источник. Для отката запись объединения хранит снимок источника — "
        "строку категории, привязки комнат и характеристик, — поэтому объединение "
        "можно бессрочно откатить через `/categories/merges/{merge_id}/revert`. "
        "Источник с подкатегориями не объединяется: сначала перенесите или объедините их."
    ),
)
async def merge_category(
    category_id: int,
    body: CategoryMergeRequest,
    service: CategoryServiceDep,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user: AdminUserDep = None,
) -> dict:
    actor = audit_actor(current_user)
    try:
        result = await service.merge_category(
            source_id=category_id, target_id=body.target_id, actor=actor, pool=pool,
        )
    except CategoryCyclicReference as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except CategoryMergeConflict as e:
        # Встречное объединение по тем же категориям: состояние, а не запрос.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

    logger.info(
        f"Категории объединены | source_id={category_id} target_id={body.target_id} "
        f"merge_id={result['merge_id']} "
        f"product_groups_moved={len(result['product_group_ids'])} admin_id={current_user['id']}"
    )
    return {
        "status": "success",
        "merge_id": result["merge_id"],
        "product_group_ids": result["product_group_ids"],
        "room_ids": result["room_ids"],
    }


@router.post(
    "/categories/merges/{merge_id}/revert",
    summary="Откатить объединение категорий",
    description=(
        "Воссоздаёт категорию-источник из снимка (тот же id, имя, место в дереве, "
        "привязки комнат и характеристики), возвращает ей переехавшие товарные группы "
        "(или отправляет их в третью категорию, если задан `target_id` — она обязана быть "
        "верифицированной) и помечает объединение как откаченное. Заодно возвращает "
        "папки импортёра, перенацеленные этим объединением."
    ),
)
async def revert_category_merge(
    merge_id: int,
    service: CategoryServiceDep,
    pool: asyncpg.Pool = Depends(get_db_pool),
    body: CategoryMergeRevertRequest | None = None,
    current_user: AdminUserDep = None,
) -> dict:
    actor = audit_actor(current_user)
    retarget_id = body.target_id if body else None
    try:
        result = await service.revert_merge(merge_id, actor, pool, retarget_id=retarget_id)
    except CategoryCyclicReference as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except CategoryExists as e:
        # Имя источника заняли, пока объединение жило. Это конфликт состояния,
        # а не ошибка запроса: тем же 409 отвечают создание и переименование.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

    logger.info(
        f"Объединение откачено | merge_id={merge_id} restored_to={result['restored_to']} "
        f"product_groups_moved={len(result['product_group_ids'])} "
        f"import_mappings={result.get('import_mappings')} admin_id={current_user['id']}"
    )
    # Поимённо, а не `**result`: служебное (откуда забирали группы, id папок
    # импортёра) нужно сервису, а не экрану. `import_mappings` — исход возврата
    # папок: он идёт по HTTP уже после коммита и умеет не удаться, а экран
    # обязан сказать об этом, иначе ближайший импорт тихо вернёт товары в цель.
    return {
        "status": "success",
        "restored_to": result["restored_to"],
        "source_id": result["source_id"],
        "product_group_ids": result["product_group_ids"],
        "room_ids": result["room_ids"],
        "import_mappings": result.get("import_mappings", "none"),
    }



@router.post(
    "/categories/merges/{merge_id}/import-mappings/retry",
    summary="Повторить возврат папок импортёра после отката",
    description=(
        "Для откатов, где папки поставщиков остались на целевой категории "
        "(`pending_import_mappings=true`). Если папки известны — повторяет вызов в "
        "импортёр; вызов идемпотентен, так что перенацеленные вручную папки он не "
        "трогает и вопрос всё равно закрывает. Если папки неизвестны — просто "
        "отмечает, что админ разобрался. Отвечает 503, когда импортёр снова молчит."
    ),
)
async def retry_merge_import_mappings(
    merge_id: int,
    service: CategoryServiceDep,
    current_user: AdminUserDep,
) -> dict:
    try:
        outcome = await service.retry_import_mappings(merge_id)
    except CategoryNotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except CategoryCyclicReference as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except ImporterUnavailable as e:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e))

    logger.info(
        f"Папки импортёра закрыты | merge_id={merge_id} outcome={outcome} "
        f"admin_id={current_user['id']}"
    )
    return {"status": "success", "import_mappings": outcome}


@router.get(
    "/categories/merges",
    summary="Список объединений категорий",
    description=(
        "Возвращает операции объединения категорий. По умолчанию — активные (`status=active`). "
        "С `pending_import_mappings=true` — откаченные объединения, чьи папки импортёра не "
        "вернулись (импортёр не ответил на обратный вызов); их нужно перенацелить вручную, "
        "иначе ближайший импорт уведёт товары обратно в цель. Этот срез перекрывает `status`."
    ),
)
async def list_category_merges(
    service: CategoryServiceDep,
    current_user: AdminUserDep,
    status_filter: str | None = Query("active", alias="status"),
    pending_import_mappings: bool = Query(False),
) -> list[dict]:
    return await service.list_merges(
        status=status_filter, pending_import_mappings=pending_import_mappings
    )


@router.get(
    "/categories/audit",
    response_model=list[CategoryAuditEntry],
    summary="Лента аудита операций каталога",
    description=(
        "Человекочитаемая история операций над категориями (создание/одобрение/объединение/"
        "откат/удаление) с указанием актора (admin / ai / service). Новые записи сверху."
    ),
)
async def list_category_audit(
    service: CategoryServiceDep,
    current_user: AdminUserDep,
    actor: str | None = Query(None),
    category_id: int | None = Query(None),
    limit: int = Query(100, le=500),
) -> list[CategoryAuditEntry]:
    rows = await service.list_audit(actor=actor, category_id=category_id, limit=limit)
    return [CategoryAuditEntry(**r) for r in rows]


@router.get(
    "/catalog/overview",
    response_model=CatalogOverviewResponse,
    summary="Обзор каталога или ветки категории",
    description=(
        "Товары ветки по компаниям: сколько, средний балл заполненности, цены и внимание "
        "за 30 дней. Без `category_id` — весь каталог. Считаются опубликованные живые товары, "
        "балл и пробелы только по оценённым; нет оценённых — `average: null`."
    ),
)
async def get_catalog_overview(
    service: CatalogOverviewServiceDep,
    current_user: AdminUserDep,
    category_id: int | None = Query(None),
) -> dict:
    try:
        return await service.overview(category_id)
    except CategoryNotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


# ─── Projects (admin view) ─────────────────────────────────────────────────────

@router.get(
    "/projects/{project_id}",
    response_model=ProjectDetailResponse,
    summary="Карточка любого проекта (без ограничений)",
    description="Возвращает полную карточку проекта независимо от статуса (черновик, неактивный и т.д.).",
)
async def admin_get_project(
    project_id: int,
    service: ProjectServiceDep,
    current_user: AdminUserDep,
) -> dict:
    try:
        return await service.admin_get_project(project_id)
    except ProjectNotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


# ─── Products (admin view) ─────────────────────────────────────────────────────

@router.post(
    "/products",
    response_model=ProductCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Создать товар от имени администратора",
    description=(
        "Создаёт товар через admin API. Доступно только пользователям с ролью `admin` "
        "или сервисному вызову с корректным `X-Service-Token`."
    ),
)
async def admin_create_product(
    product: AdminProductCreate,
    service: ProductServiceDep,
    current_user: AdminUserDep,
) -> dict:
    logger.info(
        "Admin product create requested | admin_id=%s product_group_id=%s sku=%s",
        current_user["id"],
        product.product_group_id,
        product.sku,
    )
    product_payload = ProductCreate(**product.model_dump(exclude={"company_id"}))
    return await service.create_product_as_admin(product_payload, product.company_id, current_user)


@router.get(
    "/products/{product_id}",
    response_model=ProductResponse,
    summary="Карточка любого товара (без ограничений)",
    description="Возвращает полную карточку товара независимо от статуса публикации, включая все варианты группы.",
)
async def admin_get_product(
    product_id: int,
    service: ProductServiceDep,
    current_user: AdminUserDep,
) -> dict:
    try:
        return await service.get_product_by_id(product_id, active_variants_only=False)
    except ProductNotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.get(
    "/products/{product_id}/quality",
    response_model=ProductQualityResponse,
    summary="Балл заполненности товара и средний по его категории",
    description=(
        "Балл, из чего он сложился (очки и максимум каждой составляющей) и средний балл "
        "по ветке категории товара. Товар ещё не оценён — `score: null` и пустой разбор. "
        "`current` — балл по карточке, как она лежит сейчас, и факты, из которых он вышел: "
        "сохранённый пишется после правки и раз в сутки и может отстать."
    ),
)
async def admin_get_product_quality(
    product_id: int,
    service: CatalogOverviewServiceDep,
    current_user: AdminUserDep,
) -> dict:
    try:
        return await service.product_quality(product_id)
    except ProductNotFound as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


# ─── Registration Stats ────────────────────────────────────────────────────────

@router.get(
    "/stats/registrations",
    response_model=AdminRegistrationStatsResponse,
    summary="Статистика новых регистраций",
    description=(
        "Возвращает количество новых специалистов и компаний за сегодня и за последние 7 дней.\n\n"
        "**today** — зарегистрировались начиная с 00:00 текущего дня.\n\n"
        "**week** — зарегистрировались за последние 7 дней включая сегодня."
    ),
)
async def get_registration_stats(
    service: AdminAnalyticsServiceDep,
    current_user: AdminUserDep,
) -> AdminRegistrationStatsResponse:
    data = await service.get_registration_stats()
    return AdminRegistrationStatsResponse(**data)


# ─── DaData: расход дневного лимита ────────────────────────────────────────────

@router.get(
    "/stats/dadata",
    response_model=DadataUsageResponse,
    summary="Расход дневного лимита DaData",
    description=(
        "Сколько запросов к DaData истрачено сегодня и сколько даёт тариф.\n\n"
        "Когда лимит кончается, подсказки адресов и городов отвечают 503 "
        "«сервис адресов недоступен» — и на сайте, и в приложении. Ручка нужна, "
        "чтобы увидеть это заранее.\n\n"
        "**used**, **left** и **date** могут быть `null` — значит расход "
        "спросить не удалось, и почему, сказано в **reason**. Ноль вместо "
        "`null` здесь читался бы как «лимит не тратили»."
    ),
)
async def get_dadata_usage(current_user: AdminUserDep) -> DadataUsageResponse:
    # Настройки импортируются на месте — так же, как в проверке сервисного
    # токена выше: модульный импорт `settings` в этот роутер не заведён.
    from app.config import settings

    limit = settings.DADATA_DAILY_FREE_LIMIT
    warn_at = int(limit * settings.DADATA_QUOTA_WARN_RATIO)

    status = await fetch_daily_usage_status()
    if status.usage is None:
        return DadataUsageResponse(
            limit=limit,
            warn_at=warn_at,
            reason=status.reason or "DaData не ответила на запрос расхода",
        )

    usage = status.usage
    used = usage.total
    return DadataUsageResponse(
        date=usage.date or None,
        used=used,
        left=max(0, limit - used),
        limit=limit,
        warn_at=warn_at,
        services=usage.services,
    )


# ─── Yandex Cloud: баланс платёжного аккаунта ──────────────────────────────────

@router.get(
    "/stats/yandex-cloud",
    response_model=YandexCloudBalanceResponse,
    summary="Баланс Yandex Cloud",
    description=(
        "Сколько денег осталось на платёжном аккаунте Yandex Cloud, где лежат "
        "фото и видео.\n\n"
        "**balance** может быть `null` — значит баланс спросить не удалось, и "
        "почему, сказано в **reason**. Ноль вместо `null` здесь читался бы как "
        "«деньги кончились».\n\n"
        "**low** — баланс ниже **warn_below**; ниже того же порога уходит push."
    ),
)
async def get_yandex_cloud_balance(current_user: AdminUserDep) -> YandexCloudBalanceResponse:
    from app.config import settings

    warn_below = settings.YANDEX_CLOUD_BALANCE_WARN_RUB
    try:
        account = await yandex_cloud.fetch_billing_balance()
    except yandex_cloud.YandexCloudError as e:
        return YandexCloudBalanceResponse(warn_below=warn_below, reason=str(e))

    return YandexCloudBalanceResponse(
        balance=account.balance,
        currency=account.currency,
        warn_below=warn_below,
        low=account.balance < warn_below,
        account_name=account.name or None,
        active=account.active,
    )


# ─── Password Reset Tokens ─────────────────────────────────────────────────────

def get_password_reset_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> PasswordResetService:
    return PasswordResetService(
        PasswordResetRepository(pool),
        UserRepository(pool),
    )

PasswordResetServiceDep = Annotated[PasswordResetService, Depends(get_password_reset_service)]


@router.post(
    "/users/{user_id}/password-reset-token",
    response_model=PasswordResetTokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Получить или создать токен сброса пароля для пользователя",
    description=(
        "Если у пользователя уже есть неиспользованный и не истёкший токен — возвращает его. "
        "Иначе создаёт новый UUID-токен, действительный 24 часа.\n\n"
        "**force_regenerate=true** — удаляет существующий активный токен и выдаёт новый "
        "(старая ссылка немедленно инвалидируется).\n\n"
        "Администратор передаёт токен пользователю любым удобным способом. "
        "Пользователь использует его через `POST /api/auth/reset-password`."
    ),
)
async def create_password_reset_token(
    user_id: int,
    service: PasswordResetServiceDep,
    current_user: AdminUserDep,
    body: PasswordResetTokenRequest = None,
) -> PasswordResetTokenResponse:
    force = body.force_regenerate if body else False
    row = await service.create_reset_token(user_id, current_user, force_regenerate=force)
    return PasswordResetTokenResponse(
        token=str(row["token"]),
        user_id=row["user_id"],
        created_at=row["created_at"],
        expires_at=row["expires_at"],
    )


# ─── Привязка почты ────────────────────────────────────────────────────────────

def get_email_change_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
    redis: SafeRedis = Depends(get_redis),
) -> EmailChangeService:
    return EmailChangeService(UserRepository(pool), redis)

EmailChangeServiceDep = Annotated[EmailChangeService, Depends(get_email_change_service)]


@router.put(
    "/users/{user_id}/email",
    response_model=AdminEmailBindResponse,
    status_code=status.HTTP_200_OK,
    summary="Привязать почту к аккаунту пользователя",
    description=(
        "Записывает адрес в аккаунт сразу, без кода подтверждения и без письма: "
        "владение ящиком подтверждает не человек, а решение администратора.\n\n"
        "Годится и для первой привязки (у части аккаунтов почта не задана — "
        "регистрация шла по логину и паролю), и для замены уже привязанного адреса.\n\n"
        "Адрес, совпадающий с текущим, принимается и ничего не меняет. Занятый "
        "другим живым аккаунтом — отказ `409`, потому что почта служит логином.\n\n"
        "Отвязать почту этой ручкой нельзя: у аккаунта без имени пользователя она "
        "остаётся единственным способом войти."
    ),
)
async def bind_user_email(
    user_id: int,
    body: AdminEmailBindRequest,
    service: EmailChangeServiceDep,
    current_user: AdminUserDep,
) -> AdminEmailBindResponse:
    email = await service.set_by_admin(user_id, body.email, current_user)
    return AdminEmailBindResponse(user_id=user_id, email=email)
