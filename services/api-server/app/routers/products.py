from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status

from app.database import get_db_pool
from app.models import UserType
from app.models.procurement import PathId
from app.models.products import (
    ProductAttributeOut,
    ProductAttributesReorder,
    ProductCreate,
    ProductCreateResponse,
    ProductImageFile,
    ProductImageResponse,
    ProductImagesAttach,
    ProductImagesReorder,
    ProductResponse,
    ProductUpdate,
)
from app.repositories.categories import CategoryRepository
from app.repositories.companies import CompanyRepository
from app.repositories.product_groups import ProductGroupRepository
from app.repositories.products import ProductRepository
from app.repositories.rooms import RoomRepository
from app.services.products import ProductService
from app.utils import security
from app.utils.rate_limit import limiter
from app.utils.short_code import resolve_id

router = APIRouter(prefix="/products", tags=["Products"]) # Was Items

# --- Dependencies ---

def get_product_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> ProductRepository:
    return ProductRepository(pool)

def get_product_group_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> ProductGroupRepository:
    return ProductGroupRepository(pool)

def get_company_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> CompanyRepository:
    return CompanyRepository(pool)

def get_category_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> CategoryRepository:
    return CategoryRepository(pool)

def get_room_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> RoomRepository:
    return RoomRepository(pool)

def get_product_service(
    product_repo: ProductRepository = Depends(get_product_repository),
    product_group_repo: ProductGroupRepository = Depends(get_product_group_repository),
    company_repo: CompanyRepository = Depends(get_company_repository),
    category_repo: CategoryRepository = Depends(get_category_repository),
    room_repo: RoomRepository = Depends(get_room_repository),
) -> ProductService:
    return ProductService(product_repo, product_group_repo, company_repo, category_repo, room_repo)

ProductServiceDep = Annotated[ProductService, Depends(get_product_service)]


# --- Products (formerly Items/Variants) ---

# --- Create ---
@router.post("/", response_model=ProductCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_product(
    product: ProductCreate,
    service: ProductServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """
    Создать новый товар (product), привязанный к группе товаров.
    Доступно владельцу компании или админу.
    """
    return await service.create_product(product, current_user)


# --- Read ---
@router.get("/{product_ref}", response_model=ProductResponse)
async def get_product(
    product_ref: str,
    service: ProductServiceDep,
):
    """
    Получить товар по числовому ID или по буквенному share-коду (7 букв a–z,
    как ozon.ru/c/{code}). Варианты — только активные.
    """
    product_id = resolve_id(product_ref)
    if product_id is None:
        raise HTTPException(status_code=404, detail="Товар не найден")
    return await service.get_product_by_id(product_id, active_variants_only=True, public_only=True)


@router.get("/{product_id}/manage", response_model=ProductResponse)
async def get_product_manage(
    product_id: int,
    service: ProductServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """
    Получить товар для панели управления компании.
    Варианты — все, включая неактивные.
    Доступно владельцу компании или администратору.
    """
    if current_user["user_type"] == UserType.COMPANY:
        owner_user_id = await service.product_repo.get_owner_user_id(product_id)
        if owner_user_id != current_user["id"]:
            raise HTTPException(status_code=403, detail="Вы не владеете этим товаром")
    elif current_user["user_type"] != UserType.ADMIN:
        raise HTTPException(status_code=403, detail="Недостаточно прав")

    return await service.get_product_by_id(product_id, active_variants_only=False)


# --- Update ---
@router.patch("/{product_id}", response_model=ProductResponse)
async def update_product(
    product_id: int,
    product_update: ProductUpdate,
    service: ProductServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """
    Обновить товар (product).
    """
    return await service.update_product(product_id, product_update, current_user)


@router.post("/{product_id}/ungroup", response_model=ProductResponse)
async def ungroup_product(
    product_id: int,
    service: ProductServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """
    Вынести товар из группы в отдельную новую группу.
    Если старая группа после этого опустеет — она удалится автоматически.
    """
    return await service.ungroup_product(product_id, current_user)


# --- Delete ---
@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product(
    product_id: PathId,
    service: ProductServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """
    Удалить товар (product).
    """
    await service.delete_product(product_id, current_user)


# --- Attributes ---

@router.put("/{product_id}/attributes/order", response_model=list[ProductAttributeOut])
async def reorder_attributes(
    product_id: int,
    data: ProductAttributesReorder,
    service: ProductServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Переупорядочить атрибуты товара"""
    items = [{"id": a.id, "sort_order": a.sort_order} for a in data.attributes]
    return await service.reorder_attributes(product_id, items, current_user)


# --- Images ---

# Объявлена раньше `/{product_id}/images/upload`: иначе «images» разобрался бы
# как id товара и запрос получил бы 422 от чужого маршрута.
@router.post("/images/upload", response_model=ProductImageFile, status_code=status.HTTP_201_CREATED)
# Файл ложится в бакет, ни к чему не привязанный, и лимит «8 на товар» его не
# ограничивает — ограничивает только эта частота. Редактор грузит по три файла
# разом; 60 в минуту хватает с запасом на несколько товаров подряд.
@limiter.limit("60/minute")
async def upload_image_blob(
    request: Request,
    service: ProductServiceDep,
    file: UploadFile = File(..., description="Фото товара (JPEG/PNG/WebP, до 20 МБ)"),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить фото товара до сохранения: в БД ничего не пишет, отдаёт адреса.

    Привязка к товару — `POST /{product_id}/images`. Так фото грузится сразу,
    как его выбрали, в том числе у товара, которого ещё нет.
    """
    return await service.upload_image_blob(file, current_user)


@router.post(
    "/{product_id}/images",
    response_model=list[ProductImageResponse],
    status_code=status.HTTP_201_CREATED,
)
async def attach_images(
    product_id: PathId,
    data: ProductImagesAttach,
    service: ProductServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Привязать к товару фото, загруженные через `POST /images/upload`, в этом порядке."""
    return await service.attach_images(
        product_id, [image.model_dump() for image in data.images], current_user
    )


# --- Upload image file via MediaBucket ---
@router.post("/{product_id}/images/upload", response_model=ProductImageResponse, status_code=status.HTTP_201_CREATED)
async def upload_image_file(
    product_id: int,
    service: ProductServiceDep,
    file: UploadFile = File(..., description="Файл изображения товара (JPEG/PNG/WebP, до 20 МБ)"),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить фотографию товара с устройства"""
    return await service.upload_image_file(product_id, file, current_user)


@router.put("/{product_id}/images/order", response_model=list[ProductImageResponse])
async def reorder_images(
    product_id: int,
    data: ProductImagesReorder,
    service: ProductServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Переупорядочить фотографии товара"""
    items = [{"id": img.id, "sort_order": img.sort_order} for img in data.images]
    return await service.reorder_images(product_id, items, current_user)


@router.delete("/{product_id}/images/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_image(
    product_id: int,
    image_id: int,
    service: ProductServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить изображение товара"""
    await service.delete_image(image_id, current_user)
