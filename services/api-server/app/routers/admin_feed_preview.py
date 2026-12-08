"""Ленты глазами приложения — ручка админского экрана.

Ленты больше не приходят из Typesense, порядок решает сервер, и посмотреть
глазами на то, что получит приложение, больше негде: списочных ручек нет, а
Swagger показывает схему, а не карточки. Экран (`/admin/feed-preview` во
frontend-next) закрывает именно это — и заодно видно то, что в JSON глазами не
ловится: одинаковый ли порядок у двух сессий, не повторилась ли карточка на
второй странице, что приходит в пустом табе.

Ручка ходит в НАСТОЯЩИЙ GET /api/v1/projects/feed или GET /api/v1/products/feed
(выбор — параметром `feed`) — тот же роутер, те же коды ошибок, тот же курсор.
Обходить движок и звать сервис напрямую было бы проверкой самого себя; вторая
сборка ответа рядом с первой рано или поздно разошлась бы с ней.

Ручка вызывает приложение у себя же (ASGI-транспорт, без сети и без угадывания
своего порта). Раньше она ещё и подписывала запрос секретом приложения; ленты
подпись больше не проверяют (почему — в app/routers/projects_feed.py), и
подписывать стало нечего.

**Только для админа, при любом ENV.** Ленту теперь читает кто угодно и без
прокси, так что закрыт не доступ к данным, а служебный экран: `require_admin`
висит на всём роутере, как у остальной админки.

Контракт лент для приложения: docs/mobile-projects-feed-api.md и
docs/mobile-products-feed-api.md.
"""
from __future__ import annotations

import json

import httpx
from fastapi import APIRouter, Depends, Query, Request, Response

from app.services import app_activity
from app.utils.admin_auth import require_admin

router = APIRouter(
    prefix="/admin/feed-preview",
    tags=["Admin"],
    include_in_schema=False,
    dependencies=[Depends(require_admin)],
)

_FEED_PATHS = {
    "projects": "/api/v1/projects/feed",
    "products": "/api/v1/products/feed",
}


@router.get("")
async def feed_preview(
    request: Request,
    feed: str | None = Query(None),
    kind: str | None = Query(None),
    scope: str | None = Query(None),
    category_id: str | None = Query(None),
    room_id: str | None = Query(None),
    city_id: str | None = Query(None),
    cursor: str | None = Query(None),
    limit: str | None = Query(None),
    device: str | None = Query(None),
) -> Response:
    """Передать запрос в одну из лент как есть.

    Параметры намеренно не валидируются и едут строками: 400/410/422 должен
    отдавать сам endpoint, иначе экран показывал бы ошибки прокси, а не те,
    которые увидит приложение.
    """
    # Какую ленту звать, решает параметр; без него — проекты, как было до
    # товарной ленты, чтобы уже открытые вкладки экрана не сломались. Незнакомое
    # имя не уходит в приложение вовсе: это ошибка экрана, а не ответ ленты.
    target = feed or "projects"
    path = _FEED_PATHS.get(target)
    if path is None:
        return Response(
            content=json.dumps({"detail": f"Неизвестная лента: {target}"}, ensure_ascii=False),
            status_code=400,
            media_type="application/json",
        )

    # Предпросмотр — не присутствие: подставленный device_id не должен
    # попадать в аудиторию приложения (services/app_activity.py).
    headers = {app_activity.IGNORE_HEADER: "1"}
    if device:
        headers["X-Device-Id"] = device

    params = {
        name: value
        for name, value in (
            ("kind", kind), ("scope", scope), ("category_id", category_id), ("room_id", room_id),
            ("city_id", city_id), ("cursor", cursor), ("limit", limit),
        )
        if value is not None
    }

    # raise_app_exceptions=False: неожиданное исключение в ленте должно прийти
    # на экран ответом 500, а не сломать саму прокси-ручку. В лог и Sentry
    # оно попадает на общих основаниях.
    transport = httpx.ASGITransport(app=request.app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://feed-preview.local") as client:
        upstream = await client.get(path, params=params, headers=headers)

    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type", "application/json"),
        headers={"Cache-Control": "no-store"},
    )
