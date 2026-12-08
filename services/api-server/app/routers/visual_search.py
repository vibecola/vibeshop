"""Фото-поиск товаров: фото -> эмбеддинг (visual-search) -> похожие товары (pgvector).

Заменяет старый HTTP-прокси к удалённому visual_search-сервису (commit 562071f).
Отдаёт ранжированный список product_id + distance; детали товаров клиент тянет через
detail/Typesense (правило: без list-эндпоинтов каталога в API).
"""
import asyncpg
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel

from app.database import get_db_pool
from app.repositories.visual_search import VisualSearchRepository
from app.services.visual_search import VisualSearchService
from app.utils.hmac_auth import verify_hmac_signature
from app.utils.logging import get_logger
from app.utils.rate_limit import limiter

logger = get_logger("routers.visual_search")
router = APIRouter(tags=["Visual Search"])

_ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}
_MAX_SIZE = 20 * 1024 * 1024  # 20 МБ, как у загрузки фото товара


class VisualSearchResultItem(BaseModel):
    product_id: int
    distance: float
    # Тот самый ближайший кадр товара, чья это дистанция — фронт показывает его
    # как совпавшее фото без доп. запроса. thumbnail_url может быть NULL (не у всех
    # фото есть превью) — тогда фронт берёт image_url.
    image_url: str
    thumbnail_url: str | None = None


class VisualSearchResponse(BaseModel):
    results: list[VisualSearchResultItem]


def get_visual_search_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> VisualSearchService:
    return VisualSearchService(VisualSearchRepository(pool))


@router.post("/search", response_model=VisualSearchResponse)
@limiter.limit("20/minute")
async def search_similar_by_photo(
    request: Request,
    company_id: int | None = Form(
        None, description="Скоуп на каталог одной компании; не задан — искать по всем"
    ),
    file: UploadFile = File(..., description="Фото-запрос (JPEG/PNG/WebP, до 20 МБ)"),
    crop_x: float | None = Form(None, ge=0, le=1, description="Рамка предмета: X угла, доля 0..1"),
    crop_y: float | None = Form(None, ge=0, le=1, description="Рамка предмета: Y угла, доля 0..1"),
    crop_w: float | None = Form(None, gt=0, le=1, description="Рамка предмета: ширина, доля 0..1"),
    crop_h: float | None = Form(None, gt=0, le=1, description="Рамка предмета: высота, доля 0..1"),
    k: int = Query(12, ge=1, le=50, description="Сколько похожих товаров вернуть"),
    service: VisualSearchService = Depends(get_visual_search_service),
    _: None = Depends(verify_hmac_signature),
) -> VisualSearchResponse:
    content_type = file.content_type or "image/jpeg"
    if content_type not in _ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Недопустимый тип файла: {content_type}. Разрешены: JPEG, PNG, WebP",
        )
    image_bytes = await file.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Пустой файл")
    if len(image_bytes) > _MAX_SIZE:
        raise HTTPException(status_code=400, detail="Размер файла превышает 20 МБ")

    # Рамку кропа принимаем «всё или ничего» — частичные координаты бессмысленны.
    crop_vals = (crop_x, crop_y, crop_w, crop_h)
    provided = [v for v in crop_vals if v is not None]
    if provided and len(provided) != 4:
        raise HTTPException(
            status_code=400,
            detail="Кроп требует все четыре координаты: crop_x, crop_y, crop_w, crop_h",
        )
    crop = (crop_x, crop_y, crop_w, crop_h) if len(provided) == 4 else None

    results = await service.search_by_photo(
        image_bytes, company_id=company_id, k=k, crop=crop
    )
    return VisualSearchResponse(results=results)
