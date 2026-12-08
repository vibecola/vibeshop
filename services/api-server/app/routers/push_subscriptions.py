"""Устройства текущего логина, получающие уведомления о новых заказах (NEC-456)."""

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Request, Response, status

from app.database import get_db_pool
from app.models.push_subscriptions import PushDeviceResponse, PushPublicKeyResponse, PushSubscriptionCreate
from app.repositories.push_subscriptions import PushSubscriptionRepository
from app.services.push_subscriptions import PushSubscriptionService
from app.utils import security
from app.utils.rate_limit import limiter

router = APIRouter(prefix="/users/me/push-subscriptions", tags=["Push Notifications"])


def get_push_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> PushSubscriptionService:
    return PushSubscriptionService(PushSubscriptionRepository(pool))


PushServiceDep = Annotated[PushSubscriptionService, Depends(get_push_service)]


@router.get("/key", response_model=PushPublicKeyResponse)
async def get_public_key(
    service: PushServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return PushPublicKeyResponse(public_key=service.public_key())


@router.get("", response_model=list[PushDeviceResponse])
async def list_devices(
    service: PushServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.list_devices(current_user)


# По адресу из подписки сервер потом шлёт запросы, а /test шлёт сразу: лимит
# не даёт перебирать через них адреса.
@router.put("", response_model=PushDeviceResponse)
@limiter.limit("10/minute")
async def subscribe(
    request: Request,
    body: PushSubscriptionCreate,
    service: PushServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    # User-Agent — из заголовка, а не из тела: его пишет сам браузер.
    return await service.subscribe(current_user, body, request.headers.get("user-agent", ""))


@router.delete("/{subscription_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_device(
    subscription_id: int,
    service: PushServiceDep,
    current_user: dict = Depends(security.get_current_user),
) -> Response:
    await service.remove(current_user, subscription_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{subscription_id}/test", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("10/minute")
async def send_test(
    request: Request,
    subscription_id: int,
    service: PushServiceDep,
    current_user: dict = Depends(security.get_current_user),
) -> Response:
    await service.send_test(current_user, subscription_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
