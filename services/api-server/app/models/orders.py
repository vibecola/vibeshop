from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, computed_field, model_validator

from app.models.mixins import AbsoluteUrlsMixin
from app.utils.short_code import account_qr_code


class OrderType(StrEnum):
    DELIVERY = "delivery"
    PICKUP = "pickup"


class OrderStatus(StrEnum):
    NEW = "new"
    AWAITING_CALL = "awaiting_call"
    CALLBACK_SCHEDULED = "callback_scheduled"
    CONFIRMED = "confirmed"
    PREPARING = "preparing"
    READY_FOR_PICKUP = "ready_for_pickup"
    IN_DELIVERY = "in_delivery"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class OrderCallResult(StrEnum):
    NO_ANSWER = "no_answer"
    CALLBACK_REQUESTED = "callback_requested"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


class OrderItemCreate(BaseModel):
    product_id: int = Field(..., gt=0)
    quantity: Decimal = Field(..., gt=0)


class CustomerCheckoutCreate(BaseModel):
    checkout_idempotency_key: str = Field(..., min_length=8, max_length=128)
    type: OrderType
    customer_comment: str | None = Field(None, max_length=2000)
    items: list[OrderItemCreate] = Field(..., min_length=1, max_length=200)
    # Без кода (старые сборки) заказ оформляется по полной цене.
    promo_code: str | None = Field(None, max_length=32)


class CustomerCheckoutOrderCreated(BaseModel):
    order_id: int
    # Номер заказа у компании — то, что видит человек. `order_id` остаётся
    # ключом: по нему ходят ручки заказа и диплинки.
    company_order_number: int | None = None
    company_id: int
    items_count: int
    total_amount: Decimal | None = None
    # Сколько сэкономил покупатель; None — ни одна позиция скидку не получила.
    promo_discount: Decimal | None = None


class CustomerCheckoutResponse(BaseModel):
    orders: list[CustomerCheckoutOrderCreated]


class CompanyOrderUpdate(BaseModel):
    delivery_date: date | None = None
    manager_comment: str | None = Field(None, max_length=2000)

    @model_validator(mode="after")
    def validate_delivery_date(self):
        if self.delivery_date is not None and self.delivery_date < date.today():
            raise ValueError("Дата доставки не может быть в прошлом")
        return self


class CompanyOrderStatusUpdate(BaseModel):
    current_status: OrderStatus
    status: OrderStatus
    comment: str | None = Field(None, max_length=2000)

    @model_validator(mode="after")
    def validate_not_cancelled(self):
        if self.status == OrderStatus.CANCELLED:
            raise ValueError("Отмена заказа доступна только через POST /calls с result=cancelled")
        return self


class CompanyOrderItemUpdate(BaseModel):
    quantity: Decimal = Field(..., gt=0)
    comment: str | None = Field(None, max_length=2000)


class CompanyOrderItemAdd(BaseModel):
    product_id: int = Field(..., gt=0)
    quantity: Decimal = Field(..., gt=0)
    comment: str | None = Field(None, max_length=2000)


class CompanyOrderItemDelete(BaseModel):
    comment: str | None = Field(None, max_length=2000)


class CompanyOrderCallCreate(BaseModel):
    result: OrderCallResult
    callback_at: datetime | None = None
    note: str | None = Field(None, max_length=2000)

    @model_validator(mode="after")
    def validate_callback_at(self):
        if self.result != OrderCallResult.CALLBACK_REQUESTED and self.callback_at is not None:
            raise ValueError("callback_at is allowed only when result is callback_requested")
        return self


class OrderCallResponse(BaseModel):
    id: int
    order_id: int
    company_user_id: int | None = None
    called_at: datetime
    result: OrderCallResult
    callback_at: datetime | None = None
    note: str | None = None
    created_at: datetime


class OrderItemResponse(BaseModel):
    id: int
    product_id: int | None
    quantity: Decimal
    unit_price: Decimal | None = None
    line_total: Decimal | None = None
    product_snapshot: dict[str, Any]
    created_at: datetime
    #: Цена за единицу до промокода (из снимка). Для заказа №98, оформленного со скидкой
    #: компании, это `price_before_company_discount`: клиенту всё равно нужна зачёркнутая цена.
    price_before_promo: Decimal | None = None
    #: Код, по которому дана скидка; `None` у позиции без скидки и у старого заказа.
    promo_code: str | None = None

    @model_validator(mode="after")
    def _make_snapshot_urls_absolute(self):
        # URL хранятся абсолютными — преобразование не требуется.
        return self

    @model_validator(mode="after")
    def _read_promo_from_snapshot(self):
        snapshot = self.product_snapshot or {}
        before = snapshot.get("price_before_promo")
        if before is None:
            before = snapshot.get("price_before_company_discount")
        if self.price_before_promo is None and before is not None:
            self.price_before_promo = Decimal(str(before))
        if self.promo_code is None:
            self.promo_code = snapshot.get("promo_code")
        return self


class OrderItemChangeType(StrEnum):
    ITEM_ADDED = "item_added"
    ITEM_REMOVED = "item_removed"
    ITEM_QUANTITY_CHANGED = "item_quantity_changed"


class OrderItemChange(BaseModel):
    id: int
    order_id: int
    change_type: OrderItemChangeType
    product_id: int | None = None
    product_name_snapshot: str | None = None
    old_quantity: Decimal | None = None
    new_quantity: Decimal | None = None
    changed_by_company_user_id: int
    comment: str | None = None
    created_at: datetime


class OrderStatusHistoryResponse(BaseModel):
    id: int
    order_id: int
    from_status: OrderStatus | None = None
    to_status: OrderStatus
    changed_by_role: str
    changed_by_company_user_id: int | None = None
    changed_by_customer_id: int | None = None
    comment: str | None = None
    call_id: int | None = None
    created_at: datetime


class OrderListItem(BaseModel):
    id: int

    #: Номер заказа внутри компании: у первого заказа новой компании — 1.
    #:
    #: `id` — сквозной ключ на всю платформу, и первый заказ новичка приходил
    #: с номером вроде 41287: он не говорит ни менеджеру, ни покупателю
    #: ничего, кроме того, сколько заказов оформили все остальные. Показывать
    #: человеку нужно этот номер, а адресовать заказ по-прежнему `id` —
    #: ссылки, диплинк письма и все ручки построены на нём.
    #:
    #: `None` — заказ записан до миграции 181 (или в окно деплоя, пока ещё жив
    #: старый api-server). Клиент в этом случае показывает `id`: молчание
    #: не должно быть побочным эффектом неприменённой миграции.
    company_order_number: int | None = None

    customer_id: int
    company_id: int

    @computed_field
    @property
    def customer_qr_code(self) -> str:
        """Код покупателя в том же виде, что в QR у него в приложении (NEC-515).

        `customer_id` — id `customer.oauth_accounts`, из него приложение и
        строит QR. Кабинет компании сканирует код и ищет заказы клиента у себя
        в загруженном списке, без запроса: для этого поле и лежит в каждой
        строке списка, а не за отдельной ручкой.
        """
        return account_qr_code(self.customer_id)

    status: OrderStatus
    type: OrderType
    customer_name: str | None = None
    delivery_address: str | None = None
    delivery_geo: str | None = None
    delivery_date: date | None = None
    phone: str
    customer_comment: str | None = None
    manager_comment: str | None = None
    total_amount: Decimal | None = None
    #: Код, с которым оформлен заказ (БЛАГО), и сколько рублей он снял со всего заказа.
    #: `promo_discount` — `None`, пока ни одна позиция не получила скидку.
    #: Считается только по снимкам БЛАГО; у старых заказов со скидкой компании видна лишь цена позиции.
    promo_code: str | None = None
    promo_discount: Decimal | None = None
    callback_scheduled_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class OrderItemBrief(AbsoluteUrlsMixin, BaseModel):
    name: str | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    line_total: Decimal | None = None
    avatar_url: str | None = None
    price_before_promo: Decimal | None = None


class CompanyBrief(AbsoluteUrlsMixin, BaseModel):
    id: int
    name: str
    logo_thumbnail: str | None = None


class OtherOrderPreview(AbsoluteUrlsMixin, BaseModel):
    id: int
    company_order_number: int | None = None
    status: OrderStatus
    created_at: datetime
    total_amount: Decimal | None = None
    items_count: int
    preview_image: str | None = None
    sequence_number: int | None = None
    top_items: list[OrderItemBrief] = []


class OrderDetailResponse(OrderListItem):
    company: CompanyBrief | None = None
    items: list[OrderItemResponse] = []
    history: list[OrderStatusHistoryResponse] = []
    history_count: int = 0
    calls: list[OrderCallResponse] = []
    calls_count: int = 0
    item_changes: list[OrderItemChange] = []
    item_changes_count: int = 0
    other_orders: list[OtherOrderPreview] = []
    other_orders_count: int = 0


class CustomerOrderSearchItem(OtherOrderPreview):
    matched_items: list[str] = []


class CustomerOrdersSearchResponse(BaseModel):
    orders: list[CustomerOrderSearchItem]
    total_count: int


class CustomerOrderListItem(BaseModel):
    id: int
    company_order_number: int | None = None
    status: OrderStatus
    type: OrderType
    total_amount: Decimal | None = None
    promo_code: str | None = None
    promo_discount: Decimal | None = None
    created_at: datetime
    items_count: int
    items: list[OrderItemBrief] = []
    company: CompanyBrief


class CustomerOrdersListResponse(BaseModel):
    orders: list[CustomerOrderListItem]
    total: int
    page: int
    page_size: int


class OrderListResponse(BaseModel):
    items: list[OrderListItem]
    total: int
    page: int
    page_size: int
    pages: int


class CompanyOrdersStats(BaseModel):
    new: int
    awaiting_call: int
    callback: int
    in_work: int
    completed: int
    total_active: int


class CompanyOrderListResponse(BaseModel):
    items: list[OrderListItem]
    total: int
    page: int
    page_size: int
    pages: int
    stats: CompanyOrdersStats


class OrderStatusUpdateResponse(BaseModel):
    order: OrderListItem
    history_entry: OrderStatusHistoryResponse
