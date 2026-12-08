"""Административное управление статьями."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.exceptions import ValidationError
from app.models.articles import (
    ArticleAdminCreate,
    ArticleAdminUpdate,
    ArticleDetailResponse,
    ArticleImageItem,
    ArticleTransferRequest,
)
from app.routers.articles import get_article_service
from app.services.articles import ArticleNotFound, ArticleService
from app.utils.admin_auth import AdminUserDep, TestReaderDep

router = APIRouter(prefix="/admin/articles", tags=["Admin Articles"])
ArticleServiceDep = Annotated[ArticleService, Depends(get_article_service)]



@router.post("", response_model=ArticleDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_article(
    data: ArticleAdminCreate,
    service: ArticleServiceDep,
    current_user: AdminUserDep,
):
    try:
        return await service.create_admin_article(current_user["id"], data)
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{article_id}", response_model=ArticleDetailResponse)
async def get_article(article_id: int, service: ArticleServiceDep, _: TestReaderDep):
    """Статья целиком, включая черновик.

    Единственная админская ручка, куда пускает ещё и X-Test-Token: по ней
    мобильная команда читает статью-витрину блоков, не получая доступа к
    остальному админскому API.
    """
    try:
        return await service.get_admin_article(article_id)
    except ArticleNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.patch("/{article_id}", response_model=ArticleDetailResponse)
async def update_article(
    article_id: int,
    data: ArticleAdminUpdate,
    service: ArticleServiceDep,
    current_user: AdminUserDep,
):
    try:
        return await service.update_admin_article(current_user["id"], article_id, data)
    except ArticleNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{article_id}/transfer", response_model=ArticleDetailResponse)
async def transfer_article(
    article_id: int,
    data: ArticleTransferRequest,
    service: ArticleServiceDep,
    current_user: AdminUserDep,
):
    """Передать админскую статью специалисту вместе с владением.

    После передачи статья принадлежит специалисту: он видит её в своём
    кабинете и правит сам, а из админского списка она уходит. Отдельный
    метод, а не PATCH со specialist_id: тот только проставляет привязку,
    оставляя статью админской.
    """
    try:
        return await service.transfer_admin_article(
            current_user["id"], article_id, data.specialist_id
        )
    except ArticleNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{article_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_article(
    article_id: int,
    service: ArticleServiceDep,
    current_user: AdminUserDep,
):
    try:
        await service.delete_admin_article(current_user["id"], article_id)
    except ArticleNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post(
    "/{article_id}/images",
    response_model=ArticleImageItem,
    status_code=status.HTTP_201_CREATED,
)
async def upload_article_image(
    article_id: int,
    service: ArticleServiceDep,
    _: AdminUserDep,
    file: UploadFile = File(..., description="Фото статьи (JPEG/PNG/WebP, до 10 МБ)"),
):
    try:
        return await service.upload_admin_image(article_id, file)
    except ArticleNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete(
    "/{article_id}/images/{image_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_article_image(
    article_id: int,
    image_id: int,
    service: ArticleServiceDep,
    _: AdminUserDep,
):
    try:
        await service.delete_admin_image(article_id, image_id)
    except ArticleNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=404, detail=str(e))
