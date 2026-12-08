"""GET /projects/feed — лента проектов с серверным ранжированием.

Один endpoint с фильтром kind, а не четыре: это один экран приложения и один
движок, таб зашит в состояние ленты (курсор). Тот же endpoint с limit=10
кормит горизонтальные секции на «Идеях» и главной, иначе у одного контента
было бы два порядка.

HMAC-подписи нет намеренно, как и на /search/key. Всё, что отдаёт лента,
публично и без неё: анонимный ключ Typesense открывает те же проекты с
галереями, карточка по id не подписана. Своё у ленты только порядок, а его
видит любой, кто открыл приложение. Секрет при этом лежит в APK, так что
подпись отсекала только тех, кому лента и не нужна, зато без nonce ломала
параллельные запросы: «Идеи» открывают четыре таба в одну секунду, подписи
совпадали, и три из четырёх отбивались защитой от повтора. От нагрузки
защищает лимит ниже, а не подпись. Старые сборки шлют X-Timestamp/X-Signature
по-прежнему — заголовки просто игнорируются.

Сессия опциональна (она не даёт прав, а только едет в снимок как место для
будущей персонализации). X-Device-Id — тоже только в снимок и лог.

Роутер монтируется в build_v1 ПЕРЕД projects.router: иначе GET
/projects/{project_ref} перехватит слово «feed» как share-код.

Контракт для приложения: docs/mobile-projects-feed-api.md.
"""
from __future__ import annotations

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.config import settings
from app.database import get_db_pool
from app.models.feed import FeedKind, ProjectsFeedResponse
from app.redis import SafeRedis, get_redis
from app.repositories.feed import FeedRepository
from app.routers.oauth import get_mobile_session_optional
from app.services.feed.engine import FeedEngine, FeedExpired
from app.services.feed.projects_source import ProjectsFeedSource
from app.services.feed.session import InvalidCursor
from app.utils.rate_limit import RATE_LIMIT_DEFAULT, limiter

router = APIRouter(prefix="/projects", tags=["Projects feed"])

_DEVICE_ID_MAX_LEN = 64


@router.get(
    "/feed",
    response_model=ProjectsFeedResponse,
    summary="Лента проектов",
    description=(
        "Первая страница — `kind` (design|architecture|landscape|interior), "
        "следующие — `cursor` из предыдущего ответа. `limit` передаётся в каждом "
        "запросе, курсор его не запоминает. `next_cursor: null` — лента кончилась. "
        "410 — курсор устарел, откройте ленту заново без курсора."
    ),
)
@limiter.limit(RATE_LIMIT_DEFAULT)
async def get_projects_feed(
    request: Request,
    response: Response,
    kind: FeedKind | None = Query(None),
    cursor: str | None = Query(None, max_length=512),
    limit: int = Query(settings.FEED_DEFAULT_LIMIT, ge=1, le=settings.FEED_MAX_LIMIT),
    mobile_session: dict | None = Depends(get_mobile_session_optional),
    pool: asyncpg.Pool = Depends(get_db_pool),
    redis: SafeRedis = Depends(get_redis),
) -> ProjectsFeedResponse:
    if kind is not None and cursor is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Укажите либо kind (первая страница), либо cursor (следующая), но не оба",
        )
    if kind is None and cursor is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Не указан kind")

    response.headers["Cache-Control"] = "no-store"
    engine = FeedEngine(redis)
    source = ProjectsFeedSource(FeedRepository(pool))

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
        device_id = (request.headers.get("X-Device-Id") or "").strip()[:_DEVICE_ID_MAX_LEN] or None
        account_id = mobile_session.get("oauth_account_id") if mobile_session else None
        page = await engine.first_page(
            source, kind.value, limit=limit, device_id=device_id, account_id=account_id
        )

    return ProjectsFeedResponse(
        feed_id=page.feed_id, algo=page.algo, items=page.items, next_cursor=page.next_cursor
    )
