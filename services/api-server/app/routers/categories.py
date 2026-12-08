from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status

from app.database import get_db_pool
from app.exceptions import CategoryCyclicReference, CategoryExists, CategoryHasProducts
from app.models import (
    CategoryAttributesPut,
    CategoryAttributeUpdate,
    CategoryCreate,
    CategoryReorderItem,
    CategoryResponse,
    CategorySuggestRequest,
    CategoryTreeItem,
    CategoryUpdate,
    FilterConfigResponse,
    UserType,
)
from app.models.categories import CatalogImageFile
from app.redis import SafeRedis, get_redis
from app.repositories.categories import CategoryRepository
from app.repositories.companies import CompanyRepository
from app.services.categories import CategoryService
from app.utils import security
from app.utils.admin_auth import AdminUserDep, audit_actor

# Админская запись — через `AdminUserDep`: она пускает и админскую сессию, и
# X-Service-Token. Стандартизацию дерева и характеристик по всему каталогу
# ведут скриптом, а вход в сессию идёт через капчу. Ручки компаний (`suggest`)
# остаются на сессии: там нужен сам пользователь, а не право админа.
router = APIRouter(prefix="/categories", tags=["Categories"])


# --- Dependencies ---

def get_category_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> CategoryRepository:
    return CategoryRepository(pool)

def get_category_service(
    repo: CategoryRepository = Depends(get_category_repository),
    redis: SafeRedis = Depends(get_redis),
) -> CategoryService:
    return CategoryService(repo, redis)

CategoryServiceDep = Annotated[CategoryService, Depends(get_category_service)]


# --- Create ---
@router.post("", response_model=CategoryResponse, status_code=status.HTTP_201_CREATED)
async def create_category(
    category: CategoryCreate,
    service: CategoryServiceDep,
    current_user: AdminUserDep,
):
    """Создание новой категории (Только админ)"""
    try:
        created = await service.create_category(category, actor=audit_actor(current_user))
    except CategoryExists as e:
        raise HTTPException(status_code=409, detail=str(e))
    except CategoryCyclicReference as e:
        raise HTTPException(status_code=400, detail=str(e))
    return created


# --- Read ---
@router.get("", response_model=list[CategoryTreeItem])
async def get_categories(
    service: CategoryServiceDep,
    pool: asyncpg.Pool = Depends(get_db_pool),
    root_only: bool = Query(False, description="Вернуть только корневые категории (без подкатегорий)"),
    current_user: dict | None = Depends(security.get_current_user_optional),
):
    """Дерево категорий. Для компаний включает их собственные предложенные категории."""
    if current_user and current_user.get("user_type") == UserType.COMPANY:
        company_repo = CompanyRepository(pool)
        company = await company_repo.get_by_user_id(current_user["id"])
        if company:
            return await service.get_category_tree_for_company(company["id"], root_only=root_only)
    return await service.get_category_tree(root_only=root_only)

@router.get("/{category_id}", response_model=CategoryResponse)
async def get_category(category_id: int, service: CategoryServiceDep):
    """Получение категории по ID (Публичный)"""
    cat = await service.get_category_by_id(category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="Категория не найдена")
    return cat


# --- Suggestions (Company) ---

@router.post("/suggest", status_code=status.HTTP_201_CREATED)
async def suggest_categories(
    body: CategorySuggestRequest,
    service: CategoryServiceDep,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user: dict = Depends(security.get_current_user),
):
    """Предложить новые категории (Только компания).

    Можно создать корневую + подкатегорию в одном запросе через parent_index.
    """
    if current_user.get("user_type") != UserType.COMPANY:
        raise HTTPException(status_code=403, detail="Только компании могут предлагать категории")

    company_repo = CompanyRepository(pool)
    company = await company_repo.get_by_user_id(current_user["id"])
    if not company:
        raise HTTPException(status_code=404, detail="Компания не найдена")

    items = [item.model_dump() for item in body.categories]
    try:
        created = await service.suggest_categories(items, company["id"])
    except CategoryExists as e:
        raise HTTPException(status_code=409, detail=str(e))
    except CategoryCyclicReference as e:
        raise HTTPException(status_code=400, detail=str(e))

    return {"status": "success", "categories": created}


@router.delete("/suggest/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_suggested_category(
    category_id: int,
    service: CategoryServiceDep,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить предложенную категорию (только автор-компания, пока не верифицирована)."""
    if current_user.get("user_type") != UserType.COMPANY:
        raise HTTPException(status_code=403, detail="Только компании могут удалять предложенные категории")

    company_repo = CompanyRepository(pool)
    company = await company_repo.get_by_user_id(current_user["id"])
    if not company:
        raise HTTPException(status_code=404, detail="Компания не найдена")

    try:
        deleted = await service.delete_suggestion(category_id, company["id"])
    except CategoryExists as e:
        raise HTTPException(status_code=409, detail=str(e))
    except CategoryCyclicReference as e:
        raise HTTPException(status_code=409, detail=str(e))

    if not deleted:
        raise HTTPException(status_code=404, detail="Категория не найдена или уже верифицирована")


# --- Update ---
@router.patch("/reorder", status_code=status.HTTP_204_NO_CONTENT)
async def reorder_categories(
    items: list[CategoryReorderItem],
    service: CategoryServiceDep,
    _: AdminUserDep,
):
    """Обновить sort_order для нескольких категорий (Только админ)"""
    await service.reorder_categories(items)


@router.patch("/{category_id}", response_model=CategoryResponse)
async def update_category(
    category_id: int,
    category: CategoryUpdate,
    service: CategoryServiceDep,
    _: AdminUserDep,
):
    """Обновление категории (Только админ)"""
    try:
        updated = await service.update_category(category_id, category)
    except CategoryExists as e:
        raise HTTPException(status_code=409, detail=str(e))
    except CategoryCyclicReference as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not updated:
        raise HTTPException(status_code=404, detail="Категория не найдена")

    return updated


# --- Delete ---
@router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_category(
    category_id: int,
    service: CategoryServiceDep,
    current_user: AdminUserDep,
):
    """Удаление категории (Только админ)"""
    try:
        await service.delete_category(category_id, actor=audit_actor(current_user))
    except CategoryHasProducts as e:
        raise HTTPException(status_code=409, detail=str(e))


# --- Category Filters (mobile) ---
@router.get("/{category_id}/filters", response_model=list[FilterConfigResponse])
async def get_category_filters(category_id: int, service: CategoryServiceDep):
    """Конфиг фильтров для категории (Публичный).

    Возвращает список фильтруемых атрибутов: имя, тип фильтра, единица измерения,
    и имя поля Typesense для `facet_by`. Values не возвращаются — их отдаёт Typesense.
    Кешируется на 2 часа. Включает атрибуты родительских категорий.
    """
    return await service.get_filter_config(category_id)


# --- Category Attributes ---
@router.put("/{category_id}/attributes", status_code=status.HTTP_204_NO_CONTENT)
async def set_category_attributes(
    category_id: int,
    data: CategoryAttributesPut,
    service: CategoryServiceDep,
    _: AdminUserDep,
):
    """Заменить набор характеристик категории целиком (Только админ).

    Набор — одно решение, и сохраняется он одной транзакцией. Три соседние
    ручки ниже (POST / DELETE / PATCH по одной связке) остаются ради
    Jinja-админки и снимаются вместе с ней.
    """
    await service.set_attributes(category_id, data.attributes)


@router.post("/{category_id}/attributes/{attribute_id}", status_code=status.HTTP_201_CREATED)
async def add_attribute_to_category(
    category_id: int,
    attribute_id: int,
    service: CategoryServiceDep,
    _: AdminUserDep,
    sort_order: int = Query(0, description="Порядок сортировки"),
):
    """Связать атрибут с категорией (Только админ)"""
    # Можно добавить проверки существования категории и атрибута, но FK в БД сработает
    try:
        await service.add_attribute(category_id, attribute_id, sort_order)
        return {"status": "success", "message": "Атрибут добавлен к категории"}
    except Exception as e:
        # Ловим возможные ошибки (например, нарушение FK если нет такого ID)
        raise HTTPException(status_code=400, detail=str(e))

@router.delete("/{category_id}/attributes/{attribute_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_attribute_from_category(
    category_id: int,
    attribute_id: int,
    service: CategoryServiceDep,
    _: AdminUserDep,
):
    """Отвязать атрибут от категории (Только админ)"""
    await service.remove_attribute(category_id, attribute_id)

@router.patch("/{category_id}/attributes/{attribute_id}", status_code=status.HTTP_200_OK)
async def update_attribute_in_category(
    category_id: int,
    attribute_id: int,
    data: CategoryAttributeUpdate,
    service: CategoryServiceDep,
    _: AdminUserDep,
):
    """Обновить сортировку атрибута в категории (Только админ)"""
    updated = await service.update_attribute_sorting(category_id, attribute_id, data.sort_order)
    if not updated:
        raise HTTPException(status_code=404, detail="Связь категории и атрибута не найдена")

    return {"status": "success", "message": "Сортировка обновлена"}


# --- Category Images ---

@router.post("/{category_id}/image", status_code=status.HTTP_200_OK)
async def upload_category_image(
    category_id: int,
    service: CategoryServiceDep,
    _: AdminUserDep,
    file: UploadFile = File(...),
):
    """Загрузить изображение категории (Только админ)"""
    return await service.upload_image(category_id, file)


@router.post("/images/upload", response_model=CatalogImageFile, status_code=status.HTTP_201_CREATED)
async def upload_category_image_file(
    service: CategoryServiceDep,
    _: AdminUserDep,
    file: UploadFile = File(...),
):
    """Загрузить картинку категории до сохранения: в БД ничего не пишет, отдаёт адреса.

    Привязка — `PUT /{category_id}/image`. Так файл уезжает сразу при выборе,
    в том числе в форме новой категории (Только админ).
    """
    return await service.upload_image_file(file)


@router.put("/{category_id}/image", response_model=CatalogImageFile)
async def attach_category_image(
    category_id: int,
    data: CatalogImageFile,
    service: CategoryServiceDep,
    _: AdminUserDep,
):
    """Поставить в категорию картинку, загруженную через `POST /images/upload` (Только админ)."""
    return await service.attach_image(category_id, data.image_url, data.thumbnail_url)


@router.delete("/{category_id}/image", status_code=status.HTTP_204_NO_CONTENT)
async def delete_category_image(
    category_id: int,
    service: CategoryServiceDep,
    _: AdminUserDep,
):
    """Удалить изображение категории (Только админ)"""
    await service.delete_image(category_id)
