"""HTTP-эндпоинты статей специалистов.

Маршруты /me/... объявлены до /{article_id}, иначе FastAPI попытается
привести литерал "me" к int.
"""
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.database import get_db_pool
from app.exceptions import ForbiddenError, SpecialistNotFound, ValidationError
from app.models.articles import (
    ArticleCreate,
    ArticleDetailResponse,
    ArticleImageItem,
    ArticlePublicResponse,
    ArticleUpdate,
)
from app.repositories.articles import ArticleRepository
from app.services.articles import ArticleNotFound, ArticleService
from app.utils import security
from app.utils.logging import get_logger
from app.utils.short_code import resolve_id

router = APIRouter(prefix="/articles", tags=["Articles"])
logger = get_logger("routers.articles")


# --- Dependencies ---

def get_article_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> ArticleRepository:
    return ArticleRepository(pool)


def get_article_service(
    repo: ArticleRepository = Depends(get_article_repository),
) -> ArticleService:
    return ArticleService(repo)


ArticleServiceDep = Annotated[ArticleService, Depends(get_article_service)]


# =============================================================================
# Кабинет специалиста (/me/)
#
# Списка статей здесь намеренно нет: кабинет читает свои статьи (включая
# черновики) из Typesense по scoped-ключу специалиста — как список проектов.
# API отдаёт только детальную карточку и операции записи.
# =============================================================================

@router.post(
    "/me",
    response_model=ArticleDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_my_article(
    data: ArticleCreate,
    service: ArticleServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Создать статью (по умолчанию — пустой черновик)"""
    try:
        return await service.create_my_article(user_id=current_user["id"], data=data)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/me/{article_id}", response_model=ArticleDetailResponse)
async def get_my_article(
    article_id: int,
    service: ArticleServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Получить свою статью по ID (включая черновик)"""
    try:
        return await service.get_my_article(
            user_id=current_user["id"], article_id=article_id
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ArticleNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.patch("/me/{article_id}", response_model=ArticleDetailResponse)
async def update_my_article(
    article_id: int,
    data: ArticleUpdate,
    service: ArticleServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Обновить свою статью (частичное обновление)"""
    try:
        return await service.update_my_article(
            user_id=current_user["id"], article_id=article_id, data=data
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ArticleNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/me/{article_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_article(
    article_id: int,
    service: ArticleServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить свою статью вместе со всеми её фотографиями"""
    try:
        await service.delete_my_article(
            user_id=current_user["id"], article_id=article_id
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ArticleNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.post(
    "/me/{article_id}/images",
    response_model=ArticleImageItem,
    status_code=status.HTTP_201_CREATED,
)
async def upload_article_image(
    article_id: int,
    service: ArticleServiceDep,
    file: UploadFile = File(..., description="Фото статьи (JPEG/PNG/WebP, до 10 МБ)"),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить фотографию статьи (обложка или изображение в тексте)"""
    try:
        return await service.upload_image(
            user_id=current_user["id"], article_id=article_id, file=file
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ArticleNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete(
    "/me/{article_id}/images/{image_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_article_image(
    article_id: int,
    image_id: int,
    service: ArticleServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить фотографию статьи из хранилища и реестра"""
    try:
        await service.delete_image(
            user_id=current_user["id"], article_id=article_id, image_id=image_id
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ArticleNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=404, detail=str(e))


# =============================================================================
# Публичное чтение (после /me/)
# =============================================================================

@router.get("/{article_ref}", response_model=ArticlePublicResponse)
async def get_article(article_ref: str, service: ArticleServiceDep):
    """Опубликованная статья по ID или share-коду. Инкрементит счётчик просмотров."""
    article_id = resolve_id(article_ref)
    if article_id is None:
        raise HTTPException(status_code=404, detail="Статья не найдена")
    try:
        return await service.get_published_article(article_id)
    except ArticleNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
