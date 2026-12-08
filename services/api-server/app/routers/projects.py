from typing import Annotated, Optional

import asyncpg
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status

# ProjectStatus удалён: поле status заменено на is_active (admin) + is_published (specialist)
from app.database import get_db_pool
from app.exceptions import ForbiddenError, SpecialistNotFound, ValidationError
from app.models.projects import (
    AttributeTypeCreate,
    AttributeTypeResponse,
    AttributeTypeUpdate,
    ProjectAdminCreate,
    ProjectAdminUpdate,
    ProjectAttributeItem,
    ProjectAttributesSet,
    ProjectCreate,
    ProjectDetailResponse,
    ProjectImageFile,
    ProjectImageItem,
    ProjectImageRotate,
    ProjectImagesAttach,
    ProjectImagesReorder,
    ProjectListResponse,
    ProjectPlanFile,
    ProjectPlanItem,
    ProjectPlansAttach,
    ProjectPlansReorder,
    ProjectProductItem,
    ProjectProductsAdd,
    ProjectProductsAddResponse,
    ProjectProductsSet,
    ProjectType,
    ProjectUpdate,
)
from app.repositories.projects import ProjectRepository
from app.services.projects import (
    AttributeTypeAlreadyExists,
    AttributeTypeNotFound,
    ProjectNotFound,
    ProjectService,
)
from app.utils import security
from app.utils.logging import get_logger
from app.utils.rate_limit import limiter
from app.utils.short_code import resolve_id

router = APIRouter(prefix="/projects", tags=["Projects"])
attr_type_router = APIRouter(
    prefix="/project-attribute-types", tags=["Project Attribute Types"]
)
logger = get_logger("routers.projects")


# --- Dependencies ---

def get_project_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> ProjectRepository:
    return ProjectRepository(pool)


def get_project_service(
    repo: ProjectRepository = Depends(get_project_repository),
) -> ProjectService:
    return ProjectService(repo)


ProjectServiceDep = Annotated[ProjectService, Depends(get_project_service)]


# =============================================================================
# Public read endpoints
# NOTE: /me/ routes MUST be declared before /{project_id} to prevent FastAPI
# from attempting to coerce the literal "me" as an integer path parameter.
# =============================================================================

# =============================================================================
# Specialist self-service (/me/)
# =============================================================================

@router.post(
    "/me/",
    response_model=ProjectDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_my_project(
    data: ProjectCreate,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Создать новый проект для текущего специалиста"""
    try:
        return await service.create_my_project(user_id=current_user["id"], data=data)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/me/{project_id}", response_model=ProjectDetailResponse)
async def get_my_project(
    project_id: int,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Получить свой проект по ID (любой статус, включая черновики)"""
    try:
        return await service.get_my_project(
            user_id=current_user["id"], project_id=project_id
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.patch("/me/{project_id}", response_model=ProjectDetailResponse)
async def update_my_project(
    project_id: int,
    data: ProjectUpdate,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Обновить свой проект (частичное обновление)"""
    try:
        return await service.update_my_project(
            user_id=current_user["id"], project_id=project_id, data=data
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/me/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_project(
    project_id: int,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Мягкое удаление своего проекта"""
    try:
        await service.delete_my_project(
            user_id=current_user["id"], project_id=project_id
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.post(
    "/me/{project_id}/products",
    response_model=ProjectProductsAddResponse,
    status_code=status.HTTP_200_OK,
)
async def add_products_to_my_project(
    project_id: int,
    data: ProjectProductsAdd,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Добавить товары в свой проект"""
    try:
        return await service.add_products_to_my_project(
            user_id=current_user["id"],
            project_id=project_id,
            product_ids=data.product_ids,
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put(
    "/me/{project_id}/products",
    response_model=list[ProjectProductItem],
    status_code=status.HTTP_200_OK,
)
async def set_products_for_my_project(
    project_id: int,
    data: ProjectProductsSet,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Полностью заменить товары в своем проекте (синхронизация списка)"""
    try:
        return await service.set_products_for_my_project(
            user_id=current_user["id"],
            project_id=project_id,
            product_ids=data.product_ids,
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete(
    "/me/{project_id}/products/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_product_from_my_project(
    project_id: int,
    product_id: int,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить товар из своего проекта"""
    try:
        await service.remove_product_from_my_project(
            user_id=current_user["id"],
            project_id=project_id,
            product_id=product_id,
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put(
    "/me/{project_id}/attributes",
    response_model=list[ProjectAttributeItem],
)
async def set_attributes_for_my_project(
    project_id: int,
    data: ProjectAttributesSet,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Полностью заменить атрибуты своего проекта"""
    try:
        attributes = [
            {"type_id": a.type_id, "value": a.value} for a in data.attributes
        ]
        return await service.set_attributes_for_my_project(
            user_id=current_user["id"],
            project_id=project_id,
            attributes=attributes,
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.post(
    "/me/images/upload",
    response_model=ProjectImageFile,
    status_code=status.HTTP_201_CREATED,
)
# Файл ложится в бакет, не будучи привязан ни к чему, и лимит «20 на проект»
# его не ограничивает — ограничивает только эта частота. Редактор грузит по
# три файла разом, 20 фото уходят за минуту с запасом.
@limiter.limit("60/minute")
async def upload_project_image_file(
    request: Request,
    service: ProjectServiceDep,
    file: UploadFile = File(..., description="Фото проекта (JPEG/PNG/WebP, до 20 МБ)"),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить фото проекта до сохранения: в БД ничего не пишет, отдаёт адреса.

    Привязка к проекту — `POST /me/{project_id}/images`. Так фото грузится сразу,
    как его выбрали, в том числе у проекта, которого ещё нет.
    """
    try:
        return await service.upload_image_file(user_id=current_user["id"], file=file)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post(
    "/me/{project_id}/images",
    response_model=list[ProjectImageItem],
    status_code=status.HTTP_201_CREATED,
)
async def attach_images_to_my_project(
    project_id: int,
    data: ProjectImagesAttach,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Привязать к своему проекту фото, загруженные через `POST /me/images/upload`."""
    try:
        return await service.attach_images_to_my_project(
            user_id=current_user["id"],
            project_id=project_id,
            images=[image.model_dump() for image in data.images],
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.post(
    "/me/{project_id}/images/upload",
    response_model=ProjectImageItem,
    status_code=status.HTTP_201_CREATED,
)
async def upload_image_to_my_project(
    project_id: int,
    service: ProjectServiceDep,
    file: UploadFile = File(..., description="Фото проекта (JPEG/PNG/WebP, до 20 МБ)"),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить фотографию проекта с устройства"""
    try:
        return await service.upload_image_to_my_project(
            user_id=current_user["id"],
            project_id=project_id,
            file=file,
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.put(
    "/me/{project_id}/images/order",
    response_model=list[ProjectImageItem],
)
async def reorder_images_my_project(
    project_id: int,
    data: ProjectImagesReorder,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Переупорядочить фотографии своего проекта"""
    try:
        items = [{"id": img.id, "sort_order": img.sort_order} for img in data.images]
        return await service.reorder_images_my_project(
            user_id=current_user["id"],
            project_id=project_id,
            items=items,
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.delete(
    "/me/{project_id}/images/{image_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_image_from_my_project(
    project_id: int,
    image_id: int,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить изображение из своего проекта"""
    try:
        await service.delete_image_from_my_project(
            user_id=current_user["id"],
            project_id=project_id,
            image_id=image_id,
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post(
    "/me/{project_id}/images/{image_id}/rotate",
    response_model=ProjectImageItem,
)
async def rotate_image_my_project(
    project_id: int,
    image_id: int,
    data: ProjectImageRotate,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Повернуть фотографию своего проекта вправо (по часовой)."""
    try:
        return await service.rotate_image_in_my_project(
            current_user["id"], project_id, image_id, data.degrees
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=404, detail=str(e))


# =============================================================================
# Plan (планировки) management — specialist self-service
# =============================================================================

@router.get(
    "/me/{project_id}/plans",
    response_model=list[ProjectPlanItem],
)
async def list_plans_my_project(
    project_id: int,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Получить список планировок своего проекта"""
    try:
        return await service.list_plans_my_project(
            user_id=current_user["id"], project_id=project_id
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.post(
    "/me/plans/upload",
    response_model=ProjectPlanFile,
    status_code=status.HTTP_201_CREATED,
)
# Как у фото: файл ложится в бакет ни к чему не привязанным, и сдерживает его
# только эта частота.
@limiter.limit("60/minute")
async def upload_plan_file(
    request: Request,
    service: ProjectServiceDep,
    file: UploadFile = File(..., description="Планировка/чертёж (JPEG/PNG/WebP/PDF, до 50 МБ)"),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить планировку до сохранения: в БД ничего не пишет, отдаёт адреса.

    Привязка к проекту — `POST /me/{project_id}/plans`.
    """
    try:
        return await service.upload_plan_file(user_id=current_user["id"], file=file)
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post(
    "/me/{project_id}/plans",
    response_model=list[ProjectPlanItem],
    status_code=status.HTTP_201_CREATED,
)
async def attach_plans_to_my_project(
    project_id: int,
    data: ProjectPlansAttach,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Привязать к своему проекту планировки, загруженные через `POST /me/plans/upload`."""
    try:
        return await service.attach_plans_to_my_project(
            user_id=current_user["id"],
            project_id=project_id,
            plans=[plan.model_dump() for plan in data.plans],
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.post(
    "/me/{project_id}/plans/upload",
    response_model=ProjectPlanItem,
    status_code=status.HTTP_201_CREATED,
)
async def upload_plan_to_my_project(
    project_id: int,
    service: ProjectServiceDep,
    file: UploadFile = File(
        ..., description="Планировка/чертёж (JPEG/PNG/WebP/PDF, до 50 МБ)"
    ),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить планировку или чертёж в свой проект"""
    try:
        return await service.upload_plan_to_my_project(
            user_id=current_user["id"],
            project_id=project_id,
            file=file,
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.put(
    "/me/{project_id}/plans/order",
    response_model=list[ProjectPlanItem],
)
async def reorder_plans_my_project(
    project_id: int,
    data: ProjectPlansReorder,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Переупорядочить планировки своего проекта"""
    try:
        items = [{"id": p.id, "sort_order": p.sort_order} for p in data.plans]
        return await service.reorder_plans_my_project(
            user_id=current_user["id"],
            project_id=project_id,
            items=items,
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.delete(
    "/me/{project_id}/plans/{plan_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_plan_from_my_project(
    project_id: int,
    plan_id: int,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить планировку из своего проекта"""
    try:
        await service.delete_plan_from_my_project(
            user_id=current_user["id"],
            project_id=project_id,
            plan_id=plan_id,
        )
    except SpecialistNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=404, detail=str(e))


# =============================================================================
# Public detail endpoint (must be after /me/ routes)
# =============================================================================

@router.get("/{project_ref}", response_model=ProjectDetailResponse)
async def get_project(project_ref: str, service: ProjectServiceDep):
    """Детальная карточка проекта по числовому ID или share-коду (/i/{code}) (Публичный)"""
    project_id = resolve_id(project_ref)
    if project_id is None:
        raise HTTPException(status_code=404, detail="Проект не найден")
    try:
        return await service.get_project_by_id(project_id)
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


# =============================================================================
# Admin endpoints (by project ID)
# =============================================================================

@router.post(
    "/",
    response_model=ProjectDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def admin_create_project(
    data: ProjectAdminCreate,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Создать проект (Только админ)"""
    try:
        security.check_admin(current_user, "создавать проекты")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action | user_id={current_user['id']} action=create_project"
        )
        raise HTTPException(status_code=403, detail=str(e))

    return await service.admin_create_project(data)


@router.patch("/{project_id}", response_model=ProjectDetailResponse)
async def admin_update_project(
    project_id: int,
    data: ProjectAdminUpdate,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Обновить любой проект (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать проекты")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action | user_id={current_user['id']} "
            f"action=update_project project_id={project_id}"
        )
        raise HTTPException(status_code=403, detail=str(e))

    try:
        return await service.admin_update_project(project_id, data)
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def admin_delete_project(
    project_id: int,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Мягкое удаление проекта (Только админ)"""
    try:
        security.check_admin(current_user, "удалять проекты")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action | user_id={current_user['id']} "
            f"action=delete_project project_id={project_id}"
        )
        raise HTTPException(status_code=403, detail=str(e))

    try:
        await service.admin_delete_project(project_id)
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post(
    "/{project_id}/products",
    response_model=ProjectProductsAddResponse,
    status_code=status.HTTP_200_OK,
)
async def admin_add_products(
    project_id: int,
    data: ProjectProductsAdd,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Добавить товары в проект (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать проекты")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action | user_id={current_user['id']} "
            f"action=add_products project_id={project_id}"
        )
        raise HTTPException(status_code=403, detail=str(e))

    try:
        return await service.admin_add_products(project_id, data.product_ids)
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put(
    "/{project_id}/products",
    response_model=list[ProjectProductItem],
    status_code=status.HTTP_200_OK,
)
async def admin_set_products(
    project_id: int,
    data: ProjectProductsSet,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Полностью заменить товары в проекте (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать проекты")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action | user_id={current_user['id']} "
            f"action=set_products project_id={project_id}"
        )
        raise HTTPException(status_code=403, detail=str(e))

    try:
        return await service.admin_set_products(project_id, data.product_ids)
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete(
    "/{project_id}/products/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def admin_remove_product(
    project_id: int,
    product_id: int,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить товар из проекта (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать проекты")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action | user_id={current_user['id']} "
            f"action=remove_product project_id={project_id} product_id={product_id}"
        )
        raise HTTPException(status_code=403, detail=str(e))

    try:
        await service.admin_remove_product(project_id, product_id)
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put(
    "/{project_id}/attributes",
    response_model=list[ProjectAttributeItem],
)
async def admin_set_attributes(
    project_id: int,
    data: ProjectAttributesSet,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Полностью заменить атрибуты проекта (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать проекты")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action | user_id={current_user['id']} "
            f"action=set_attributes project_id={project_id}"
        )
        raise HTTPException(status_code=403, detail=str(e))

    try:
        attributes = [
            {"type_id": a.type_id, "value": a.value} for a in data.attributes
        ]
        return await service.admin_set_attributes(project_id, attributes)
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post(
    "/{project_id}/images/upload",
    response_model=ProjectImageItem,
    status_code=status.HTTP_201_CREATED,
)
async def admin_upload_image(
    project_id: int,
    service: ProjectServiceDep,
    file: UploadFile = File(..., description="Фото проекта (JPEG/PNG/WebP, до 20 МБ)"),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить фотографию к любому проекту (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать проекты")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action | user_id={current_user['id']} "
            f"action=upload_image project_id={project_id}"
        )
        raise HTTPException(status_code=403, detail=str(e))

    try:
        return await service.admin_upload_image(project_id, file)
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put(
    "/{project_id}/images/order",
    response_model=list[ProjectImageItem],
)
async def admin_reorder_images(
    project_id: int,
    data: ProjectImagesReorder,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Переупорядочить фотографии любого проекта (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать проекты")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action | user_id={current_user['id']} "
            f"action=reorder_images project_id={project_id}"
        )
        raise HTTPException(status_code=403, detail=str(e))

    try:
        items = [{"id": img.id, "sort_order": img.sort_order} for img in data.images]
        return await service.admin_reorder_images(project_id, items)
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete(
    "/{project_id}/images/{image_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def admin_delete_image(
    project_id: int,
    image_id: int,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить изображение из проекта (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать проекты")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action | user_id={current_user['id']} "
            f"action=delete_image project_id={project_id} image_id={image_id}"
        )
        raise HTTPException(status_code=403, detail=str(e))

    try:
        await service.admin_delete_image(project_id, image_id)
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post(
    "/{project_id}/images/{image_id}/rotate",
    response_model=ProjectImageItem,
)
async def admin_rotate_image(
    project_id: int,
    image_id: int,
    data: ProjectImageRotate,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Повернуть фотографию любого проекта вправо (Только админ)."""
    try:
        security.check_admin(current_user, "редактировать проекты")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action | user_id={current_user['id']} "
            f"action=rotate_image project_id={project_id} image_id={image_id}"
        )
        raise HTTPException(status_code=403, detail=str(e))
    try:
        return await service.admin_rotate_image(project_id, image_id, data.degrees)
    except ProjectNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=404, detail=str(e))


# =============================================================================
# Attribute types router (admin only)
# =============================================================================

@attr_type_router.get("/", response_model=list[AttributeTypeResponse])
async def list_attribute_types(service: ProjectServiceDep):
    """Список всех типов атрибутов проектов, отсортированных по sort_order (Публичный)"""
    return await service.list_attribute_types()


@attr_type_router.post(
    "/",
    response_model=AttributeTypeResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_attribute_type(
    data: AttributeTypeCreate,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Создать тип атрибута проекта (Только админ)"""
    try:
        security.check_admin(current_user, "создавать типы атрибутов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action | user_id={current_user['id']} action=create_attribute_type"
        )
        raise HTTPException(status_code=403, detail=str(e))

    try:
        return await service.create_attribute_type(
            name=data.name, sort_order=data.sort_order
        )
    except AttributeTypeAlreadyExists as e:
        raise HTTPException(status_code=409, detail=str(e))


@attr_type_router.patch("/{type_id}", response_model=AttributeTypeResponse)
async def update_attribute_type(
    type_id: int,
    data: AttributeTypeUpdate,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Обновить тип атрибута проекта (Только админ)"""
    try:
        security.check_admin(current_user, "редактировать типы атрибутов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action | user_id={current_user['id']} "
            f"action=update_attribute_type type_id={type_id}"
        )
        raise HTTPException(status_code=403, detail=str(e))

    try:
        return await service.update_attribute_type(type_id, data)
    except AttributeTypeNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AttributeTypeAlreadyExists as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@attr_type_router.delete("/{type_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_attribute_type(
    type_id: int,
    service: ProjectServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить тип атрибута проекта (Только админ). CASCADE удалит все привязанные атрибуты."""
    try:
        security.check_admin(current_user, "удалять типы атрибутов")
    except ForbiddenError as e:
        logger.warning(
            f"Unauthorized admin action | user_id={current_user['id']} "
            f"action=delete_attribute_type type_id={type_id}"
        )
        raise HTTPException(status_code=403, detail=str(e))

    try:
        await service.delete_attribute_type(type_id)
    except AttributeTypeNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
