"""
Внутренний роутер для межсервисного взаимодействия.

Эндпоинты защищены заголовком X-Admin-Token.
Не предназначены для публичного использования.
"""
import asyncpg
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, status
from pydantic import BaseModel

from app.config import settings
from app.database import get_db_pool
from app.models import (
    ProductExistingSkusRequest,
    ProductExistingSkusResponse,
    ProductFinalizeRequest,
    ProductFinalizeSummary,
    ProductImagesBatchRequest,
    ProductPublishIfReadyRequest,
    ProductPublishIfReadyResponse,
    ProductUpsertBatchRequest,
    ProductUpsertBatchResponse,
    ProductUpsertResultItem,
    RoomCategoryBatchRequest,
    RoomCategoryIdsResponse,
    RoomCategorySetRequest,
    RoomResponse,
)
from app.models.catalog_attributes import CatalogSpec
from app.models.catalog_export import ExportPageRequest, ExportPageResponse
from app.models.products import (
    ImportJobReport,
    ProductReindexRequest,
    ProductReindexResponse,
)
from app.models.video_posts import (
    VideoPostCompleteRequest,
    VideoPostFailRequest,
    VideoPostHeartbeatRequest,
)
from app.redis import SafeRedis, get_redis
from app.repositories.catalog_export import CatalogExportRepository
from app.repositories.categories import CategoryRepository
from app.repositories.companies import CompanyRepository
from app.repositories.products import ProductRepository
from app.repositories.rooms import RoomRepository
from app.repositories.video_posts import VideoPostRepository
from app.services.catalog_export import CatalogExportService
from app.services.categories import CategoryService
from app.services.feed.loops import refresh_company_product_quality_logged
from app.services.import_products import ProductImportService
from app.services.rooms import RoomService
from app.typesense.sync import (
    fetch_and_upsert_video_post,
    plan_company_products_reindex,
    reindex_company_product_ids,
    resync_company_products,
    resync_projects_with_company_products,
    schedule,
)
from app.utils.logging import get_logger
from app.utils.token_compare import tokens_match

router = APIRouter(prefix="/internal", tags=["Internal"])
# Rooms-ручки доступны под /api/internal (подключаются в main.py с prefix="/api"),
# в отличие от import-ручек, которые остаются на /internal для catalog-importer.
rooms_router = APIRouter(prefix="/internal", tags=["Internal"])
logger = get_logger("routers.internal")


class ResyncProductsRequest(BaseModel):
    company_id: int
    deleted_ids: list[int] = []


_ACCOUNT_DELETED_DETAIL = "Аккаунт компании удалён: импорт остановлен"


async def import_company_state(pool: asyncpg.Pool, company_id: int) -> str:
    return await CompanyRepository(pool).import_state(company_id)


async def _refuse_deleted_company(pool: asyncpg.Pool, company_id: int) -> None:
    """Импорт компании с удалённым аккаунтом не принимается.

    Фиды такой компании импортёр останавливает сам (api-server просит об этом
    при удалении аккаунта, `clients/catalog_importer.py`), но просьба могла не
    дойти, а задача — уже идти в момент удаления. Здесь вторая линия: импорт
    воскрешает товары, с которых удаление сняло публикацию, и заново приносит в
    бакет фото, которые оно стёрло, — пропускать его нельзя ни в месяц на
    восстановление, ни после.

    409, а не 404: для импортёра любой 4xx — окончательный отказ задачи (не
    повтор), а в журнале задач текст должен говорить, что случилось с
    аккаунтом, а не что «что-то не найдено». Несуществующая компания сюда не
    относится и идёт дальше как раньше.
    """
    if await import_company_state(pool, company_id) == "deleted":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_ACCOUNT_DELETED_DETAIL)


def _require_admin_token(x_admin_token: str = Header(default="")) -> None:
    if not tokens_match(x_admin_token, settings.ADMIN_TOKEN):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


@router.get(
    "/catalog-spec",
    response_model=CatalogSpec,
    summary="Спецификация характеристик по листьям каталога",
    description=(
        "Что нейронка обязана найти в карточке товара и какими словами про это "
        "отвечать: характеристика, вид, единица измерения, словарь допустимых "
        "значений. Отдаются только листья — товары лежат там, и набор листа уже "
        "собран с учётом наследования от предков. Пустой `values` у enum "
        "означает, что словарь ещё не написан. Требует заголовок X-Admin-Token."
    ),
)
async def get_catalog_spec(
    pool: asyncpg.Pool = Depends(get_db_pool),
    redis: SafeRedis = Depends(get_redis),
    _: None = Depends(_require_admin_token),
) -> CatalogSpec:
    service = CategoryService(CategoryRepository(pool), redis)
    return await service.get_catalog_spec()


@router.post(
    "/resync-products",
    status_code=202,
    summary="Переиндексировать продукты компании в Typesense",
    description=(
        "Запускает фоновую переиндексацию всех продуктов компании из PostgreSQL в Typesense. "
        "Вызывается сервисом syncdb после успешного импорта. "
        "Требует заголовок X-Admin-Token."
    ),
)
async def resync_products(
    body: ResyncProductsRequest,
    background_tasks: BackgroundTasks,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
) -> dict:
    logger.info(
        "[internal] Запрос на ресинхронизацию продуктов компании %d", body.company_id
    )
    background_tasks.add_task(resync_company_products, pool, body.company_id)
    return {"ok": True, "company_id": body.company_id}


@router.get(
    "/import/companies/{company_id}/access",
    summary="Проверить доступ компании к импорту",
)
async def check_company_import_access(
    company_id: int,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
) -> dict:
    state = await import_company_state(pool, company_id)
    if state == "missing":
        raise HTTPException(status_code=404, detail="Компания не найдена")
    if state == "deleted":
        # 404, а не 403: импортёр читает 403 как «не тот X-Admin-Token», а 404 —
        # как отказ в доступе этой компании, что здесь и нужно. Через эту
        # проверку идут ручная загрузка файла и кнопка «Синхронизировать».
        raise HTTPException(status_code=404, detail=_ACCOUNT_DELETED_DETAIL)
    return {"allowed": True, "company_id": company_id}


@router.post(
    "/import/products/upsert-batch",
    response_model=ProductUpsertBatchResponse,
    summary="Upsert батч товаров для импорта",
)
async def upsert_import_products(
    body: ProductUpsertBatchRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
) -> ProductUpsertBatchResponse:
    await _refuse_deleted_company(pool, body.company_id)
    repo = ProductRepository(pool)
    service = ProductImportService(repo)
    if body.mode == "validate":
        raw = await service.validate_batch(body.company_id, body.products)
    else:
        raw = await service.apply_batch(
            body.company_id, body.products, job=body.job_ref()
        )
    results = {sku: ProductUpsertResultItem(**item) for sku, item in raw.items()}
    return ProductUpsertBatchResponse(results=results)


@router.post(
    "/import/products/export",
    response_model=ExportPageResponse,
    summary="Страница товаров компании для выгрузки в шаблон",
)
async def export_import_products(
    body: ExportPageRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
) -> ExportPageResponse:
    service = CatalogExportService(CatalogExportRepository(pool), CategoryRepository(pool))
    return await service.page(body)


@router.post(
    "/import/products/existing-skus",
    response_model=ProductExistingSkusResponse,
    summary="Check existing import SKUs",
)
async def existing_import_product_skus(
    body: ProductExistingSkusRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
) -> ProductExistingSkusResponse:
    repo = ProductRepository(pool)
    existing = await repo.existing_import_product_skus(body.company_id, body.skus)
    deletable = await repo.count_deletable_products(body.company_id, body.skus)
    return ProductExistingSkusResponse(
        existing_skus=sorted(existing),
        deletable_count=deletable,
    )


@router.post(
    "/import/products/images-batch",
    summary="Прикрепить фото к товарам батчем",
)
async def attach_import_images(
    body: ProductImagesBatchRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
) -> dict:
    await _refuse_deleted_company(pool, body.company_id)
    repo = ProductRepository(pool)
    service = ProductImportService(repo)
    images = [
        {
            "product_id": item.product_id,
            "image_urls": item.image_urls,
            "thumbnail_urls": item.thumbnail_urls,
            "source_urls": item.source_urls,
            "publish": item.publish,
            "new_product": item.new_product,
        }
        for item in body.images
    ]
    changed = await service.attach_images_batch(body.company_id, images, job=body.job_ref())
    return {"ok": True, "processed": len(body.images), "changed_product_ids": changed}


@router.post(
    "/import/products/{product_id}/publish-if-ready",
    response_model=ProductPublishIfReadyResponse,
    summary="Publish an imported product when publication criteria are satisfied",
)
async def publish_import_product_if_ready(
    product_id: int,
    body: ProductPublishIfReadyRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
) -> ProductPublishIfReadyResponse:
    await _refuse_deleted_company(pool, body.company_id)
    repo = ProductRepository(pool)
    service = ProductImportService(repo)
    result = await service.publish_product_if_ready(
        body.company_id,
        product_id,
        body.publish_after_upload,
        job=body.job_ref(),
        new_product=body.new_product,
    )
    return ProductPublishIfReadyResponse(**result)


@router.post(
    "/import/products/finalize",
    response_model=ProductFinalizeSummary,
    summary="Завершить импорт: очистка и ресинк",
)
async def finalize_import(
    body: ProductFinalizeRequest,
    background_tasks: BackgroundTasks,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
) -> ProductFinalizeSummary:
    logger.info(
        "[internal] finalize import payload: %s; all_skus_count=%d; all_skus=%r",
        body.model_dump(),
        len(body.all_skus),
        body.all_skus,
    )
    await _refuse_deleted_company(pool, body.company_id)
    repo = ProductRepository(pool)
    service = ProductImportService(repo)
    summary = await service.finalize(
        body.company_id, body.all_skus, body.delete_missing, job=body.job_ref()
    )
    if body.reindex:
        # Пересчитывает и интерьеры с товарами компании — в самом ресинке.
        background_tasks.add_task(resync_company_products, pool, body.company_id)
    else:
        # Импорт мягко удаляет товары, которых не было в выгрузке, и воскрешает
        # вернувшиеся. Проект с такими товарами в индексе несёт число товаров, и
        # без этого пересчёта оно остаётся прежним до правки самого проекта.
        background_tasks.add_task(resync_projects_with_company_products, pool, body.company_id)
    # Импорт переписал до девятнадцати тысяч карточек: заполненность для ленты
    # считается одним пакетным проходом по компании, а не задачей на товар.
    # Обёртка с логом: как соседние ресинки, ошибка остаётся строкой в логе, а
    # не трейсбеком ASGI без метки.
    background_tasks.add_task(refresh_company_product_quality_logged, pool, body.company_id)
    return ProductFinalizeSummary(**{**summary, "resync_queued": body.reindex})


@router.post(
    "/import/products/reindex",
    response_model=ProductReindexResponse,
    status_code=202,
    summary="Обновить поиск по товарам, которые поменял прогон импорта",
    description=(
        "Импортёр зовёт её один раз, когда задача закончилась целиком — вместе "
        "с фото, если они были. Режим выбирается сразу и возвращается в ответе, "
        "сама переиндексация идёт фоном: пустой список — ничего, до 80% "
        "каталога компании — точечно по этим id (удалённые снимаются; с `rerank` "
        "ещё и позиции в ленте всей компании), больше или `full` — полный "
        "ресинк компании."
    ),
)
async def reindex_import_products(
    body: ProductReindexRequest,
    background_tasks: BackgroundTasks,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
) -> ProductReindexResponse:
    ids = sorted(set(body.product_ids))
    mode = await plan_company_products_reindex(
        pool, body.company_id, len(ids), full=body.full
    )
    logger.info(
        "[internal] reindex import company=%s job=%s products=%d mode=%s",
        body.company_id, body.job_id, len(ids), mode,
    )
    if mode == "full":
        background_tasks.add_task(resync_company_products, pool, body.company_id)
    elif mode == "targeted":
        background_tasks.add_task(
            reindex_company_product_ids, pool, body.company_id, ids, rerank=body.rerank
        )
    return ProductReindexResponse(mode=mode, products=len(ids))


@router.post(
    "/import/jobs/report",
    status_code=202,
    summary="Итог прогона импорта для журнала действий",
    description=(
        "Одна запись журнала на задачу импорта: создано, изменено, скрыто, "
        "ошибок. Импортёр зовёт её в конце каждого apply, включая неудачный. "
        "Ответ ничего не несёт: отчёт не часть импорта, и его сбой задачу не роняет."
    ),
)
async def report_import_job(
    body: ImportJobReport,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
) -> dict:
    await ProductImportService(ProductRepository(pool)).report_job(body)
    return {"ok": True}


# --- Хендофф с транскодер-воркером (ffmpeg, services/video-transcoder) ---
# Воркер не подключается к Postgres напрямую — по образцу catalog-importer,
# который тоже ходит в api-server только по HTTP. Задачу воркер получает не
# отсюда, а из Redis Stream video_posts:transcode_jobs (см. app/video_enqueue.py,
# job кладётся в VideoPostService.confirm_upload); этот роутер — только обратный
# канал отчёта: start -> complete|fail.

@router.post(
    "/video-posts/{video_post_id}/start",
    summary="Отметить начало транскодирования видео",
)
async def start_video_post(
    video_post_id: int,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
):
    repo = VideoPostRepository(pool)
    result = await repo.mark_processing(video_post_id)
    if result is None:
        # mark_processing берёт только 'queued'/'processing' (см. его docstring).
        # Пустой результат — это либо «записи нет», либо «задача уже не в
        # работе»: разные вещи, и воркер реагирует на них одинаково (снять
        # сообщение), но в логах их надо различать, иначе штатный дубль
        # выглядит как потерянная запись.
        existing = await repo.get_by_id_raw(video_post_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Видео-пост не найден")
        raise HTTPException(
            status_code=409,
            detail=f"Задача уже не в работе (status={existing['status']})",
        )
    # Статус ушёл в 'processing' — кабинет автора читает его из Typesense
    # (списочной ручки нет), поэтому индекс обновляем на каждом переходе.
    schedule(fetch_and_upsert_video_post(pool, video_post_id))
    return result


@router.post(
    "/video-posts/{video_post_id}/heartbeat",
    summary="Продлить аренду воркера над задачей транскодирования",
)
async def heartbeat_video_post(
    video_post_id: int,
    body: VideoPostHeartbeatRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
):
    repo = VideoPostRepository(pool)
    result = await repo.touch_heartbeat(video_post_id, body.progress_percent)
    if result is None:
        raise HTTPException(status_code=404, detail="Видео-пост не найден")
    # Прогресс синхронизируем только когда воркер его прислал: heartbeat без
    # progress_percent ничего не меняет в документе, а upsert стоил бы записи
    # в Typesense на каждый удар (раз в 20 с на каждое видео в работе).
    if body.progress_percent is not None:
        schedule(fetch_and_upsert_video_post(pool, video_post_id))
    return result


@router.post(
    "/video-posts/{video_post_id}/complete",
    summary="Отметить транскодирование видео завершённым",
)
async def complete_video_post(
    video_post_id: int,
    body: VideoPostCompleteRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
):
    repo = VideoPostRepository(pool)
    result = await repo.mark_ready(
        video_post_id, duration_seconds=body.duration_seconds,
        poster_url=body.poster_url, hls_master_url=body.hls_master_url,
        width=body.width, height=body.height,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Видео-пост не найден")
    # Fire-and-forget, как везде в проекте — синхронизация с Typesense не
    # должна держать воркер, который просто отчитался об успехе.
    schedule(fetch_and_upsert_video_post(pool, video_post_id))
    return result


@router.post(
    "/video-posts/{video_post_id}/fail",
    summary="Отметить транскодирование видео неудавшимся",
)
async def fail_video_post(
    video_post_id: int,
    body: VideoPostFailRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
):
    repo = VideoPostRepository(pool)
    result = await repo.mark_failed(video_post_id, body.error_message)
    if result is None:
        raise HTTPException(status_code=404, detail="Видео-пост не найден")
    logger.warning(
        "[internal] video_post %d transcoding failed: %s", video_post_id, body.error_message,
    )
    # Причину провала автор видит в карточке — она приходит из индекса.
    schedule(fetch_and_upsert_video_post(pool, video_post_id))
    return result


@rooms_router.get(
    "/rooms",
    response_model=list[RoomResponse],
    summary="Получить все комнаты с категориями",
    description=(
        "Возвращает все комнаты вместе с привязанными категориями одним запросом. "
        "Используется MCP-сервером и другими внутренними сервисами. "
        "Требует заголовок X-Admin-Token."
    ),
)
async def get_rooms_internal(
    pool: asyncpg.Pool = Depends(get_db_pool),
    redis: SafeRedis = Depends(get_redis),
    _: None = Depends(_require_admin_token),
) -> list[RoomResponse]:
    service = RoomService(RoomRepository(pool), CategoryRepository(pool), redis)
    return await service.get_all()


@rooms_router.get(
    "/rooms/{room_id}/categories",
    response_model=RoomCategoryIdsResponse,
    summary="Получить ID категорий комнаты",
)
async def get_room_category_ids_internal(
    room_id: int,
    pool: asyncpg.Pool = Depends(get_db_pool),
    _: None = Depends(_require_admin_token),
) -> RoomCategoryIdsResponse:
    repo = RoomRepository(pool)
    ids = await repo.get_room_category_ids(room_id)
    return RoomCategoryIdsResponse(category_ids=ids)


@rooms_router.post(
    "/rooms/{room_id}/categories",
    status_code=200,
    summary="Добавить категории в комнату (батч)",
)
async def add_room_categories_internal(
    room_id: int,
    body: RoomCategoryBatchRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    redis: SafeRedis = Depends(get_redis),
    _: None = Depends(_require_admin_token),
) -> dict:
    from app.exceptions import ValidationError as AppValidationError
    room_repo = RoomRepository(pool)
    cat_repo = CategoryRepository(pool)
    service = RoomService(room_repo, cat_repo, redis)
    try:
        await service.add_categories_batch(room_id, body.category_ids)
    except AppValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True}


@rooms_router.delete(
    "/rooms/{room_id}/categories",
    status_code=200,
    summary="Удалить категории из комнаты (батч)",
)
async def remove_room_categories_internal(
    room_id: int,
    body: RoomCategoryBatchRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    redis: SafeRedis = Depends(get_redis),
    _: None = Depends(_require_admin_token),
) -> dict:
    room_repo = RoomRepository(pool)
    category_repo = CategoryRepository(pool)
    service = RoomService(room_repo, category_repo, redis)
    await service.remove_categories_batch(room_id, body.category_ids)
    return {"ok": True}


@rooms_router.put(
    "/rooms/{room_id}/categories",
    status_code=200,
    summary="Установить категории комнаты (полная замена)",
    description=(
        "Атомарно заменяет все категории комнаты на переданный список. "
        "Пустой массив — очищает все привязки. "
        "Используется AI-агентом для семантической привязки категорий к комнатам. "
        "Требует заголовок X-Admin-Token."
    ),
)
async def set_room_categories_internal(
    room_id: int,
    body: RoomCategorySetRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
    redis: SafeRedis = Depends(get_redis),
    _: None = Depends(_require_admin_token),
) -> dict:
    from app.exceptions import ValidationError as AppValidationError
    room_repo = RoomRepository(pool)
    cat_repo = CategoryRepository(pool)
    service = RoomService(room_repo, cat_repo, redis)
    try:
        await service.set_categories(room_id, body.category_ids)
    except AppValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True}
