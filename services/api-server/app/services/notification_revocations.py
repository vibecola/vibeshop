"""Доставка отзывов мобильных регистраций после перезапуска или сбоя сети."""

import asyncio
import re
from datetime import datetime

from fastapi import HTTPException

from app.clients import notifications
from app.repositories.notification_revocations import NotificationRevocationRepository
from app.utils.logging import get_logger
from generated import notifications_pb2 as pb

logger = get_logger("services.notification_revocations")
_DEVICE_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def supports_device_id(device_id: str | None) -> bool:
    return isinstance(device_id, str) and _DEVICE_ID.fullmatch(device_id) is not None


def _removal_request(
    account_id: int, device_id: str | None, revoked_at: datetime
) -> tuple[str, pb.Account | pb.RemoveDeviceRequest]:
    cutoff = revoked_at.isoformat()
    if device_id is None:
        return "RemoveAccount", pb.Account(account_id=account_id, revoked_at=cutoff)
    return "RemoveDevice", pb.RemoveDeviceRequest(account_id=account_id, installation_id=device_id, revoked_at=cutoff)


async def deliver_immediately(account_id: int, device_id: str | None, revoked_at: datetime) -> None:
    try:
        await notifications.call(*_removal_request(account_id, device_id, revoked_at), timeout=1)
    except HTTPException as exc:
        logger.warning(
            "Отзыв мобильной регистрации отложен | account=%s status=%s",
            account_id,
            exc.status_code,
        )


async def deliver_next(repository: NotificationRevocationRepository) -> bool:
    job = await repository.claim()
    if job is None:
        return False

    device_id = job["device_id"]
    if device_id is not None and not supports_device_id(device_id):
        await repository.finish(job["id"], job["attempts"])
        return True

    try:
        await notifications.call(*_removal_request(job["oauth_account_id"], device_id, job["revoked_at"]))
    except HTTPException as exc:
        if exc.status_code == 400:
            await repository.finish(job["id"], job["attempts"])
            return True
        logger.warning(
            "Отзыв мобильной регистрации отложен | job=%s status=%s",
            job["id"],
            exc.status_code,
        )
        await repository.retry(job["id"], job["attempts"])
    else:
        await repository.finish(job["id"], job["attempts"])
    return True


async def run(repository: NotificationRevocationRepository) -> None:
    while True:
        try:
            if await deliver_next(repository):
                continue
        except Exception:
            logger.exception("Не удалось обработать очередь отзыва мобильных регистраций")
        await asyncio.sleep(2)
