"""Роутер поиска — выдача временных Scoped Search Keys для Typesense."""
import time
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, status
from slowapi.util import get_remote_address

from app.database import get_db_pool
from app.exceptions import ForbiddenError
from app.models.search import ScopedSearchKeyResponse, SearchLogRequest
from app.redis import SafeRedis, get_redis
from app.repositories.companies import CompanyRepository
from app.repositories.search import SearchRepository
from app.repositories.specialists import SpecialistRepository
from app.services.search import (
    SearchKeyService,
    SearchLogService,
    SearchService,
    verify_scoped_key,
)
from app.utils import security
from app.utils.admin_auth import AdminUserDep
from app.utils.rate_limit import limiter

router = APIRouter(prefix="/search", tags=["Поиск"])


# --- Dependencies ---

def get_search_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> SearchRepository:
    return SearchRepository(pool)

def get_search_service(
    repo: SearchRepository = Depends(get_search_repository),
    redis: SafeRedis = Depends(get_redis),
) -> SearchService:
    return SearchService(repo, redis)

def get_specialist_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> SpecialistRepository:
    return SpecialistRepository(pool)

def get_company_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> CompanyRepository:
    return CompanyRepository(pool)

SearchServiceDep = Annotated[SearchService, Depends(get_search_service)]


# --- Endpoints ---

@router.get("/time", summary="Время сервера (для синхронизации HMAC-подписи)")
@limiter.limit("60/minute")
async def get_server_time(request: Request) -> dict:
    """Возвращает текущее Unix-время сервера в секундах.

    Нужно мобильному клиенту, чтобы синхронизировать `X-Timestamp` для HMAC-
    подписи: окно подписи узкое (10 с), и при сбитых часах устройства подпись
    отклоняется. HMAC здесь НЕ требуется — иначе возникла бы проблема
    «курица-яйцо» (для подписи нужно время, для времени — подпись).
    """
    return {"ts": int(time.time())}


@router.get("/key", response_model=ScopedSearchKeyResponse, summary="Публичный ключ поиска")
@limiter.limit("60/minute")
async def get_public_search_key(
    request: Request,
) -> ScopedSearchKeyResponse:
    """
    Возвращает временный Scoped Search Key с фильтром `is_public:true`.
    Ключ действителен 1 час. Авторизация не требуется.

    HMAC-подписи здесь нет намеренно. Она защищала выдачу ключа, но не сам
    поиск: клиент по этому ключу час ходит в Typesense напрямую (node_url
    публичный), и те запросы API-сервер не видит. Секрет при этом лежит в
    бинарнике мобилки, а рядом стоит /key/widget с тем же
    `filter_by: is_public:true` вообще без подписи — то есть обходилась она
    одним эндпоинтом вбок. Ограничение частоты поиска живёт в nginx перед
    публичным Typesense (search.erablaga.ru), выдачи ключей — в limiter выше.

    Мобильный клиент по-прежнему шлёт X-Timestamp/X-Signature/X-Nonce —
    заголовки просто игнорируются, ломать старые сборки не нужно.
    """
    service = SearchKeyService()
    result = service.generate_scoped_key()
    return ScopedSearchKeyResponse(**result)


@router.get(
    "/key/widget",
    response_model=ScopedSearchKeyResponse,
    summary="Ключ поиска для виджетов (специалисты, компании)",
)
@limiter.limit("60/minute")
async def get_widget_search_key(
    request: Request,
) -> ScopedSearchKeyResponse:
    """
    Возвращает временный Scoped Search Key с фильтром `is_public:true` и лимитом 20 результатов.
    Предназначен для виджетов главной страницы (специалисты, компании).
    Ключ действителен 1 час. Авторизация не требуется.
    """
    service = SearchKeyService()
    result = service.generate_widget_key()
    return ScopedSearchKeyResponse(**result)


@router.get(
    "/key/company",
    response_model=ScopedSearchKeyResponse,
    summary="Ключ поиска для компании",
)
@limiter.limit("60/minute")
async def get_company_search_key(
    request: Request,
    current_user: dict = Depends(security.get_current_user),
    company_repo: CompanyRepository = Depends(get_company_repository),
) -> ScopedSearchKeyResponse:
    """
    Возвращает временный Scoped Search Key с фильтром `company_id:=<X>`.
    Ключ действителен 1 час. Доступно только для пользователей с ролью `company`.
    """
    user_id = current_user["id"]
    company_row = await company_repo.get_by_user_id(user_id)
    if not company_row:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Компания не найдена")

    service = SearchKeyService()
    result = service.generate_scoped_key(
        user_role="company",
        company_id=company_row["id"],
    )
    return ScopedSearchKeyResponse(**result)



@router.get(
    "/key/specialist",
    response_model=ScopedSearchKeyResponse,
    summary="Ключ поиска для специалиста",
)
@limiter.limit("60/minute")
async def get_specialist_search_key(
    request: Request,
    current_user: dict = Depends(security.get_current_user),
    specialist_repo: SpecialistRepository = Depends(get_specialist_repository),
) -> ScopedSearchKeyResponse:
    """
    Возвращает временный Scoped Search Key с фильтром `specialist_id:=<Y>`.
    Ключ действителен 1 час. Доступно только для пользователей с ролью `specialist`.
    """
    user_id = current_user["id"]
    specialist_row = await specialist_repo.get_by_user_id(user_id)
    if not specialist_row:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Специалист не найден")

    service = SearchKeyService()
    result = service.generate_scoped_key(
        user_role="specialist",
        specialist_id=specialist_row["id"],
    )
    return ScopedSearchKeyResponse(**result)


@router.get(
    "/key/video-author",
    response_model=ScopedSearchKeyResponse,
    summary="Ключ поиска для своих видео (коллекция video_posts)",
)
@limiter.limit("60/minute")
async def get_video_author_search_key(
    request: Request,
    current_user: dict = Depends(security.get_current_user),
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> ScopedSearchKeyResponse:
    """
    Возвращает Scoped Key с фильтром `author_type:=<T> && author_id:=<X>`.

    Заменяет удалённую ручку `GET /video-posts/me`: перечисление своих видео —
    как и любое другое перечисление в проекте — идёт через Typesense. Ключ
    видит свои видео в любом статусе, включая ещё не обработанные.

    Только для коллекции `video_posts`: фильтр scoped-ключа применяется ко всем
    коллекциям, а полей `author_type`/`author_id` больше ни у кого нет.
    Доступно ролям, которые могут загружать видео (компания, специалист, админ).
    """
    from app.repositories.video_posts import VideoPostRepository
    from app.services.video_posts import VideoPostService

    service = VideoPostService(VideoPostRepository(pool))
    try:
        author_type, author_id = await service.resolve_author(current_user)
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))

    result = SearchKeyService().generate_video_author_key(author_type, author_id)
    return ScopedSearchKeyResponse(**result)


@router.get(
    "/key/admin",
    response_model=ScopedSearchKeyResponse,
    summary="Ключ поиска для администратора",
)
@limiter.limit("20/minute")
async def get_admin_search_key(
    request: Request,
    current_user: AdminUserDep,
) -> ScopedSearchKeyResponse:
    """
    Возвращает временный Scoped Search Key без фильтрации по `is_public`.

    Ключ видит все документы во всех коллекциях, но только на чтение
    (права ограничены родительским search-only ключом Typesense).
    Предназначен для использования в Typesense Dashboard и отладки.
    Доступно только для администраторов.
    """
    service = SearchKeyService()
    result = service.generate_admin_key()
    return ScopedSearchKeyResponse(**result)


@router.post("/log", status_code=204, summary="Логировать поисковый запрос")
@limiter.limit("30/minute")
async def log_search_query(
    request: Request,
    body: SearchLogRequest,
    redis: SafeRedis = Depends(get_redis),
) -> None:
    """
    Логирует поисковый запрос в коллекцию popular_queries (count++).
    Используется фронтендом для записи финального полного слова поиска.
    Требует валидный Scoped Key от /search/key. Ответ: 204 No Content.
    """
    if not verify_scoped_key(body.key):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Недействительный или истёкший ключ поиска",
        )
    service = SearchLogService(redis)
    await service.log_query(body.q, get_remote_address(request))


@router.get(
    "/attr-labels",
    response_model=dict[str, str],
    summary="Маппинг полей атрибутов → русские названия",
)
async def get_search_attr_labels(service: SearchServiceDep) -> dict[str, str]:
    """
    Возвращает маппинг полей Typesense к читаемым названиям на русском.

    Пример ответа:
    ```json
    {
      "attr_tsvet": "Цвет",
      "attr_kollektsiya": "Коллекция",
      "attr_poverkhnost": "Поверхность"
    }
    ```

    Используется фронтендом для отображения фасетов. Кешируется на 1 час.
    """
    return await service.get_attr_labels()
