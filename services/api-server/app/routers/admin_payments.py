"""Админский раздел «Платежи»: лента операций, карточка, проверки, опрос банка.

Доступ двухступенчатый. Обычные ручки требуют и admin-cookie, и токен раздела
(X-Payments-Token), который выдаётся в обмен на пин-код и живёт в Redis 30 мин
(см. app/utils/payments_admin_auth.py). Токена нет или он протух — 403, и фронт
показывает экран пин-кода, не выкидывая админа из панели.

Роутер подключается в api_versions ПОСЛЕ admin_router: у того уже есть
/admin/payments/settings, и порядок гарантирует, что этот путь и дальше
попадает к нему, а не в /operations-ветку.
"""
from datetime import datetime
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response

from app.clients.payment_registry import build_payment_clients
from app.database import get_db_pool
from app.models.admin_payments import (
    AdminOperationDetail,
    AdminOperationsResponse,
    BalanceSyncResponse,
    OperationKind,
    PaymentsSessionResponse,
    PaymentsUnlockRequest,
    PaymentsUnlockResponse,
    PollResponse,
    ProblemsResponse,
)
from app.config import settings
from app.redis import get_redis
from app.repositories.admin_payments import AdminPaymentsRepository
from app.repositories.payments import PaymentsRepository
from app.services.admin_payments import AdminPaymentsService
from app.utils.admin_auth import AdminUserDep
from app.utils.payments_admin_auth import PaymentsAdminDep, resolve_token
from app.utils.rate_limit import limiter

router = APIRouter(prefix="/admin/payments", tags=["Admin Payments"])


def get_admin_payments_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> AdminPaymentsService:
    # Клиенты эквайринга нужны только кнопке «Опросить банк»; поднимаем их
    # здесь же, чтобы не заводить второй реестр.
    return AdminPaymentsService(
        AdminPaymentsRepository(pool),
        PaymentsRepository(pool),
        build_payment_clients(),
    )


ServiceDep = Annotated[AdminPaymentsService, Depends(get_admin_payments_service)]


# --------------------------------------------------------------- пин-доступ

@router.post(
    "/unlock",
    response_model=PaymentsUnlockResponse,
    summary="Открыть раздел по пин-коду",
)
# Пин короткий, поэтому перебор режется дважды: лимитом по IP здесь и
# счётчиком неудач по админу внутри сервиса.
@limiter.limit("10/minute")
async def unlock(
    request: Request,
    body: PaymentsUnlockRequest,
    service: ServiceDep,
    current_user: AdminUserDep,
) -> PaymentsUnlockResponse:
    redis = await get_redis(request)
    token, ttl = await service.unlock(redis, body.code, current_user)
    return PaymentsUnlockResponse(token=token, expires_in=ttl)


@router.post("/lock", status_code=204, summary="Закрыть раздел досрочно")
async def lock(
    request: Request,
    service: ServiceDep,
    current_user: AdminUserDep,
    x_payments_token: str | None = Header(None, alias="X-Payments-Token"),
):
    redis = await get_redis(request)
    await service.lock(redis, x_payments_token)
    return Response(status_code=204)


@router.get(
    "/session",
    response_model=PaymentsSessionResponse,
    summary="Жив ли доступ к разделу",
)
async def session_state(
    request: Request,
    current_user: AdminUserDep,
    x_payments_token: str | None = Header(None, alias="X-Payments-Token"),
) -> PaymentsSessionResponse:
    """Отвечает 200 и в закрытом состоянии.

    Это проверка на входе в страницу: «доступа нет» — не ошибка, а нормальный
    ответ, по которому фронт рисует экран пин-кода.
    """
    redis = await get_redis(request)
    try:
        ttl = await resolve_token(redis, x_payments_token, current_user.get("id"))
    except HTTPException:
        return PaymentsSessionResponse(
            unlocked=False, code_length=settings.PAYMENTS_ADMIN_PIN_LENGTH
        )
    return PaymentsSessionResponse(
        unlocked=True,
        expires_in=ttl,
        code_length=settings.PAYMENTS_ADMIN_PIN_LENGTH,
    )


# -------------------------------------------------------------------- лента

@router.get(
    "/operations",
    response_model=AdminOperationsResponse,
    summary="Лента операций: пополнения и списания",
)
async def list_operations(
    service: ServiceDep,
    current_user: PaymentsAdminDep,
    search: str | None = Query(None, max_length=200),
    op_status: str | None = Query(
        None, alias="status", pattern="^(pending|succeeded|failed|expired)$"
    ),
    direction: str | None = Query(None, pattern="^(credit|debit)$"),
    kind: str | None = Query(None, pattern="^(payment|transaction)$"),
    # Точный номер операции — для перехода по номеру заказа из кабинета банка
    # (topup-7) или по TXN-754 из ленты. Работает вместе с kind: нумерация
    # payments.payments и customer.transactions независимая.
    op_id: int | None = Query(None, ge=1),
    account_id: int | None = Query(None, ge=1),
    errors_only: bool = Query(False),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> AdminOperationsResponse:
    return await service.list_operations(
        search=search,
        status=op_status,
        direction=direction,
        kind=kind,
        op_id=op_id,
        account_id=account_id,
        errors_only=errors_only,
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/operations/{kind}/{op_id}",
    response_model=AdminOperationDetail,
    summary="Карточка операции: платёж, аккаунт, леджер",
)
async def get_operation(
    kind: OperationKind,
    op_id: int,
    service: ServiceDep,
    current_user: PaymentsAdminDep,
) -> AdminOperationDetail:
    return await service.get_operation(kind=kind.value, op_id=op_id)


@router.post(
    "/operations/payment/{payment_id}/poll",
    response_model=PollResponse,
    summary="Опросить банк по платежу",
)
# Опрос ходит во внешний шлюз: без лимита кнопку можно зажать и получить
# бан терминала со стороны эквайера.
@limiter.limit("30/minute")
async def poll_payment(
    request: Request,
    payment_id: int,
    service: ServiceDep,
    current_user: PaymentsAdminDep,
) -> PollResponse:
    return await service.poll_payment(payment_id, current_user.get("id"))


@router.post(
    "/accounts/{account_id}/sync-balance",
    response_model=BalanceSyncResponse,
    summary="Привести баланс аккаунта к сумме транзакций",
)
# Единственная ручка раздела, меняющая деньги клиента: лимит здесь не про
# нагрузку, а про «зажатую кнопку» и случайные повторы.
@limiter.limit("20/minute")
async def sync_balance(
    request: Request,
    account_id: int,
    service: ServiceDep,
    current_user: PaymentsAdminDep,
) -> BalanceSyncResponse:
    return await service.sync_balance(account_id, current_user.get("id"))


# ----------------------------------------------------------------- проблемы

@router.get(
    "/problems",
    response_model=ProblemsResponse,
    summary="Автоматические проверки денег",
)
async def problems(
    service: ServiceDep,
    current_user: PaymentsAdminDep,
    hung_threshold_hours: int = Query(24, ge=1, le=168),
) -> ProblemsResponse:
    return await service.problems(hung_threshold_hours=hung_threshold_hours)
