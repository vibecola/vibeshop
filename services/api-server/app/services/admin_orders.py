"""Админский раздел «Заказы»: сборка ответов ленты, сводки и карточки.

Раздел только читает. Менять статус, состав и сроки заказа может компания, и
только она: у перехода есть автор, он пишется в историю
(`order_status_history.changed_by_company_user_id`), и админская правка легла бы
туда с чужой подписью или без подписи вовсе. Поэтому здесь нет ни одного
метода, который пишет, и в роутере нет ни одного PATCH.

Считаем здесь только то, чего нельзя посчитать в SQL без повторения: доли и
сравнение периодов. Правило про `null` то же, что на аналитике: доля, которую
не из чего посчитать, приезжает `null`, а не нулём.
"""
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import HTTPException

from app.models.admin_orders import (
    AdminOrderListItem,
    AdminOrdersCompaniesResponse,
    AdminOrdersCompany,
    AdminOrdersDayPoint,
    AdminOrdersListResponse,
    AdminOrdersPeriod,
    AdminOrdersStats,
    AdminOrdersTopCompany,
    AdminOrdersTotals,
)
from app.models.orders import OrderDetailResponse
from app.repositories.admin_orders import AdminOrdersRepository
from app.repositories.orders import OrdersRepository


class AdminOrdersService:
    def __init__(self, repo: AdminOrdersRepository, orders_repo: OrdersRepository):
        self.repo = repo
        self.orders_repo = orders_repo

    async def list_orders(
        self,
        *,
        filters: dict,
        sort: str,
        page: int,
        page_size: int,
    ) -> AdminOrdersListResponse:
        rows, total = await self.repo.list_orders(
            filters=filters,
            sort=sort,
            limit=page_size,
            offset=(page - 1) * page_size,
        )
        pages = (total + page_size - 1) // page_size if total else 1
        return AdminOrdersListResponse(
            items=[AdminOrderListItem(**row) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
            pages=pages,
        )

    async def get_order(self, order_id: int) -> OrderDetailResponse:
        order = await self.orders_repo.get_order_detail_any_company(order_id=order_id)
        if not order:
            raise HTTPException(status_code=404, detail="Заказ не найден")
        return OrderDetailResponse(**order)

    async def list_companies(
        self,
        *,
        q: str | None,
        include_test: bool,
        limit: int,
    ) -> AdminOrdersCompaniesResponse:
        rows, total = await self.repo.list_companies(q=q, include_test=include_test, limit=limit)
        return AdminOrdersCompaniesResponse(
            items=[AdminOrdersCompany(**row) for row in rows],
            total=total,
        )

    async def get_stats(self, *, days: int, include_test: bool) -> AdminOrdersStats:
        raw = await self.repo.get_stats(days=days, include_test=include_test)
        totals = raw["totals"]
        period = raw["period"]

        finished = int(totals.get("finished") or 0)
        cancelled = int(totals.get("cancelled") or 0)

        return AdminOrdersStats(
            totals=AdminOrdersTotals(
                orders=totals.get("orders", 0),
                active=totals.get("active", 0),
                new=totals.get("new", 0),
                awaiting_call=totals.get("awaiting_call", 0),
                in_work=totals.get("in_work", 0),
                completed=totals.get("completed", 0),
                cancelled=cancelled,
                stuck=totals.get("stuck", 0),
                overdue_callback=totals.get("overdue_callback", 0),
                companies=totals.get("companies", 0),
                customers=totals.get("customers", 0),
                revenue=totals.get("revenue") or Decimal(0),
                # Средний чек считается по выполненным: заказ, который ещё
                # собирают или уже отменили, суммой сделки не является.
                avg_check=_round_money(totals.get("avg_check")),
                # Доля отмен — от завершённых, а не от всех: заказ в работе ещё
                # не выбрал, чем он кончится, и в знаменателе занижал бы долю.
                cancel_rate=(cancelled / finished) if finished else None,
            ),
            period=AdminOrdersPeriod(
                days=days,
                orders=period.get("orders", 0),
                revenue=period.get("revenue") or Decimal(0),
                completed=period.get("completed", 0),
                cancelled=period.get("cancelled", 0),
                companies=period.get("companies", 0),
                customers=period.get("customers", 0),
                avg_check=_round_money(period.get("avg_check")),
                orders_prev=period.get("orders_prev", 0),
            ),
            by_status=raw["by_status"],
            by_type=raw["by_type"],
            daily=[AdminOrdersDayPoint(**row) for row in raw["daily"]],
            top_companies=[AdminOrdersTopCompany(**row) for row in raw["top_companies"]],
            generated_at=datetime.now(UTC),
        )


def _round_money(value: Decimal | float | None) -> Decimal | None:
    """AVG возвращает много знаков после запятой; рубли нужны до копеек.

    `None` проходит насквозь: «считать было не из чего» — это не ноль.
    """
    if value is None:
        return None
    return Decimal(value).quantize(Decimal("0.01"))
