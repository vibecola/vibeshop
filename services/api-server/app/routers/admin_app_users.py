"""Экран «Пользователи» админки — аккаунты мобильного приложения.

Список с поиском, карточка со статистикой генераций и начисление генераций
(сотрудникам, чтобы не платили за свою же проверку). Только `build_web()`:
приложению этот экран не нужен, а формат меняется вместе с экраном.
"""
from __future__ import annotations

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Path, Query

from app.database import get_db_pool
from app.models.admin_app_users import (
    AppUserCard,
    AppUserGrantRequest,
    AppUserGrantResponse,
    AppUserListResponse,
    Provider,
)
from app.repositories.admin_app_users import AdminAppUsersRepository
from app.repositories.photo_generation import PhotoGenerationRepository
from app.services.admin_app_users import AdminAppUsersService
from app.utils.admin_auth import AdminUserDep

router = APIRouter(prefix="/admin/app-users", tags=["Admin App Users"])

AccountId = Annotated[int, Path(ge=1, le=2**63 - 1)]


def get_admin_app_users_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> AdminAppUsersService:
    return AdminAppUsersService(AdminAppUsersRepository(pool), PhotoGenerationRepository(pool))


ServiceDep = Annotated[AdminAppUsersService, Depends(get_admin_app_users_service)]


@router.get("", response_model=AppUserListResponse, summary="Аккаунты приложения: поиск и баланс")
async def list_app_users(
    _: AdminUserDep,
    service: ServiceDep,
    q: Annotated[str, Query(max_length=200, description="Почта, имя, телефон или id")] = "",
    provider: Annotated[Provider | None, Query(description="Способ входа")] = None,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> AppUserListResponse:
    return await service.list(q=q, provider=provider, offset=offset, limit=limit)


@router.get("/{account_id}", response_model=AppUserCard, summary="Карточка аккаунта: баланс и генерации")
async def get_app_user(
    account_id: AccountId,
    _: AdminUserDep,
    service: ServiceDep,
    days: Annotated[int, Query(description="Период графика: 7, 30 или 90 дней")] = 30,
) -> AppUserCard:
    return await service.card(account_id, days)


@router.post("/{account_id}/grant", response_model=AppUserGrantResponse, summary="Начислить баланс")
async def grant_app_user(
    account_id: AccountId,
    data: AppUserGrantRequest,
    current_user: AdminUserDep,
    service: ServiceDep,
) -> AppUserGrantResponse:
    return await service.grant(account_id, data, current_user.get("id"))
