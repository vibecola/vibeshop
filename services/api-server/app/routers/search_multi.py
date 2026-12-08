"""POST /search — общий поиск экрана приложения.

Раньше приложение слало экран поиска в Typesense одним multi_search, и
компании искались только по названию: «стул» находил «Студия тепла»
(опечатка + префикс), а тех, кто стулья продаёт, не находил вовсе. Теперь
ветки приходят сюда: товары идут мозаикой, компании — по названию и по
ассортименту, специалисты и проекты пересылаются как есть (дизайн:
docs/plans/2026-09-18-search-endpoint-design.md, контракт:
docs/mobile-search-api.md).

HMAC-подписи нет по той же причине, что у лент (app/routers/projects_feed.py):
выдача публична и без неё — анонимный ключ Typesense ищет по тем же
коллекциям. Защита от нагрузки — лимит ниже.

Отдельной ручки POST /products/search больше нет: она появилась раньше общей,
ни одна выпущенная сборка в неё не ходила, и второй вход в тот же поиск был бы
только местом для расхождений. Товары — ветка `products` этого запроса.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from app.models.search_multi import MultiSearchRequest
from app.redis import SafeRedis, get_redis
from app.services.product_search.service import ProductSearchService
from app.services.search_multi.service import MultiSearchService
from app.utils.rate_limit import RATE_LIMIT_SEARCH, limiter

router = APIRouter(tags=["Search"])


@router.post(
    "/search",
    summary="Общий поиск: товары, компании, специалисты, проекты",
    description=(
        "Тело — список веток, как у `multi_search` Typesense; ответ — `{\"results\": [...]}` в том же "
        "порядке и в форме Typesense. Ветка `products` — структурные фильтры и мозаика компаний. Ветка `companies` "
        "находит компании по названию и по тому, что они продают. Неудавшаяся ветка приходит как "
        "`{\"code\": 503, \"error\": ...}` на своём месте, остальные — как обычно."
    ),
)
@limiter.limit(RATE_LIMIT_SEARCH)
async def search(
    request: Request,
    response: Response,
    body: MultiSearchRequest,
    redis: SafeRedis = Depends(get_redis),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return await MultiSearchService(product_search=ProductSearchService(redis)).search(body)
