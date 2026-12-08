"""Уведомления о новых заказах на сайте: подписки устройств и рассылка (NEC-456).

Подписка — это браузер, а не компания и не вход. Аккаунт компании — один логин
на несколько человек и устройств, поэтому каждое устройство включает
уведомления само, и выключение на одном не трогает остальные. Ко входу подписка
не привязана: выход и повторный вход её не удаляют, ненужное устройство
отключают из списка.
"""

import asyncio

from fastapi import HTTPException

from app.clients import webpush
from app.config import settings
from app.models.push_subscriptions import PushDeviceResponse, PushSubscriptionCreate
from app.repositories.push_subscriptions import PushSubscriptionRepository
from app.services.mail import money
from app.utils.logging import get_logger
from app.utils.order_number import order_number
from app.utils.user_agent import describe_device

logger = get_logger("services.push_subscriptions")

MAX_SUBSCRIPTIONS_PER_USER = 20
_USER_AGENT_MAX = 512
# Параллельных отправок на процесс. Устройств у компании единицы, но корзина с
# товарами нескольких компаний рождает несколько заказов разом.
_SEND_SEM = asyncio.Semaphore(8)

TEST_PAYLOAD = {
    "title": "Проверка уведомлений",
    "body": "Уведомления сайта будут приходить сюда",
    "url": "/account",
    "tag": "push-test",
}


def new_order_payload(order: dict) -> dict:
    order_id = order["id"]
    return {
        # Номер у компании, а не orders.id: письмо про этот же заказ называет
        # его так же, и в кабинете он подписан так же.
        "title": f"Новый заказ {order_number(order)}",
        # Название компании нужно, потому что в одном браузере бывают два
        # аккаунта. Ни имени, ни телефона покупателя, ни состава: уведомление
        # видно на экране блокировки — та же причина, по которой телефона нет
        # в письме.
        "body": f"«{order['company_name']}» · {money(order['total_amount'])}",
        # Адрес и метка — по id: это ключ, по нему кабинет открывает карточку,
        # и по нему же браузер узнаёт повтор. Один заказ, доставленный дважды,
        # показывается одним уведомлением.
        "url": f"/orders?order={order_id}",
        "tag": f"order-{order_id}",
    }


class PushSubscriptionService:
    def __init__(self, repo: PushSubscriptionRepository):
        self.repo = repo

    @staticmethod
    def public_key() -> str:
        if not settings.push_enabled:
            raise HTTPException(status_code=503, detail="Уведомления временно недоступны")
        return settings.VAPID_PUBLIC_KEY.strip()

    async def subscribe(self, user: dict, body: PushSubscriptionCreate, user_agent: str) -> PushDeviceResponse:
        # Подписка без ключей не получила бы ни одного уведомления.
        self.public_key()
        row = await self.repo.upsert(
            user_id=user["id"],
            endpoint=body.endpoint,
            p256dh=body.keys.p256dh,
            auth=body.keys.auth,
            user_agent=user_agent[:_USER_AGENT_MAX],
            device_model=body.device_model,
            platform_version=body.platform_version,
            is_touch=body.is_touch,
            limit=MAX_SUBSCRIPTIONS_PER_USER,
        )
        if row is None:
            raise HTTPException(status_code=400, detail="Слишком много устройств. Отключите лишние в списке")
        return _device(row)

    async def list_devices(self, user: dict) -> list[PushDeviceResponse]:
        rows = await self.repo.list_for_user(user["id"])
        return [_device(row) for row in rows]

    async def remove(self, user: dict, subscription_id: int) -> None:
        if not await self.repo.delete_for_user(user["id"], subscription_id):
            raise HTTPException(status_code=404, detail="Устройство не найдено")

    async def send_test(self, user: dict, subscription_id: int) -> None:
        self.public_key()
        row = await self.repo.get_for_user(user["id"], subscription_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Устройство не найдено")
        result = await webpush.send(
            endpoint=row["endpoint"], p256dh=row["p256dh"], auth=row["auth"], payload=TEST_PAYLOAD
        )
        if result == "gone":
            await self.repo.delete(row["id"])
            raise HTTPException(
                status_code=410, detail="Устройство больше не принимает уведомления. Включите их заново"
            )
        if result == "failed":
            raise HTTPException(
                status_code=502, detail="Не удалось отправить проверочное уведомление. Попробуйте позже"
            )
        await self.repo.mark_success(row["id"])

    async def notify_new_order(self, order: dict) -> None:
        """Уведомить владельца компании о заказе, если он не выключил push для new_order."""
        if not order.get("push_enabled", True):
            return
        try:
            payload = new_order_payload(order)
        except Exception as exc:
            logger.error(f"Не удалось собрать уведомление о заказе | order_id={order.get('id')} error={exc}")
            return
        await self.notify_user(order.get("owner_user_id"), payload)

    async def notify_user(self, user_id: int, payload: dict) -> int:
        """Разослать payload на все устройства логина. Возвращает, на скольких дошло.

        Не бросает: ошибка одного устройства не мешает остальным, а сбой
        рассылки целиком — письму и бизнес-операции. Настройки матрицы
        проверяет вызывающий.
        """
        if not settings.push_enabled or user_id is None:
            return 0
        try:
            rows = await self.repo.list_for_user(user_id)
        except Exception as exc:
            logger.error(f"Не удалось прочитать подписки для уведомления | user_id={user_id} error={exc}")
            return 0
        if not rows:
            return 0
        results = await asyncio.gather(*(self._deliver(row, payload) for row in rows), return_exceptions=True)
        for row, result in zip(rows, results):
            if isinstance(result, BaseException):
                logger.error(
                    "Уведомление не доставлено | "
                    f"user_id={user_id} tag={payload.get('tag')} subscription_id={row['id']} error={result!r}"
                )
        return sum(1 for result in results if result is True)

    async def _deliver(self, row: dict, payload: dict) -> bool:
        async with _SEND_SEM:
            result = await webpush.send(
                endpoint=row["endpoint"], p256dh=row["p256dh"], auth=row["auth"], payload=payload
            )
        if result == "gone":
            await self.repo.delete(row["id"])
        elif result == "ok":
            await self.repo.mark_success(row["id"])
        return result == "ok"


def _device(row: dict) -> PushDeviceResponse:
    info = describe_device(
        row["user_agent"],
        device_model=row["device_model"],
        platform_version=row["platform_version"],
        is_touch=row["is_touch"],
    )
    return PushDeviceResponse(
        id=row["id"],
        endpoint=row["endpoint"],
        platform=info.platform,
        device=info.device,
        browser=info.browser,
        created_at=row["created_at"],
        last_success_at=row["last_success_at"],
    )
