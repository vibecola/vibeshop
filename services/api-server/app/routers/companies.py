from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status

from app.database import get_db_pool
from app.models import (
    CompanyAdminUpdate,
    CompanyBranchCreate,
    CompanyBranchNearbyResponse,
    CompanyBranchResponse,
    CompanyBranchUpdate,
    CompanyContactResponse,
    CompanyCreate,
    CompanyPhoneResponse,
    CompanyPhonesReplace,
    CompanyUpdate,
    PriorityRankSetRequest,
    UserType,
)
from app.models.companies import CompanyFeedFeatured, CompanyLogoFile
from app.models.specialists import ContactsReplace
from app.repositories.companies import CompanyRepository
from app.services.companies import CompanyService
from app.utils import security
from app.utils.rate_limit import limiter
from app.utils.short_code import resolve_id

router = APIRouter(tags=["Companies"])


# --- Dependencies ---

def get_company_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> CompanyRepository:
    return CompanyRepository(pool)

def get_company_service(repo: CompanyRepository = Depends(get_company_repository)) -> CompanyService:
    return CompanyService(repo)

CompanyServiceDep = Annotated[CompanyService, Depends(get_company_service)]


# --- Create ---
@router.post('/companies', status_code=status.HTTP_201_CREATED)
async def create_company(
    company: CompanyCreate,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user)
) -> dict:
    """Создать новую компанию"""
    company_id = await service.create_company(company, current_user)
    return {"company_id": company_id}


# --- Read ---
@router.get('/companies', status_code=status.HTTP_200_OK)
async def get_all_companies(
    service: CompanyServiceDep,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1),
    current_user: dict | None = Depends(security.get_current_user_optional)
) -> dict:
    """Получить все компании (скрытые не видны, если вы не владелец) с пагинацией"""
    return await service.get_all_companies(page, size, current_user)


@router.get('/companies/me', status_code=status.HTTP_200_OK)
async def get_my_company(
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user)
) -> dict:
    """Получить компанию текущего пользователя"""
    return await service.get_company_by_user_id(current_user['id'])


@router.get('/companies/{company_ref}', status_code=status.HTTP_200_OK)
async def get_company_by_id(
    company_ref: str,
    service: CompanyServiceDep,
    current_user: dict | None = Depends(security.get_current_user_optional)
) -> dict:
    """Получить компанию по числовому ID или буквенному share-коду (/c/{code})."""
    company_id = resolve_id(company_ref)
    if company_id is None:
        raise HTTPException(status_code=404, detail="Компания не найдена")
    return await service.get_company_by_id(company_id, current_user)


@router.get('/companies/{company_id}/admin', status_code=status.HTTP_200_OK)
async def get_company_admin(
    company_id: int,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
) -> dict:
    """Полный профиль компании для администратора (без ограничений видимости)."""
    if current_user['user_type'] != UserType.ADMIN:
        raise HTTPException(status_code=403, detail="Только администраторы могут просматривать этот эндпоинт")
    return await service.get_company_admin(company_id)


# --- Update ---
@router.patch('/companies/me')
async def update_my_company(
    company_update: CompanyUpdate,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Обновить информацию о своей компании (включая города через city_ids)."""
    if current_user['user_type'] != UserType.COMPANY:
        raise HTTPException(status_code=403, detail="Только компании могут редактировать свой профиль")

    company = await service.get_company_by_user_id(current_user['id'])
    if not company:
        raise HTTPException(status_code=404, detail="Компания не найдена")

    updated = await service.update_company(company['id'], company_update, current_user)
    return updated


@router.patch('/companies/{company_id}')
async def update_company(
    company_id: int,
    company_update: CompanyAdminUpdate,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Обновить информацию о компании (админ)"""
    updated = await service.update_company(company_id, company_update, current_user)
    return updated


# --- Logo ---
@router.post('/companies/me/logo')
async def upload_my_logo(
    service: CompanyServiceDep,
    file: UploadFile = File(...),
    current_user: dict = Depends(security.get_current_user)
):
    """Загрузить логотип для своей компании."""
    if current_user['user_type'] != UserType.COMPANY:
        raise HTTPException(status_code=403, detail="Только компании могут загружать логотип")

    company = await service.get_company_by_user_id(current_user['id'])
    if not company:
        raise HTTPException(status_code=404, detail="Компания не найдена")

    return await service.upload_logo(company['id'], file, current_user)


async def _my_company_id(service: CompanyService, current_user: dict, action: str) -> int:
    if current_user['user_type'] != UserType.COMPANY:
        raise HTTPException(status_code=403, detail=f"Только компании могут {action}")
    company = await service.get_company_by_user_id(current_user['id'])
    if not company:
        raise HTTPException(status_code=404, detail="Компания не найдена")
    return company['id']


# Файл ложится в бакет, ни к чему не привязанный, — от засыпания бакета
# сторожит только частота. Выбрать логотип десять раз подряд — уже много.
@router.post('/companies/me/logo/upload', response_model=CompanyLogoFile, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def upload_my_logo_file(
    request: Request,
    service: CompanyServiceDep,
    file: UploadFile = File(...),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить логотип своей компании до сохранения: в БД ничего не пишет, отдаёт адреса.

    Поставить его — `PUT /companies/me/logo` с этими адресами.
    """
    company_id = await _my_company_id(service, current_user, "загружать логотип")
    return await service.upload_logo_file(company_id, file, current_user)


@router.put('/companies/me/logo', response_model=CompanyLogoFile)
async def attach_my_logo(
    data: CompanyLogoFile,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Поставить своей компании логотип, загруженный через `POST /companies/me/logo/upload`."""
    company_id = await _my_company_id(service, current_user, "менять логотип")
    return await service.attach_logo(company_id, data.logo_url, data.logo_thumbnail, current_user)


@router.delete('/companies/me/logo', status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_logo(
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Удалить логотип своей компании."""
    if current_user['user_type'] != UserType.COMPANY:
        raise HTTPException(status_code=403, detail="Только компании могут удалять логотип")

    company = await service.get_company_by_user_id(current_user['id'])
    if not company:
        raise HTTPException(status_code=404, detail="Компания не найдена")

    await service.delete_logo(company['id'], current_user)


@router.post('/companies/{company_id}/logo')
async def upload_logo(
    company_id: int,
    service: CompanyServiceDep,
    file: UploadFile = File(...),
    current_user: dict = Depends(security.get_current_user)
):
    """Загрузить логотип компании (админ)"""
    return await service.upload_logo(company_id, file, current_user)


@router.post('/companies/{company_id}/logo/upload', response_model=CompanyLogoFile,
             status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def upload_logo_file(
    request: Request,
    company_id: int,
    service: CompanyServiceDep,
    file: UploadFile = File(...),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить логотип компании до сохранения (админ): в БД ничего не пишет."""
    return await service.upload_logo_file(company_id, file, current_user)


@router.put('/companies/{company_id}/logo', response_model=CompanyLogoFile)
async def attach_logo(
    company_id: int,
    data: CompanyLogoFile,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Поставить компании логотип, загруженный через `POST /companies/{id}/logo/upload` (админ)."""
    return await service.attach_logo(company_id, data.logo_url, data.logo_thumbnail, current_user)


@router.delete('/companies/{company_id}/logo', status_code=status.HTTP_204_NO_CONTENT)
async def delete_logo(
    company_id: int,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Удалить логотип компании (админ)"""
    await service.delete_logo(company_id, current_user)


# --- Contacts ---
@router.put('/companies/me/contacts', response_model=list[CompanyContactResponse])
async def replace_my_contacts(
    data: ContactsReplace,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Полностью заменить контакты своей компании."""
    if current_user['user_type'] != UserType.COMPANY:
        raise HTTPException(status_code=403, detail="Только компании могут редактировать контакты")

    company = await service.get_company_by_user_id(current_user['id'])
    if not company:
        raise HTTPException(status_code=404, detail="Компания не найдена")

    contacts = [{"name": c.name, "value": c.value} for c in data.contacts]
    return await service.replace_contacts(company['id'], contacts)


@router.delete('/companies/me/contacts/{contact_id}', status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_contact(
    contact_id: int,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить контакт своей компании."""
    if current_user['user_type'] != UserType.COMPANY:
        raise HTTPException(status_code=403, detail="Только компании могут удалять контакты")

    company = await service.get_company_by_user_id(current_user['id'])
    if not company:
        raise HTTPException(status_code=404, detail="Компания не найдена")

    await service.delete_contact(company['id'], contact_id)


@router.put('/companies/{company_id}/contacts', response_model=list[CompanyContactResponse])
async def replace_company_contacts(
    company_id: int,
    data: ContactsReplace,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Полностью заменить контакты компании (админ)."""
    if current_user['user_type'] != UserType.ADMIN:
        raise HTTPException(
            status_code=403,
            detail="Только администраторы могут редактировать контакты других компаний",
        )
    contacts = [{"name": c.name, "value": c.value} for c in data.contacts]
    return await service.replace_contacts(company_id, contacts)


# --- Branches (точки/филиалы) ---
@router.get(
    '/companies/{company_id}/branches/nearby',
    response_model=list[CompanyBranchNearbyResponse],
)
async def get_nearby_branches(
    company_id: int,
    service: CompanyServiceDep,
    lat: float | None = Query(None, ge=-90, le=90, description="Широта пользователя"),
    lon: float | None = Query(None, ge=-180, le=180, description="Долгота пользователя"),
    city_id: int | None = Query(None, ge=1, description="Город пользователя (если геолокации нет)"),
    radius_km: float = Query(50, gt=0, le=1000, description="Радиус поиска, км (с lat/lon или city_id)"),
    limit: int = Query(50, ge=1, le=100, description="Максимум точек в ответе"),
):
    """Точки (филиалы) компании относительно координат пользователя или его города.

    Публичный эндпоинт для мобильного приложения. С координатами (`lat` + `lon`)
    отдаёт филиалы в радиусе `radius_km`, отсортированные по возрастанию
    расстояния (`distance_km`, округлено до сотых); точки без координат при этом
    не попадают в выдачу.

    Если геолокации нет, можно передать `city_id` — точкой отсчёта станет центр
    города, всё остальное работает так же. Радиус шире города захватит и точку
    на трассе рядом с ним. Без координат и без города — все филиалы компании
    (расстояние null).
    """
    if (lat is None) != (lon is None):
        raise HTTPException(
            status_code=400, detail="Нужно передать обе координаты (lat и lon) или ни одной"
        )
    if lat is not None and city_id is not None:
        raise HTTPException(
            status_code=400, detail="Передайте либо координаты, либо город, но не оба"
        )
    return await service.get_branches_nearby(
        company_id, lat, lon, radius_km * 1000, limit, city_id
    )


def _branch_create_to_dict(data: CompanyBranchCreate) -> dict:
    return {
        "name": data.name,
        "address": data.address.model_dump(),
    }


@router.post('/companies/me/branches', response_model=CompanyBranchResponse, status_code=status.HTTP_201_CREATED)
async def create_my_branch(
    data: CompanyBranchCreate,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Добавить точку/филиал своей компании."""
    if current_user['user_type'] != UserType.COMPANY:
        raise HTTPException(status_code=403, detail="Только компании могут добавлять филиалы")
    company = await service.get_company_by_user_id(current_user['id'])
    return await service.create_branch(company['id'], _branch_create_to_dict(data))


@router.patch('/companies/me/branches/{branch_id}', response_model=CompanyBranchResponse)
async def update_my_branch(
    branch_id: int,
    data: CompanyBranchUpdate,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Обновить точку/филиал своей компании."""
    if current_user['user_type'] != UserType.COMPANY:
        raise HTTPException(status_code=403, detail="Только компании могут редактировать филиалы")
    company = await service.get_company_by_user_id(current_user['id'])
    return await service.update_branch(company['id'], branch_id, data.model_dump(exclude_unset=True))


@router.delete('/companies/me/branches/{branch_id}', status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_branch(
    branch_id: int,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить точку/филиал своей компании."""
    if current_user['user_type'] != UserType.COMPANY:
        raise HTTPException(status_code=403, detail="Только компании могут удалять филиалы")
    company = await service.get_company_by_user_id(current_user['id'])
    await service.delete_branch(company['id'], branch_id)


@router.post(
    '/companies/{company_id}/branches',
    response_model=CompanyBranchResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_company_branch(
    company_id: int,
    data: CompanyBranchCreate,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Добавить точку/филиал компании (админ)."""
    if current_user['user_type'] != UserType.ADMIN:
        raise HTTPException(status_code=403, detail="Только администраторы могут редактировать филиалы других компаний")
    return await service.create_branch(company_id, _branch_create_to_dict(data))


@router.patch('/companies/{company_id}/branches/{branch_id}', response_model=CompanyBranchResponse)
async def update_company_branch(
    company_id: int,
    branch_id: int,
    data: CompanyBranchUpdate,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Обновить точку/филиал компании (админ)."""
    if current_user['user_type'] != UserType.ADMIN:
        raise HTTPException(status_code=403, detail="Только администраторы могут редактировать филиалы других компаний")
    return await service.update_branch(company_id, branch_id, data.model_dump(exclude_unset=True))


@router.delete('/companies/{company_id}/branches/{branch_id}', status_code=status.HTTP_204_NO_CONTENT)
async def delete_company_branch(
    company_id: int,
    branch_id: int,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить точку/филиал компании (админ)."""
    if current_user['user_type'] != UserType.ADMIN:
        raise HTTPException(status_code=403, detail="Только администраторы могут удалять филиалы других компаний")
    await service.delete_branch(company_id, branch_id)


# --- Phones ---
@router.put('/companies/me/phones', response_model=list[CompanyPhoneResponse])
async def replace_my_phones(
    data: CompanyPhonesReplace,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Полностью заменить телефоны своей компании."""
    if current_user['user_type'] != UserType.COMPANY:
        raise HTTPException(status_code=403, detail="Только компании могут редактировать телефоны")
    company = await service.get_company_by_user_id(current_user['id'])
    phones = [{"value": p.value, "name": p.name, "branch_id": p.branch_id, "city_id": p.city_id} for p in data.phones]
    return await service.replace_phones(company['id'], phones)


@router.put('/companies/{company_id}/phones', response_model=list[CompanyPhoneResponse])
async def replace_company_phones(
    company_id: int,
    data: CompanyPhonesReplace,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Полностью заменить телефоны компании (админ)."""
    if current_user['user_type'] != UserType.ADMIN:
        raise HTTPException(
            status_code=403,
            detail="Только администраторы могут редактировать телефоны других компаний",
        )
    phones = [{"value": p.value, "name": p.name, "branch_id": p.branch_id, "city_id": p.city_id} for p in data.phones]
    return await service.replace_phones(company_id, phones)


# --- Лента каталога: выбранные товары ---
async def _my_feed_company_id(service: CompanyService, current_user: dict) -> int:
    if current_user['user_type'] != UserType.COMPANY:
        raise HTTPException(status_code=403, detail="Только компании могут выбирать товары для ленты")
    company = await service.get_company_by_user_id(current_user['id'])
    if not company:
        raise HTTPException(status_code=404, detail="Компания не найдена")
    return int(company['id'])


@router.get('/companies/me/feed-featured', response_model=CompanyFeedFeatured)
async def get_my_feed_featured(
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Товары, выбранные своей компанией для первого показа в ленте каталога."""
    company_id = await _my_feed_company_id(service, current_user)
    return CompanyFeedFeatured(product_ids=await service.get_feed_featured(company_id))


@router.put('/companies/me/feed-featured', response_model=CompanyFeedFeatured)
async def set_my_feed_featured(
    data: CompanyFeedFeatured,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Заменить выбор: в ленте каталога компания открывается одним из этих
    товаров (если он есть в разделе), иначе случайным своим. Пустой список
    снимает выбор."""
    company_id = await _my_feed_company_id(service, current_user)
    return CompanyFeedFeatured(product_ids=await service.set_feed_featured(company_id, data.product_ids))


@router.put('/companies/{company_id}/feed-featured', response_model=CompanyFeedFeatured)
async def set_company_feed_featured(
    company_id: int,
    data: CompanyFeedFeatured,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """То же для любой компании (только админ)."""
    if current_user['user_type'] != UserType.ADMIN:
        raise HTTPException(status_code=403, detail="Только администраторы могут менять выбор другой компании")
    return CompanyFeedFeatured(product_ids=await service.set_feed_featured(company_id, data.product_ids))


# --- Priority ---
@router.put('/companies/priority', status_code=status.HTTP_204_NO_CONTENT)
async def set_companies_priority(
    data: PriorityRankSetRequest,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Задать кураторский порядок выдачи компаний (только админ).

    Порядок id в массиве = порядок выдачи. Компании, ранее входившие
    в список и не попавшие в новый — теряют приоритет."""
    if current_user['user_type'] != UserType.ADMIN:
        raise HTTPException(status_code=403, detail="Только администраторы могут управлять приоритетом выдачи")
    await service.set_priority(data.ids)


# --- Verification ---
@router.post('/companies/{company_id}/verify', status_code=status.HTTP_200_OK)
async def verify_company(
    company_id: int,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Верифицировать компанию (только админ)."""
    if current_user['user_type'] != UserType.ADMIN:
        raise HTTPException(status_code=403, detail="Только администраторы могут верифицировать компании")
    return await service.set_verified(company_id, is_verified=True)


@router.post('/companies/{company_id}/unverify', status_code=status.HTTP_200_OK)
async def unverify_company(
    company_id: int,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Снять верификацию с компании (только админ)."""
    if current_user['user_type'] != UserType.ADMIN:
        raise HTTPException(status_code=403, detail="Только администраторы могут снимать верификацию")
    return await service.set_verified(company_id, is_verified=False)


# --- Delete ---
@router.delete('/companies/{company_id}', status_code=status.HTTP_204_NO_CONTENT)
async def delete_company(
    company_id: int,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Удалить компанию (soft delete)"""
    await service.delete_company(company_id, current_user)


@router.post('/companies/{company_id}/restore', status_code=status.HTTP_200_OK)
async def restore_company(
    company_id: int,
    service: CompanyServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Восстановить компанию"""
    await service.restore_company(company_id, current_user)
