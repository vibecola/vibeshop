"""Административное управление проектами и сборочными интерьерами."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status

from app.exceptions import ValidationError
from app.models.projects import (
    ProjectAdminCreate,
    ProjectAdminUpdate,
    ProjectAttributeItem,
    ProjectAttributesSet,
    ProjectDetailResponse,
    ProjectImageFile,
    ProjectImageItem,
    ProjectImageRotate,
    ProjectImagesAttach,
    ProjectImagesReorder,
    ProjectListResponse,
    ProjectProductItem,
    ProjectProductsSet,
    ProjectType,
)
from app.routers.projects import get_project_service
from app.services.projects import ProjectNotFound, ProjectService
from app.utils.admin_auth import AdminUserDep
from app.utils.rate_limit import limiter

router = APIRouter(prefix="/admin/projects", tags=["Admin Projects"])
ProjectServiceDep = Annotated[ProjectService, Depends(get_project_service)]


@router.get("", response_model=ProjectListResponse)
async def list_projects(
    service: ProjectServiceDep,
    _: AdminUserDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    project_type: ProjectType | None = Query(None, alias="type"),
    is_published: bool | None = None,
    created_by_admin: bool | None = None,
):
    return await service.list_admin_projects(
        page=page,
        page_size=page_size,
        project_type=project_type.value if project_type else None,
        is_published=is_published,
        created_by_admin=created_by_admin,
    )


@router.post("", response_model=ProjectDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    data: ProjectAdminCreate,
    service: ProjectServiceDep,
    _: AdminUserDep,
):
    try:
        return await service.admin_create_project(data)
    except ValidationError as error:
        raise HTTPException(status_code=400, detail=str(error))


@router.get("/{project_id}", response_model=ProjectDetailResponse)
async def get_project(project_id: int, service: ProjectServiceDep, _: AdminUserDep):
    try:
        return await service.admin_get_project(project_id)
    except ProjectNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))


@router.patch("/{project_id}", response_model=ProjectDetailResponse)
async def update_project(
    project_id: int,
    data: ProjectAdminUpdate,
    service: ProjectServiceDep,
    _: AdminUserDep,
):
    try:
        return await service.admin_update_project(project_id, data)
    except ProjectNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))
    except ValidationError as error:
        raise HTTPException(status_code=400, detail=str(error))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(project_id: int, service: ProjectServiceDep, _: AdminUserDep):
    try:
        await service.admin_delete_project(project_id)
    except ProjectNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))


@router.put("/{project_id}/products", response_model=list[ProjectProductItem])
async def set_products(
    project_id: int,
    data: ProjectProductsSet,
    service: ProjectServiceDep,
    _: AdminUserDep,
):
    try:
        return await service.admin_set_products(project_id, data.product_ids)
    except ProjectNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))
    except ValidationError as error:
        raise HTTPException(status_code=400, detail=str(error))


@router.put("/{project_id}/attributes", response_model=list[ProjectAttributeItem])
async def set_attributes(
    project_id: int,
    data: ProjectAttributesSet,
    service: ProjectServiceDep,
    _: AdminUserDep,
):
    try:
        attributes = [{"type_id": item.type_id, "value": item.value} for item in data.attributes]
        return await service.admin_set_attributes(project_id, attributes)
    except ProjectNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))


@router.post(
    "/images/upload",
    response_model=ProjectImageFile,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("60/minute")
async def upload_image_file(
    request: Request,
    service: ProjectServiceDep,
    _: AdminUserDep,
    file: UploadFile = File(..., description="Фото интерьера (JPEG/PNG/WebP, до 20 МБ)"),
):
    """Загрузить фото до сохранения: в БД ничего не пишет, отдаёт адреса.

    Привязка — `POST /{project_id}/images/attach`. Так фото грузится сразу при
    выборе, в том числе у проекта, которого ещё нет.
    """
    return await service.admin_upload_image_file(file)


@router.post(
    "/{project_id}/images/attach",
    response_model=list[ProjectImageItem],
    status_code=status.HTTP_201_CREATED,
)
async def attach_images(
    project_id: int,
    data: ProjectImagesAttach,
    service: ProjectServiceDep,
    _: AdminUserDep,
):
    """Привязать к проекту фото, загруженные через `POST /images/upload`."""
    try:
        return await service.admin_attach_images(
            project_id, [image.model_dump() for image in data.images]
        )
    except ProjectNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))


@router.post(
    "/{project_id}/images",
    response_model=ProjectImageItem,
    status_code=status.HTTP_201_CREATED,
)
async def upload_image(
    project_id: int,
    service: ProjectServiceDep,
    _: AdminUserDep,
    file: UploadFile = File(..., description="Фото интерьера (JPEG/PNG/WebP, до 20 МБ)"),
):
    try:
        return await service.admin_upload_image(project_id, file)
    except ProjectNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))
    except ValidationError as error:
        raise HTTPException(status_code=400, detail=str(error))


@router.put("/{project_id}/images/order", response_model=list[ProjectImageItem])
async def reorder_images(
    project_id: int,
    data: ProjectImagesReorder,
    service: ProjectServiceDep,
    _: AdminUserDep,
):
    try:
        items = [{"id": image.id, "sort_order": image.sort_order} for image in data.images]
        return await service.admin_reorder_images(project_id, items)
    except ProjectNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))


@router.post(
    "/{project_id}/images/{image_id}/rotate",
    response_model=ProjectImageItem,
)
async def rotate_image(
    project_id: int,
    image_id: int,
    data: ProjectImageRotate,
    service: ProjectServiceDep,
    _: AdminUserDep,
):
    try:
        return await service.admin_rotate_image(project_id, image_id, data.degrees)
    except ProjectNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))
    except ValidationError as error:
        raise HTTPException(status_code=404, detail=str(error))


@router.delete(
    "/{project_id}/images/{image_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_image(
    project_id: int,
    image_id: int,
    service: ProjectServiceDep,
    _: AdminUserDep,
):
    try:
        await service.admin_delete_image(project_id, image_id)
    except ProjectNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))
    except ValidationError as error:
        raise HTTPException(status_code=404, detail=str(error))
