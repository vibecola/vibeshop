"""Роутер видео-постов: presigned-загрузка в S3, правка своих записей,
выдача плейлиста, админ-модерация.

Чтения здесь нет вообще — ни списка, ни карточки по id: и то и другое отдаёт
Typesense (коллекция `video_posts`). Списка не было изначально, а детальная
`GET /{video_post_id}` удалена — она отдавала ровно те же поля, что уже лежат в
документе, то есть была вторым способом собрать ту же карточку; два способа
однажды расходятся. Для экрана «мои видео» автор берёт scoped-ключ в
`GET /api/search/key/video-author`, карточка по id достаётся оттуда же
фильтром `id:=<video_post_id>`.

Исключение — `/{video_post_id}/playlist`: адреса плейлиста в индексе нет
намеренно, и это единственный способ его узнать.

Порядок роутов: все `/me/...` пути объявлены ДО `/{video_post_id}/...` — иначе
FastAPI попытается привести литерал "me" к int (см. аналогичный комментарий
в app/routers/projects.py). Для `/playlist` параметр строковый (id или
share-код), так что там литерал "me" ушёл бы в resolve_id и вернул 404 — но
порядок всё равно важен для остальных путей.
"""
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse

from app.database import get_db_pool
from app.exceptions import ForbiddenError, ValidationError, VideoPostNotFound
from app.models.video_posts import (
    VideoPostAdminUpdate,
    VideoPostInitRequest,
    VideoPostInitResponse,
    VideoPostResponse,
    VideoPostTransferRequest,
    VideoPostUpdate,
    VideoPostVerifyRequest,
)
from app.repositories.video_posts import VideoPostRepository
from app.services.video_posts import VideoPostService
from app.utils import security
from app.utils.rate_limit import RATE_LIMIT_STRICT, limiter
from app.utils.short_code import resolve_id

router = APIRouter(prefix="/video-posts", tags=["Video Posts"])


def get_video_post_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> VideoPostRepository:
    return VideoPostRepository(pool)


def get_video_post_service(
    repo: VideoPostRepository = Depends(get_video_post_repository),
) -> VideoPostService:
    return VideoPostService(repo)


VideoPostServiceDep = Annotated[VideoPostService, Depends(get_video_post_service)]


@router.post(
    "/me/init", response_model=VideoPostInitResponse, status_code=status.HTTP_201_CREATED,
)
# Каждый вызов создаёт строку в БД и выдаёт подписанный URL ещё до того, как
# что-либо загружено, — без лимита это дешёвый способ засорить таблицу
# брошенными pending_upload (их подчищает reaper, но плодить их незачем).
@limiter.limit(RATE_LIMIT_STRICT)
async def init_my_video_upload(
    request: Request,
    data: VideoPostInitRequest,
    service: VideoPostServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Создать видео-пост и получить presigned POST для прямой загрузки в S3."""
    try:
        return await service.init_upload(
            current_user, data.content_type, data.title, data.description,
        )
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/me/{video_post_id}/confirm", response_model=VideoPostResponse)
async def confirm_my_video_upload(
    video_post_id: int,
    service: VideoPostServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Подтвердить, что файл долит в S3, и поставить видео в очередь на транскод."""
    try:
        return await service.confirm_upload(current_user, video_post_id)
    except VideoPostNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


# Списочной ручки «мои видео» здесь нет и быть не должно: перечисление идёт
# через Typesense (коллекция video_posts), автор получает scoped-ключ с
# фильтром по себе — GET /api/search/key/video-author. API отдаёт только
# отдельный объект, как и для товаров/специалистов/проектов.


@router.patch("/me/{video_post_id}", response_model=VideoPostResponse)
async def update_my_video(
    video_post_id: int,
    data: VideoPostUpdate,
    service: VideoPostServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    try:
        return await service.update_my_video(current_user, video_post_id, data)
    except VideoPostNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/me/{video_post_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_video(
    video_post_id: int,
    service: VideoPostServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    try:
        await service.delete_my_video(current_user, video_post_id)
    except VideoPostNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.get(
    "/{video_post_ref}/playlist",
    status_code=status.HTTP_307_TEMPORARY_REDIRECT,
    response_class=RedirectResponse,
    responses={307: {"description": "Редирект на master.m3u8 в S3"}},
)
async def get_video_post_playlist(
    video_post_ref: str,
    service: VideoPostServiceDep,
    current_user: dict | None = Depends(security.get_current_user_optional),
):
    """Отдать master-плейлист видео — редиректом на объект в S3.

    `video_post_ref` — числовой id или 7-буквенный share-код из ссылки
    `erablaga.ru/v/{code}` (`resolve_id`, как у статей и товаров). Так открытый
    по ссылке ролик играет сразу, не резолвя код в id отдельным запросом.

    Единственный вход в плеер: поля с адресом нет ни в документе Typesense, ни
    в `VideoPostResponse`. Клиент получает адрес ОТ этой ручки, а не зашивает
    его в себя, — поэтому в день появления преролла она начнёт отдавать
    сгенерированный манифест телом (`307` → `200`), и плеер разницы не заметит.
    Сборка, выучившая прямой адрес в бакете, в тот день играла бы мимо рекламы,
    а чинится это только форс-апдейтом.

    Редирект, а не тело манифеста: тело означало бы поход в S3 на каждый
    просмотр (замер на живом бакете — ~200 мс против ~10 мс, а при
    подтормаживании хранилища и секунды) ради сокрытия адреса, которое сегодня
    ничего не защищает — бакет public-read, ключи детерминированы. Байты
    плейлиста и сегментов через api-server не идут по той же причине, по
    которой загрузка идёт presigned-ссылкой. Проксирование включается вместе с
    приватным бакетом и подписанными сегментами, см. NEC-499.

    Авторизация опциональна: анониму отдаётся только публичное видео, автору и
    админу — ещё не промодерированное (админке его надо отсмотреть, чтобы
    промодерировать, а автору — проверить, что залилось).

    307, а не 302: метод и тело обязаны сохраниться при редиректе. Кэш выключен
    намеренно — адрес мастера можно поменять (реквеуй транскода пишет тот же
    ключ, но однажды это может быть другой), и закэшированный в плеере редирект
    пережил бы правку.
    """
    video_post_id = resolve_id(video_post_ref)
    if video_post_id is None:
        raise HTTPException(status_code=404, detail="Видео-пост не найден")
    try:
        url = await service.get_playlist_url(video_post_id, current_user)
    except VideoPostNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    return RedirectResponse(
        url, status_code=status.HTTP_307_TEMPORARY_REDIRECT,
        headers={"Cache-Control": "no-store"},
    )


@router.patch("/{video_post_id}/verify", response_model=VideoPostResponse)
async def admin_verify_video_post(
    video_post_id: int,
    data: VideoPostVerifyRequest,
    service: VideoPostServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Одобрить/отклонить публикацию видео (только админ)."""
    try:
        security.check_admin(current_user, "модерировать видео")
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    try:
        return await service.admin_verify(video_post_id, data.is_verified)
    except VideoPostNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.patch("/{video_post_id}", response_model=VideoPostResponse)
async def admin_update_video_post(
    video_post_id: int,
    data: VideoPostAdminUpdate,
    service: VideoPostServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Поправить заголовок/описание любого видео (только админ).

    Отдельный путь от `PATCH /me/{id}`: тот проверяет владение и пускает
    автора к своему is_active, этот — работа модератора над чужой карточкой.
    Объявлен ПОСЛЕ `/me/{video_post_id}`, иначе литерал "me" уехал бы сюда и
    свалился на приведении к int.
    """
    try:
        security.check_admin(current_user, "редактировать чужие видео")
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    try:
        return await service.admin_update(video_post_id, data)
    except VideoPostNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{video_post_id}", status_code=status.HTTP_204_NO_CONTENT)
async def admin_delete_video_post(
    video_post_id: int,
    service: VideoPostServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить любое видео вместе с файлами в S3 (только админ).

    Необратимо в том же смысле, что и авторское удаление: сносится весь
    префикс `video-posts/{id}/`, восстановление — ручное, из версий бакета.
    Штатный инструмент модерации — `verify`, эта ручка для контента, которому
    в хранилище делать нечего.
    """
    try:
        security.check_admin(current_user, "удалять чужие видео")
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    try:
        await service.admin_delete(video_post_id)
    except VideoPostNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/{video_post_id}/transfer", response_model=VideoPostResponse)
async def admin_transfer_video_post(
    video_post_id: int,
    data: VideoPostTransferRequest,
    service: VideoPostServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Передать админское видео специалисту или компании (только админ).

    Ролик уходит из списка админа и появляется в кабинете получателя —
    владение видео это и есть пара (author_type, author_id), по ней же
    выдаётся scoped-ключ «мои видео». Файлы в S3 остаются на своих ключах.
    """
    try:
        security.check_admin(current_user, "передавать видео")
    except ForbiddenError as e:
        raise HTTPException(status_code=403, detail=str(e))
    try:
        return await service.admin_transfer(video_post_id, data.author_type, data.author_id)
    except VideoPostNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
