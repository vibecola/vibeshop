import asyncio

from fastapi import HTTPException

from app.models.activity import ActivityAction, ActivityEntity
from app.models.orders import (
    CompanyOrderCallCreate,
    CompanyOrderItemAdd,
    CompanyOrderItemDelete,
    CompanyOrderItemUpdate,
    CompanyOrderListResponse,
    CompanyOrdersStats,
    CompanyOrderStatusUpdate,
    CompanyOrderUpdate,
    CustomerCheckoutCreate,
    CustomerCheckoutOrderCreated,
    CustomerCheckoutResponse,
    CustomerOrderListItem,
    CustomerOrderSearchItem,
    CustomerOrdersListResponse,
    CustomerOrdersSearchResponse,
    OrderCallResponse,
    OrderCallResult,
    OrderDetailResponse,
    OrderItemResponse,
    OrderListItem,
    OrderStatus,
    OrderStatusHistoryResponse,
    OrderStatusUpdateResponse,
    OrderType,
)
from app.repositories.companies import CompanyRepository
from app.repositories.oauth_identities import OAuthIdentityRepository
from app.repositories.orders import OrdersRepository
from app.services import mail
from app.services.activity import record_user_activity
from app.services.push_subscriptions import PushSubscriptionService
from app.utils.blago_promo import PROMO_CODE, PROMO_NOT_FOUND, normalize_promo_code
from app.utils.logging import get_logger

logger = get_logger("services.orders")

# У asyncio на задачи только слабые ссылки — без этого сборщик мусора может
# убить письмо на полпути. Тот же приём, что в app/clients/ntfy.py.
_pending_notifications: set[asyncio.Task] = set()


class OrdersService:
    # Статус CONFIRMED оставлен в OrderStatus для десериализации исторических записей
    # order_status_history (миграция 097), но из state machine он удалён: подтверждение
    # по телефону сразу переводит заказ в PREPARING.
    _ALLOWED_STATUS_TRANSITIONS = {
        OrderStatus.NEW: {
            OrderStatus.AWAITING_CALL,
        },
        OrderStatus.AWAITING_CALL: {
            OrderStatus.CALLBACK_SCHEDULED,
            OrderStatus.PREPARING,
        },
        OrderStatus.CALLBACK_SCHEDULED: {
            OrderStatus.AWAITING_CALL,
            OrderStatus.PREPARING,
        },
        OrderStatus.PREPARING: {
            OrderStatus.READY_FOR_PICKUP,  # только pickup, проверяется ниже
            OrderStatus.IN_DELIVERY,       # только delivery, проверяется ниже
        },
        OrderStatus.READY_FOR_PICKUP: {
            OrderStatus.COMPLETED,
        },
        OrderStatus.IN_DELIVERY: {
            OrderStatus.COMPLETED,
        },
        OrderStatus.COMPLETED: set(),
        OrderStatus.CANCELLED: set(),
    }

    _CALL_STATUS_TRANSITIONS = {
        OrderCallResult.CALLBACK_REQUESTED: (
            OrderStatus.CALLBACK_SCHEDULED,
            [OrderStatus.AWAITING_CALL, OrderStatus.CALLBACK_SCHEDULED],
        ),
        OrderCallResult.CONFIRMED: (
            OrderStatus.PREPARING,
            [OrderStatus.AWAITING_CALL, OrderStatus.CALLBACK_SCHEDULED],
        ),
        OrderCallResult.CANCELLED: (
            OrderStatus.CANCELLED,
            [
                OrderStatus.AWAITING_CALL,
                OrderStatus.CALLBACK_SCHEDULED,
                OrderStatus.PREPARING,
                OrderStatus.READY_FOR_PICKUP,
                OrderStatus.IN_DELIVERY,
            ],
        ),
    }

    # Защита от рассинхрона: авто-переходы звонка (кроме CANCELLED и source==target) должны быть
    # в _ALLOWED_STATUS_TRANSITIONS. CANCELLED намеренно разрешён только через звонок, но не через
    # ручной UI-переход. source==target (перезапись того же статуса) не является сменой статуса.
    @classmethod
    def _assert_transitions_consistent(cls) -> None:
        from app.models.orders import OrderStatus as _OS
        for result, (target, sources) in cls._CALL_STATUS_TRANSITIONS.items():
            if target == _OS.CANCELLED:
                continue
            for source in sources:
                if source == target:
                    continue
                allowed = cls._ALLOWED_STATUS_TRANSITIONS.get(source, set())
                if target not in allowed:
                    raise RuntimeError(
                        f"Call transition {result.value}: {source.value} → {target.value} "
                        f"отсутствует в _ALLOWED_STATUS_TRANSITIONS"
                    )

    def __init__(
        self,
        repo: OrdersRepository,
        company_repo: CompanyRepository,
        oauth_repo: OAuthIdentityRepository | None = None,
        push_service: PushSubscriptionService | None = None,
    ):
        self.repo = repo
        self.company_repo = company_repo
        self.oauth_repo = oauth_repo
        # Нужен только оформлению заказа покупателем; кабинету компании —
        # нет, поэтому необязателен и без него уведомления просто не уходят.
        self.push_service = push_service

    async def checkout_customer_orders(
        self,
        body: CustomerCheckoutCreate,
        current_customer: dict,
        *,
        is_load_test: bool = False,
    ) -> CustomerCheckoutResponse:
        customer_name: str | None = None
        phone: str | None = None
        delivery_address: str | None = None
        delivery_latitude: float | None = None
        delivery_longitude: float | None = None

        if self.oauth_repo is not None:
            profile = await self.oauth_repo.get_profile(current_customer["oauth_account_id"])
            if profile:
                customer_name = profile["full_name"] or None
                phone = profile["phone"] or None
                delivery_address = profile.get("delivery_address") or None
                delivery_latitude = profile.get("delivery_latitude")
                delivery_longitude = profile.get("delivery_longitude")

        if not phone:
            raise HTTPException(
                status_code=400,
                detail="Для оформления заказа необходимо указать номер телефона в профиле",
            )

        if body.type == OrderType.DELIVERY and not delivery_address:
            raise HTTPException(
                status_code=400,
                detail="Адрес доставки обязателен. Укажите адрес доставки в профиле",
            )

        delivery_coordinates = (
            (delivery_longitude, delivery_latitude)
            if delivery_longitude is not None and delivery_latitude is not None
            else None
        )
        promo_code = normalize_promo_code(body.promo_code)
        if promo_code is not None and promo_code != PROMO_CODE:
            # Машинный код в заголовке, а не в detail: у остальных 400 оформления
            # detail — строка, и приложение разбирает его одинаково. Отличить
            # «код не узнан» (сбросить код и вернуть в корзину) от «не хватает
            # товара» по тексту было бы хрупко.
            raise HTTPException(
                status_code=400,
                detail="Промокод не найден",
                headers={"X-Error-Code": PROMO_NOT_FOUND},
            )
        try:
            orders = await self.repo.checkout_customer_orders(
                customer_id=current_customer["oauth_account_id"],
                customer_name=customer_name,
                checkout_idempotency_key=body.checkout_idempotency_key,
                order_type=body.type.value,
                delivery_address=delivery_address,
                delivery_coordinates=delivery_coordinates,
                phone=phone,
                customer_comment=body.customer_comment,
                items=[item.model_dump() for item in body.items],
                is_load_test=is_load_test,
                promo_code=promo_code,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        if not is_load_test:
            # Нагрузочный прогон не должен спамить настоящих компаний письмами
            # о заказе, которого никто не выполнит — заказ создан k6, а не
            # покупателем.
            for order in orders:
                task = asyncio.create_task(self._notify_company_new_order(order["order_id"]))
                _pending_notifications.add(task)
                task.add_done_callback(_pending_notifications.discard)

        return CustomerCheckoutResponse(
            orders=[CustomerCheckoutOrderCreated(**order) for order in orders],
        )

    async def _notify_company_new_order(self, order_id: int) -> None:
        """Письмо и уведомление на сайте компании о новом заказе — fire-and-forget.

        Каналы независимы: выключенные письма не глушат уведомления, и сбой
        одного не отменяет другой. Ошибки только логируются: заказ уже создан,
        и недоступный SMTP или сервис доставки не должен превращать успешный
        checkout в ошибку. Компания всё равно увидит заказ в кабинете.
        """
        try:
            order = await self.repo.get_order_notification(order_id)
        except Exception as exc:
            logger.error(f"Не удалось прочитать заказ для уведомления | order_id={order_id} error={exc}")
            return
        if order is None:
            logger.warning(f"Заказ не найден для уведомления | order_id={order_id}")
            return
        await asyncio.gather(
            self._send_new_order_email(order),
            self._send_new_order_push(order),
        )

    async def _send_new_order_email(self, order: dict) -> None:
        order_id = order.get("id")
        # Отсутствие ключа (не применена миграция 153) читается как «включено» —
        # тем же правилом, что и у kill switch'ей: молчание не должно быть
        # побочным эффектом неприменённой миграции.
        if not order.get("notifications_enabled", True):
            logger.info(
                "Письмо о новом заказе не отправлено — уведомления выключены компанией | "
                f"order_id={order_id} company_id={order.get('company_id')}"
            )
            return
        try:
            await mail.send_company_new_order(order)
        except Exception as exc:
            logger.error(f"Не удалось отправить письмо о новом заказе | order_id={order_id} error={exc}")

    async def _send_new_order_push(self, order: dict) -> None:
        if self.push_service is None:
            return
        try:
            await self.push_service.notify_new_order(order)
        except Exception as exc:
            logger.error(
                f"Не удалось разослать уведомления о новом заказе | order_id={order.get('id')} error={exc}"
            )

    async def get_customer_orders_list(
        self,
        current_customer: dict,
        page: int,
        page_size: int,
    ) -> CustomerOrdersListResponse:
        offset = (page - 1) * page_size
        rows, total = await self.repo.get_customer_orders_list(
            customer_id=current_customer["oauth_account_id"],
            limit=page_size,
            offset=offset,
        )
        return CustomerOrdersListResponse(
            orders=[CustomerOrderListItem(**row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_customer_order_detail(self, order_id: int, current_customer: dict):
        order = await self.repo.get_customer_order_detail(
            order_id=order_id,
            customer_id=current_customer["oauth_account_id"],
        )
        if not order:
            raise HTTPException(status_code=404, detail="Заказ не найден")
        return OrderDetailResponse(**order)

    async def cancel_customer_order(
        self,
        order_id: int,
        current_customer: dict,
    ) -> None:
        row = await self.repo.cancel_customer_order(
            order_id=order_id,
            customer_id=current_customer["oauth_account_id"],
        )
        if not row:
            raise HTTPException(
                status_code=409,
                detail="Заказ не найден или не может быть отменён",
            )

    async def get_company_orders_list(
        self,
        current_user: dict,
        q: str | None,
        status: str | None,
        has_callback: bool | None,
        page: int,
        page_size: int,
        active: bool | None = None,
    ) -> CompanyOrderListResponse:
        company_id = await self._company_id_for_user(current_user)
        offset = (page - 1) * page_size
        rows, total, stats = await self.repo.get_company_orders_list(
            company_id=company_id,
            q=q,
            status=status,
            has_callback=has_callback,
            active=active,
            limit=page_size,
            offset=offset,
        )
        pages = (total + page_size - 1) // page_size if total else 1
        return CompanyOrderListResponse(
            items=[OrderListItem(**{k: v for k, v in row.items() if k != "total_count"}) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
            pages=pages,
            stats=CompanyOrdersStats(**stats),
        )

    async def _company_id_for_user(self, current_user: dict) -> int:
        if current_user.get("user_type") != "company":
            raise HTTPException(status_code=403, detail="Только компании могут работать с заказами")
        return await self.company_repo.get_id_by_user_id(current_user["id"])

    async def get_company_order_detail(self, order_id: int, current_user: dict):
        company_id = await self._company_id_for_user(current_user)
        order = await self.repo.get_company_order_detail(order_id=order_id, company_id=company_id)
        if not order:
            raise HTTPException(status_code=404, detail="Заказ не найден")
        return OrderDetailResponse(**order)

    async def search_customer_orders(
        self,
        order_id: int,
        q: str | None,
        limit: int,
        offset: int,
        current_user: dict,
    ) -> CustomerOrdersSearchResponse:
        company_id = await self._company_id_for_user(current_user)
        meta = await self.repo.get_order_meta(order_id=order_id, company_id=company_id)
        if not meta:
            raise HTTPException(status_code=404, detail="Заказ не найден")
        rows, total = await self.repo.search_customer_orders(
            customer_id=meta["customer_id"],
            company_id=company_id,
            exclude_order_id=order_id,
            q=q,
            limit=limit,
            offset=offset,
        )
        return CustomerOrdersSearchResponse(
            orders=[CustomerOrderSearchItem(**row) for row in rows],
            total_count=total,
        )

    async def update_company_order(
        self,
        order_id: int,
        body: CompanyOrderUpdate,
        current_user: dict,
    ) -> OrderDetailResponse:
        company_id = await self._company_id_for_user(current_user)
        updates = body.model_dump(exclude_unset=True)
        if not updates:
            order = await self.repo.get_company_order_detail(order_id=order_id, company_id=company_id)
            if not order:
                raise HTTPException(status_code=404, detail="Заказ не найден")
            return OrderDetailResponse(**order)
        row = await self.repo.update_company_order(
            order_id=order_id,
            company_id=company_id,
            updates=updates,
        )
        if not row:
            raise HTTPException(status_code=404, detail="Заказ не найден")
        return OrderDetailResponse(**row)

    async def update_company_order_status(
        self,
        order_id: int,
        body: CompanyOrderStatusUpdate,
        current_user: dict,
    ):
        if body.status not in self._ALLOWED_STATUS_TRANSITIONS[body.current_status]:
            raise HTTPException(status_code=400, detail="Недопустимый переход статуса заказа")

        company_id = await self._company_id_for_user(current_user)

        meta = await self.repo.get_order_meta(order_id=order_id, company_id=company_id)
        if not meta:
            raise HTTPException(status_code=404, detail="Заказ не найден")

        # ready_for_pickup — только для pickup; in_delivery — только для delivery
        if body.status == OrderStatus.READY_FOR_PICKUP and meta["type"] == OrderType.DELIVERY:
            raise HTTPException(
                status_code=400,
                detail="Заказ с доставкой не может перейти в 'готов к самовывозу'.",
            )
        if body.status == OrderStatus.IN_DELIVERY and meta["type"] == OrderType.PICKUP:
            raise HTTPException(
                status_code=400,
                detail="Самовывоз не переходит в статус 'в доставке'. Используйте 'готов к выдаче'.",
            )

        result = await self.repo.update_company_order_status(
            order_id=order_id,
            company_id=company_id,
            company_user_id=current_user["id"],
            current_status=body.current_status.value,
            new_status=body.status.value,
            comment=body.comment,
        )
        if not result:
            raise HTTPException(
                status_code=409,
                detail="Статус заказа уже изменился. Обновите карточку заказа.",
            )
        # У заказов есть своя история статусов, но она по заказу. В журнале это
        # же действие стоит рядом с остальными действиями того же менеджера.
        await record_user_activity(
            self.repo.pool,
            actor_user_id=current_user["id"],
            action=ActivityAction.STATUS_CHANGED,
            entity_type=ActivityEntity.ORDER,
            entity_id=order_id,
            company_id=company_id,
            metadata={
                "changes": {"status": [body.current_status.value, body.status.value]},
                "has_comment": bool(body.comment),
            },
        )
        return OrderStatusUpdateResponse(
            order=OrderListItem(**result["order"]),
            history_entry=OrderStatusHistoryResponse(**result["history_entry"]),
        )

    async def accept_company_order(self, order_id: int, current_user: dict) -> OrderDetailResponse:
        company_id = await self._company_id_for_user(current_user)
        row = await self.repo.accept_company_order(
            order_id=order_id,
            company_id=company_id,
            company_user_id=current_user["id"],
        )
        if not row:
            raise HTTPException(
                status_code=409,
                detail="Заказ не найден или уже принят",
            )
        return OrderDetailResponse(**row)

    _ITEM_EDITABLE_STATUSES = {
        OrderStatus.AWAITING_CALL,
        OrderStatus.CALLBACK_SCHEDULED,
        OrderStatus.PREPARING,
        OrderStatus.READY_FOR_PICKUP,
        OrderStatus.IN_DELIVERY,
    }

    async def update_company_order_item(
        self,
        order_id: int,
        item_id: int,
        body: CompanyOrderItemUpdate,
        current_user: dict,
    ) -> OrderItemResponse:
        company_id = await self._company_id_for_user(current_user)
        try:
            row = await self.repo.update_company_order_item(
                order_id=order_id,
                item_id=item_id,
                company_id=company_id,
                company_user_id=current_user["id"],
                quantity=body.quantity,
                editable_statuses=[s.value for s in self._ITEM_EDITABLE_STATUSES],
                comment=body.comment,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if not row:
            raise HTTPException(status_code=404, detail="Позиция заказа не найдена")
        return OrderItemResponse(**row)

    async def delete_company_order_item(
        self,
        order_id: int,
        item_id: int,
        body: CompanyOrderItemDelete,
        current_user: dict,
    ) -> None:
        company_id = await self._company_id_for_user(current_user)
        try:
            deleted = await self.repo.delete_company_order_item(
                order_id=order_id,
                item_id=item_id,
                company_id=company_id,
                company_user_id=current_user["id"],
                editable_statuses=[s.value for s in self._ITEM_EDITABLE_STATUSES],
                comment=body.comment,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if not deleted:
            raise HTTPException(status_code=404, detail="Позиция заказа не найдена")

    async def add_company_order_item(
        self,
        order_id: int,
        body: CompanyOrderItemAdd,
        current_user: dict,
    ) -> OrderItemResponse:
        company_id = await self._company_id_for_user(current_user)
        try:
            row = await self.repo.add_company_order_item(
                order_id=order_id,
                product_id=body.product_id,
                quantity=body.quantity,
                company_id=company_id,
                company_user_id=current_user["id"],
                editable_statuses=[s.value for s in self._ITEM_EDITABLE_STATUSES],
                comment=body.comment,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if not row:
            raise HTTPException(status_code=404, detail="Заказ не найден")
        return OrderItemResponse(**row)

    async def create_company_order_call(
        self,
        order_id: int,
        body: CompanyOrderCallCreate,
        current_user: dict,
    ) -> OrderCallResponse:
        company_id = await self._company_id_for_user(current_user)
        transition = self._CALL_STATUS_TRANSITIONS.get(body.result)
        new_status = transition[0].value if transition else None
        allowed_current_statuses = (
            [status.value for status in transition[1]]
            if transition is not None
            else None
        )
        try:
            row = await self.repo.create_company_order_call(
                order_id=order_id,
                company_id=company_id,
                company_user_id=current_user["id"],
                result=body.result.value,
                callback_at=body.callback_at,
                note=body.note,
                new_status=new_status,
                allowed_current_statuses=allowed_current_statuses,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        if not row:
            raise HTTPException(status_code=404, detail="Заказ не найден")
        return OrderCallResponse(**row)


OrdersService._assert_transitions_consistent()
