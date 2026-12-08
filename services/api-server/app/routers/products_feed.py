"""GET /products/feed — лента товаров с серверным ранжированием.

Один endpoint на три экрана: подборки («Рекомендуем», блоки главной), листинг
категории, листинг комнаты. Режим выбирается параметром scope. Фильтр у ленты
один — discount («только со скидкой»); поиск, фасеты и сортировки остаются в
Typesense.

HMAC-подписи нет намеренно — причины в app/routers/projects_feed.py: всё
содержимое ленты публично и без неё (анонимный ключ Typesense, карточка по
id), секрет лежит в APK, а подпись без nonce отбивала параллельные запросы
как повтор. Защита от нагрузки — лимит ниже. Заголовки подписи от старых
сборок игнорируются.

Сессия опциональна, X-Device-Id едет в снимок.

Роутер монтируется в build_v1 ПЕРЕД products.router: иначе
GET /products/{product_ref} перехватит слово «feed» как share-код.

Контракт для приложения: docs/mobile-products-feed-api.md.
"""
from __future__ import annotations

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.config import settings
from app.database import get_db_pool
from app.models.feed_products import INT32_MAX, ProductScope, ProductsFeedResponse, ScopeKey
from app.redis import SafeRedis, get_redis
from app.repositories.feed_products import ProductFeedRepository
from app.routers.oauth import get_mobile_session_optional
from app.services.feed.engine import FeedEngine, FeedExpired
from app.services.feed.products_source import ProductsFeedSource
from app.services.feed.session import InvalidCursor
from app.utils.rate_limit import RATE_LIMIT_DEFAULT, limiter

router = APIRouter(prefix="/products", tags=["Products feed"])

_DEVICE_ID_MAX_LEN = 64


def _scope_key(scope: ProductScope, category_id: int | None, room_id: int | None,
               city_id: int | None, discount_only: bool) -> ScopeKey:
    """Собрать ключ режима, отказав на несовместимых параметрах.

    Проверки здесь, а не в ScopeKey: сообщение должно называть параметр
    запроса, а модель про имена query-параметров ничего не знает.
    """
    if scope is ProductScope.CATEGORY:
        if category_id is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Для scope=category нужен category_id")
        if room_id is not None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "room_id не применим к scope=category")
        return ScopeKey(scope, category_id, city_id, discount_only)
    if scope is ProductScope.ROOM:
        if room_id is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Для scope=room нужен room_id")
        if category_id is not None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "category_id не применим к scope=room")
        return ScopeKey(scope, room_id, city_id, discount_only)
    if category_id is not None or room_id is not None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "category_id и room_id не применимы к scope=recommended",
        )
    return ScopeKey(scope, None, city_id, discount_only)


@router.get(
    "/feed",
    response_model=ProductsFeedResponse,
    summary="Лента товаров",
    description=(
        "Первая страница — `scope` (recommended|category|room) и id объекта для "
        "двух последних, следующие — `cursor` из предыдущего ответа. `discount=true` — "
        "только товары со скидкой (старая цена выше текущей), фильтр запоминается в курсоре. "
        "`limit` передаётся в каждом запросе. `next_cursor: null` — лента кончилась. "
        "410 — курсор устарел, откройте ленту заново без курсора."
    ),
)
@limiter.limit(RATE_LIMIT_DEFAULT)
async def get_products_feed(
    request: Request,
    response: Response,
    scope: ProductScope | None = Query(None),
    # Потолок int4: выше asyncpg отвечает DataError, и это был 500.
    category_id: int | None = Query(None, ge=1, le=INT32_MAX),
    room_id: int | None = Query(None, ge=1, le=INT32_MAX),
    city_id: int | None = Query(None, ge=1, le=INT32_MAX),
    discount: bool = Query(False),
    cursor: str | None = Query(None, max_length=512),
    limit: int = Query(settings.FEED_DEFAULT_LIMIT, ge=1, le=settings.FEED_MAX_LIMIT),
    mobile_session: dict | None = Depends(get_mobile_session_optional),
    pool: asyncpg.Pool = Depends(get_db_pool),
    redis: SafeRedis = Depends(get_redis),
) -> ProductsFeedResponse:
    if scope is not None and cursor is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Укажите либо scope (первая страница), либо cursor (следующая), но не оба",
        )
    if scope is None and cursor is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Не указан scope")

    response.headers["Cache-Control"] = "no-store"
    engine = FeedEngine(redis)
    source = ProductsFeedSource(ProductFeedRepository(pool))

    if cursor is not None:
        try:
            page = await engine.next_page(source, cursor, limit=limit)
        except InvalidCursor:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Некорректный курсор") from None
        except FeedExpired:
            raise HTTPException(
                status_code=status.HTTP_410_GONE, detail="Лента устарела, откройте заново"
            ) from None
    else:
        key = _scope_key(scope, category_id, room_id, city_id, discount)
        device_id = (request.headers.get("X-Device-Id") or "").strip()[:_DEVICE_ID_MAX_LEN] or None
        account_id = mobile_session.get("oauth_account_id") if mobile_session else None
        page = await engine.first_page(
            source, key.encode(), limit=limit, device_id=device_id, account_id=account_id
        )

    return ProductsFeedResponse(
        feed_id=page.feed_id, algo=page.algo, items=page.items, next_cursor=page.next_cursor
    )
