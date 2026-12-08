"""Актуализация корзины: текущие цены, остатки и промокод БЛАГО (NEC-612)."""

from decimal import Decimal

import asyncpg

from app.models.cart import (
    AvailablePromo,
    CartQuoteCompany,
    CartQuoteItem,
    CartQuotePromo,
    CartQuoteRequest,
    CartQuoteResponse,
)
from app.repositories.cart_pricing import fetch_orderable_products
from app.utils.blago_promo import PROMO_CODE, normalize_promo_code, price_lines, to_kopecks


class CartService:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def quote(self, body: CartQuoteRequest) -> CartQuoteResponse:
        # Дубли суммируются, как в checkout.
        quantities: dict[int, Decimal] = {}
        for item in body.items:
            quantities[item.product_id] = quantities.get(item.product_id, Decimal(0)) + item.quantity

        async with self.pool.acquire() as conn:
            rows = await fetch_orderable_products(conn, list(quantities))

        found = {row["id"] for row in rows}
        unavailable = [pid for pid in quantities if pid not in found]
        lines = price_lines(rows, quantities, body.promo_code)

        by_company: dict[int, list] = {}
        for line in lines:
            by_company.setdefault(line.company_id, []).append(line)

        companies: list[CartQuoteCompany] = []
        eligible: list[int] = []
        for company_id in sorted(by_company):
            group = by_company[company_id]
            if any(line.promo for line in group):
                eligible.append(company_id)
            promo = None
            for line in group:
                if line.promo and line.price_before_promo is not None:
                    promo = CartQuotePromo(
                        code=PROMO_CODE, percent=line.promo["percent"], ends_at=line.promo.get("ends_at")
                    )
                    break
            subtotal = sum(
                (
                    (ln.price_before_promo or ln.price) * ln.quantity
                    for ln in group
                    if ln.price is not None
                ),
                Decimal(0),
            )
            total = sum((ln.price * ln.quantity for ln in group if ln.price is not None), Decimal(0))
            companies.append(
                CartQuoteCompany(
                    company_id=company_id,
                    promo=promo,
                    items=[
                        CartQuoteItem(
                            product_id=ln.product_id,
                            quantity=ln.quantity,
                            available_quantity=ln.available_quantity,
                            price=ln.price,
                            price_before_promo=ln.price_before_promo,
                        )
                        for ln in group
                    ],
                    # Итог и скидка округляются так же, как их прочтёт заказ
                    # (total_amount и PROMO_DISCOUNT_SQL), а сумма до скидки —
                    # их сумма: три числа, округлённые порознь, могут разойтись
                    # на копейку, и «сумма − скидка» перестала бы давать «итого».
                    subtotal=to_kopecks(total) + to_kopecks(subtotal - total),
                    promo_discount=to_kopecks(subtotal - total),
                    total=to_kopecks(total),
                )
            )

        return CartQuoteResponse(
            promo_code=normalize_promo_code(body.promo_code),
            promo_applied=any(ln.price_before_promo is not None for ln in lines),
            available_promos=[AvailablePromo(code=PROMO_CODE, company_ids=eligible)] if eligible else [],
            companies=companies,
            unavailable=unavailable,
            total=to_kopecks(sum((c.total for c in companies), Decimal(0))),
        )
