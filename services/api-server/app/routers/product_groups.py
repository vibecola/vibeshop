from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.database import get_db_pool
from app.models import UserType
from app.models.product_groups import (
    ProductGroupCreate,
    ProductGroupResponse,
    ProductGroupUpdate,
    VariationAttributeAdd,
    VariationAttributeItem,
    VariationAttributesBulkSet,
)
from app.models.products import ProductListItem
from app.repositories.categories import CategoryRepository
from app.repositories.companies import CompanyRepository
from app.repositories.product_groups import ProductGroupRepository
from app.repositories.products import ProductRepository
from app.services.product_groups import ProductGroupService
from app.utils import security
from app.utils.admin_auth import UserOrServiceDep

router = APIRouter(prefix="/product-groups", tags=["Product Groups"])


# --- Dependencies ---

def get_product_group_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> ProductGroupRepository:
    return ProductGroupRepository(pool)

def get_product_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> ProductRepository:
    return ProductRepository(pool)

def get_company_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> CompanyRepository:
    return CompanyRepository(pool)

def get_category_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> CategoryRepository:
    return CategoryRepository(pool)

def get_product_group_service(
    product_repo: ProductGroupRepository = Depends(get_product_group_repository),
    company_repo: CompanyRepository = Depends(get_company_repository),
    category_repo: CategoryRepository = Depends(get_category_repository),
) -> ProductGroupService:
    return ProductGroupService(product_repo, company_repo, category_repo)

ProductGroupServiceDep = Annotated[ProductGroupService, Depends(get_product_group_service)]


# --- Product Groups ---

# --- Create ---
@router.post("/", response_model=ProductGroupResponse, status_code=status.HTTP_201_CREATED)
async def create_product_group(
    product: ProductGroupCreate,
    service: ProductGroupServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    return await service.create_product_group(product, current_user)


# --- Read ---
@router.get("/", response_model=list[ProductGroupResponse])
async def get_product_groups(
    service: ProductGroupServiceDep,
    company_id: int | None = None,
    category_id: int | None = None,
    limit: int = Query(30, ge=0),
    offset: int = Query(0, ge=0),
):
    # Note: Service returns dicts, Pydantic response_model handles validation/serialization
    return await service.get_product_groups(company_id, category_id, limit, offset)


@router.get("/{product_id}", response_model=ProductGroupResponse)
async def get_product_group(
    product_id: int, 
    service: ProductGroupServiceDep
):
    return await service.get_product_group_by_id(product_id)


# --- Update ---
@router.patch("/{product_id}", response_model=ProductGroupResponse)
async def update_product_group(
    product_id: int,
    product: ProductGroupUpdate,
    service: ProductGroupServiceDep,
    current_user: UserOrServiceDep,
):
    """Правка группы: компания — своей, админ и X-Service-Token — любой.

    Токен нужен для раскладки товаров по листьям дерева скриптом: перенос
    по одной группе, когда папка поставщика шире любой категории.
    """
    return await service.update_product_group(product_id, product, current_user)


# --- Delete ---
@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product_group(
    product_id: int,
    service: ProductGroupServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    await service.delete_product_group(product_id, current_user)


@router.post("/{product_id}/restore", status_code=status.HTTP_200_OK)
async def restore_product_group(
    product_id: int,
    service: ProductGroupServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Восстановить группу товаров"""
    await service.restore_product_group(product_id, current_user)
    return {"status": "success", "message": "Группа товаров восстановлена"}


# --- Variation Attributes ---

@router.get("/{product_id}/variation-attributes", response_model=list[VariationAttributeItem])
async def get_variation_attributes(
    product_id: int,
    service: ProductGroupServiceDep,
):
    """Получить оси вариации группы товаров."""
    return await service.get_variation_attributes(product_id)


@router.post(
    "/{product_id}/variation-attributes",
    response_model=list[VariationAttributeItem],
    status_code=status.HTTP_201_CREATED,
)
async def add_variation_attribute(
    product_id: int,
    data: VariationAttributeAdd,
    service: ProductGroupServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Добавить ось вариации в группу товаров."""
    return await service.add_variation_attribute(product_id, data.attribute_id, current_user)


@router.put("/{product_id}/variation-attributes", response_model=list[VariationAttributeItem])
async def set_variation_attributes(
    product_id: int,
    data: VariationAttributesBulkSet,
    service: ProductGroupServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Заменить весь список осей вариации группы (атомарно)."""
    return await service.set_variation_attributes(product_id, data.attribute_ids, current_user)


@router.delete(
    "/{product_id}/variation-attributes/{attribute_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_variation_attribute(
    product_id: int,
    attribute_id: int,
    service: ProductGroupServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить ось вариации из группы товаров."""
    await service.remove_variation_attribute(product_id, attribute_id, current_user)


# --- Products in group ---

@router.get("/{group_id}/products", response_model=list[ProductListItem])
async def get_group_products(
    group_id: int,
    service: ProductGroupServiceDep,
    product_repo: ProductRepository = Depends(get_product_repository),
    current_user: dict = Depends(security.get_current_user),
):
    """
    Все товары группы для панели управления компании (включая неактивные).
    Доступно владельцу группы или администратору.
    """
    group = await service.product_group_repo.get_by_id(group_id)
    if not group:
        raise HTTPException(status_code=404, detail="Группа товаров не найдена")

    if current_user["user_type"] == UserType.COMPANY:
        await service._verify_product_group_ownership(group_id, current_user["id"])
    elif current_user["user_type"] != UserType.ADMIN:
        raise HTTPException(status_code=403, detail="Недостаточно прав")

    rows = await product_repo.get_by_product_group(group_id)
    return [
        ProductListItem(
            id=r["id"],
            name=r["name"],
            sku=r["sku"],
            price=r["price"],
            discount_percent=r["discount_percent"],
            old_price=r["old_price"],
            unit=r["unit"],
            quantity=r["quantity"],
            product_group_id=r["group_id"],
            is_published=r["is_published"],
            created_at=r["created_at"],
            thumbnail_url=r["thumbnail_url"],
            variation_attrs=r["variation_attrs"] or [],
        )
        for r in rows
    ]
