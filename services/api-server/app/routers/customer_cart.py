"""POST /customer/cart/quote — актуализация корзины приложения одним запросом.

Заменяет цикл GET /products/{id} по каждой позиции: возвращает текущие цены,
остатки и доступность, а также применяет промокод БЛАГО. Сессии нет намеренно: цена от
аккаунта не зависит, ручка публична, как карточка товара, а
get_mobile_session_optional ничего бы не дал и лишь строил OAuth-сервис на каждый запрос.
Защита от нагрузки — лимит.
"""

import asyncpg
from fastapi import APIRouter, Depends, Request

from app.database import get_db_pool
from app.models.cart import CartQuoteRequest, CartQuoteResponse
from app.services.cart import CartService
from app.utils.rate_limit import RATE_LIMIT_SEARCH, limiter

router = APIRouter(prefix="/customer/cart", tags=["Customer cart"])


# Лимит считается по IP, а за одним адресом мобильного оператора (CGNAT) сидят
# сотни и тысячи людей: прежние 120 в минуту отдавали бы 429 живым покупателям.
# Тот же предохранитель, что у поиска приложения, по той же причине.
@router.post("/quote", response_model=CartQuoteResponse, summary="Актуализировать корзину")
@limiter.limit(RATE_LIMIT_SEARCH)
async def quote_cart(
    request: Request,
    body: CartQuoteRequest,
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> CartQuoteResponse:
    return await CartService(pool).quote(body)
