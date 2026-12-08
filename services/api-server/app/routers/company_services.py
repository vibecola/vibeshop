"""Услуги компании: `/companies/me/services…` (кабинет) и
`/companies/{company_id}/services…` (админ). Публично услуги приезжают полем
`services` в карточке `GET /companies/{company_ref}` и по одной —
`GET /company-services/{service_ref}` (экран услуги по ссылке `/s/{code}`).

Подключается ПОСЛЕ companies.router: у соседа нет пути вида
`/companies/{a}/{b}` с переменным вторым сегментом, так что `me/services`
до него не доходит, а `/company-services/meta` живёт вне `/companies/…`,
иначе его перехватил бы `GET /companies/{company_ref}` (по той же причине там
и публичная ручка одной услуги). Внутри этого файла
ручки `me` объявлены раньше админских: `{company_id}` иначе поймал бы «me».
"""

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status

from app.database import get_db_pool
from app.models import UserType
from app.models.company_services import (
    CompanyServiceDetail,
    CompanyServiceIn,
    CompanyServiceResponse,
    CompanyServicesMeta,
    ServiceImageUploaded,
    services_meta,
)
from app.repositories.companies import CompanyRepository
from app.repositories.company_services import CompanyServicesRepository
from app.services.companies import CompanyService
from app.services.company_services import CompanyServicesService
from app.utils import security
from app.utils.short_code import resolve_id

router = APIRouter(tags=["Companies"])


def get_services_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> CompanyServicesService:
    return CompanyServicesService(CompanyServicesRepository(pool))


def get_company_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> CompanyService:
    return CompanyService(CompanyRepository(pool))


ServicesDep = Annotated[CompanyServicesService, Depends(get_services_service)]
CompanyDep = Annotated[CompanyService, Depends(get_company_service)]


async def _my_company_id(companies: CompanyService, current_user: dict) -> int:
    if current_user["user_type"] != UserType.COMPANY:
        raise HTTPException(status_code=403, detail="Только компании могут редактировать услуги")
    return await companies.get_company_id_by_user_id(current_user["id"])


def _require_admin(current_user: dict) -> None:
    if current_user["user_type"] != UserType.ADMIN:
        raise HTTPException(
            status_code=403, detail="Только администраторы могут редактировать услуги других компаний"
        )


@router.get("/company-services/meta", response_model=CompanyServicesMeta)
async def get_services_meta() -> CompanyServicesMeta:
    """Справочники услуг: типы, форматы цены, единицы — с подписями и лимитами."""
    return services_meta()


# После /meta: иначе «meta» ушло бы сюда как service_ref (и получило бы 404).
@router.get("/company-services/{service_ref}", response_model=CompanyServiceDetail)
async def get_service(
    service_ref: str,
    service: ServicesDep,
    current_user: dict | None = Depends(security.get_current_user_optional),
):
    """Одна услуга по id или share-коду (`/s/{code}`) — экран услуги в
    приложении и переход по ссылке. Публична опубликованная услуга публичной
    компании; владелец и админ видят и черновик. Остальным — 404."""
    service_id = resolve_id(service_ref)
    if service_id is None:
        raise HTTPException(status_code=404, detail="Услуга не найдена")
    return await service.get_visible_service(service_id, current_user)


# --- Кабинет -----------------------------------------------------------------

@router.get("/companies/me/services", response_model=list[CompanyServiceResponse])
async def get_my_services(
    service: ServicesDep,
    companies: CompanyDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Услуги своей компании в порядке показа."""
    company_id = await _my_company_id(companies, current_user)
    return await service.get_services(company_id)


@router.post(
    "/companies/me/services",
    response_model=CompanyServiceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_my_service(
    data: CompanyServiceIn,
    service: ServicesDep,
    companies: CompanyDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Добавить услугу своей компании — в конец списка."""
    company_id = await _my_company_id(companies, current_user)
    return await service.create_service(company_id, data)


@router.post("/companies/me/services/images", response_model=ServiceImageUploaded)
async def upload_my_service_image(
    service: ServicesDep,
    companies: CompanyDep,
    file: UploadFile = File(..., description="Фото услуги (JPEG/PNG/WebP/HEIC, до 20 МБ)"),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить фото для услуги. Адрес сохраняется вместе с услугой."""
    company_id = await _my_company_id(companies, current_user)
    return await service.upload_image(company_id, file)


@router.get("/companies/me/services/{service_id}", response_model=CompanyServiceResponse)
async def get_my_service(
    service_id: int,
    service: ServicesDep,
    companies: CompanyDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Одна услуга своей компании."""
    company_id = await _my_company_id(companies, current_user)
    return await service.get_service(company_id, service_id)


@router.put("/companies/me/services/{service_id}", response_model=CompanyServiceResponse)
async def update_my_service(
    service_id: int,
    data: CompanyServiceIn,
    service: ServicesDep,
    companies: CompanyDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Сохранить услугу своей компании целиком."""
    company_id = await _my_company_id(companies, current_user)
    return await service.update_service(company_id, service_id, data)


@router.delete("/companies/me/services/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_service(
    service_id: int,
    service: ServicesDep,
    companies: CompanyDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить услугу своей компании."""
    company_id = await _my_company_id(companies, current_user)
    await service.delete_service(company_id, service_id)


# --- Админ -------------------------------------------------------------------

@router.get("/companies/{company_id}/services", response_model=list[CompanyServiceResponse])
async def get_company_services(
    company_id: int,
    service: ServicesDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Услуги компании (админ)."""
    _require_admin(current_user)
    return await service.get_services(company_id)


@router.post(
    "/companies/{company_id}/services",
    response_model=CompanyServiceResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_company_service(
    company_id: int,
    data: CompanyServiceIn,
    service: ServicesDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Добавить услугу компании (админ)."""
    _require_admin(current_user)
    return await service.create_service(company_id, data)


@router.post("/companies/{company_id}/services/images", response_model=ServiceImageUploaded)
async def upload_company_service_image(
    company_id: int,
    service: ServicesDep,
    file: UploadFile = File(..., description="Фото услуги (JPEG/PNG/WebP/HEIC, до 20 МБ)"),
    current_user: dict = Depends(security.get_current_user),
):
    """Загрузить фото для услуги компании (админ)."""
    _require_admin(current_user)
    return await service.upload_image(company_id, file)


@router.get(
    "/companies/{company_id}/services/{service_id}", response_model=CompanyServiceResponse
)
async def get_company_service_item(
    company_id: int,
    service_id: int,
    service: ServicesDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Одна услуга компании (админ)."""
    _require_admin(current_user)
    return await service.get_service(company_id, service_id)


@router.put(
    "/companies/{company_id}/services/{service_id}", response_model=CompanyServiceResponse
)
async def update_company_service(
    company_id: int,
    service_id: int,
    data: CompanyServiceIn,
    service: ServicesDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Сохранить услугу компании целиком (админ)."""
    _require_admin(current_user)
    return await service.update_service(company_id, service_id, data)


@router.delete(
    "/companies/{company_id}/services/{service_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_company_service(
    company_id: int,
    service_id: int,
    service: ServicesDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить услугу компании (админ)."""
    _require_admin(current_user)
    await service.delete_service(company_id, service_id)
