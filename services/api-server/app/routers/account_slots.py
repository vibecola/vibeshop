"""Запомненные аккаунты браузера: список, переключение, «забыть» (NEC-584).

Устройство — в `app/services/account_slots.py`. Здесь только куки.

Роутер в `build_web()`, а не в `build_v1()`, по той же причине, что
`auth_session`: обе куки, refresh и `account_slots`, стоят на
`path=/api/auth`, и под `/api/v1/auth/...` браузер их не принесёт. Приложению
переключатель не нужен — у него своя авторизация.

Ни одна ручка здесь не отвечает 401. Список гость получает пустым и с 200:
его спрашивает страница входа на каждой загрузке, а CrowdSec банит за POST с
401 (подробности в `auth_session.py`). Отказ переключения — 409.
"""

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from app.routers.users import (
    AccountSlotServiceDep,
    _set_access_cookie,
    _set_refresh_cookie,
    _set_slots_cookie,
)
from app.services.account_slots import SLOTS_COOKIE
from app.utils.rate_limit import limiter

router = APIRouter(tags=["Users"])


class AccountCardResponse(BaseModel):
    user_id: int
    username: str | None
    login: str | None = Field(None, description="Логин или почта — чем войти заново, когда `expired`")
    user_type: str
    name: str
    avatar: str | None
    current: bool
    expired: bool


class AccountListResponse(BaseModel):
    accounts: list[AccountCardResponse]


class AccountTarget(BaseModel):
    user_id: int = Field(..., gt=0)


@router.get(
    "/auth/accounts",
    response_model=AccountListResponse,
    summary="Аккаунты, в которые входили в этом браузере",
    description=(
        "Всегда 200. Текущий аккаунт первым (`current: true`), дальше отложенные входы. "
        "`expired: true` — вход истёк или отозван: переключиться нельзя, только войти паролем."
    ),
)
async def list_accounts(request: Request, response: Response, service: AccountSlotServiceDep):
    cards, new_raw = await service.list_accounts(
        request.cookies.get("refresh_token"), request.cookies.get(SLOTS_COOKIE)
    )
    if new_raw is not None:
        _set_slots_cookie(response, new_raw)
    return AccountListResponse(accounts=[AccountCardResponse(**card.__dict__) for card in cards])


@router.post(
    "/auth/accounts/switch",
    summary="Переключиться на запомненный аккаунт",
    description=(
        "Выбранный вход становится активным (ротация его refresh), текущий откладывается. "
        "`409` — вход истёк, нужен пароль; `404` — аккаунта нет среди запомненных."
    ),
)
@limiter.limit("30/minute")
async def switch_account(
    request: Request,
    response: Response,
    body: AccountTarget,
    service: AccountSlotServiceDep,
):
    ip = request.client.host if request.client else None
    access, refresh, slots = await service.switch(
        body.user_id,
        request.cookies.get("access_token"),
        request.cookies.get("refresh_token"),
        request.cookies.get(SLOTS_COOKIE),
        ip,
        request.headers.get("user-agent"),
        request.app.state.pool,
    )
    _set_access_cookie(response, access)
    _set_refresh_cookie(response, refresh)
    _set_slots_cookie(response, slots)
    return {"status": "success", "user_id": body.user_id}


@router.post(
    "/auth/accounts/forget",
    summary="Убрать запомненный аккаунт с устройства",
    description="Отзывает отложенный вход и убирает его из списка. Текущий аккаунт этим не закрыть.",
)
@limiter.limit("30/minute")
async def forget_account(
    request: Request,
    response: Response,
    body: AccountTarget,
    service: AccountSlotServiceDep,
):
    slots = await service.forget(
        body.user_id, request.cookies.get("refresh_token"), request.cookies.get(SLOTS_COOKIE)
    )
    _set_slots_cookie(response, slots)
    return {"status": "success"}
