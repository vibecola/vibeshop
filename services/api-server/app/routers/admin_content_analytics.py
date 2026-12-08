"""Аналитика контента платформы: статьи и ролики. Только админ.

Четыре ручки — список и карточка объекта на каждую сущность. Данные лежат в БД
сервиса аналитики, куда api-server не ходит напрямую (см. app/clients/
analytics.py), поэтому роутер тонкий: собрать id из `mydb`, спросить внутренний
API аналитики, приклеить подписи.

**Почему это админский экран, а не блок кабинета.** У статьи нет `company_id`
вовсе (автор — специалист или админ), у ролика автор полиморфный и сегодня
почти всегда админский. Отчёт отвечает про контент платформы целиком, и
владельца, по которому его можно было бы разрезать, у этих сущностей нет.
Появится — появится и копия в кабинете, ровно как у аналитики компании: с тем
же сервисом и теми же формулами, но со списком своих id.

**Что здесь можно спросить, а чего нельзя.** Есть показы карточки, открытия,
чтения с глубиной и дочитываниями, запуски плеера, время просмотра, досмотры
и кривая удержания — всё это уже лежит в `view_daily` (миграции 008 и 017
сервиса аналитики). Нет и не будет перехода «из статьи в товар»: он приезжает
как `view` товара с `source='article'`, то есть без id конкретной статьи, и
приписать его статье нечем.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Path, Query

from app.database import get_db_pool
from app.models.content_analytics import (
    ArticleAnalyticsResponse,
    ArticlesResponse,
    VideoContentAnalyticsResponse,
    VideosResponse,
)
from app.repositories.content_analytics import ContentAnalyticsRepository
from app.services.content_analytics import ARTICLE_SORTS, VIDEO_SORTS, ContentAnalyticsService
from app.utils.admin_auth import AdminUserDep
from app.utils.logging import get_logger

router = APIRouter(tags=["Content Analytics"])
logger = get_logger("routers.admin_content_analytics")


def _service(pool: asyncpg.Pool = Depends(get_db_pool)) -> ContentAnalyticsService:
    return ContentAnalyticsService(ContentAnalyticsRepository(pool))


ServiceDep = Annotated[ContentAnalyticsService, Depends(_service)]
DateFrom = Annotated[date | None, Query(description="YYYY-MM-DD, включительно")]
DateTo = Annotated[date | None, Query(description="YYYY-MM-DD, включительно")]
PublishedOnly = Annotated[
    bool, Query(description="Только опубликованные; иначе всё, кроме удалённого")
]


@router.get(
    "/admin/analytics/content/articles",
    response_model=ArticlesResponse,
    summary="Статьи: показы, открытия, чтения, глубина, дочитывания",
    description=(
        "Все статьи, кроме удалённых. Статья без событий остаётся в списке с "
        "нулями — молчание о ней не то же самое, что её отсутствие. Доли "
        "приходят `null`, когда знаменателя нет или он ниже порога значимости."
    ),
)
async def list_articles(
    _: AdminUserDep,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    sort: Annotated[str, Query(description=f"Одна из: {', '.join(ARTICLE_SORTS)}")] = "views",
    published_only: PublishedOnly = False,
) -> ArticlesResponse:
    period = service.resolve_period(date_from, date_to)
    return await service.get_articles(period, sort, published_only)


@router.get(
    "/admin/analytics/content/articles/{article_id}",
    response_model=ArticleAnalyticsResponse,
    summary="Одна статья: итоги, кривая дочитывания, график по дням",
    description=(
        "Знаменатель кривой — засчитанные ЧТЕНИЯ, а не открытия: корзины "
        "заполняет событие `article_read`, и делить их на открытия значило бы "
        "включить в знаменатель закрывших статью на первом экране."
    ),
)
async def get_article(
    _: AdminUserDep,
    service: ServiceDep,
    article_id: Annotated[int, Path(ge=1)],
    date_from: DateFrom = None,
    date_to: DateTo = None,
) -> ArticleAnalyticsResponse:
    period = service.resolve_period(date_from, date_to)
    return await service.get_article(article_id, period)


@router.get(
    "/admin/analytics/content/videos",
    response_model=VideosResponse,
    summary="Ролики: показы, запуски, время просмотра, досмотры",
    description=(
        "`views` у ролика — ДОСМОТРЫ, а не открытия карточки, поэтому "
        "удержание считается от запусков плеера (`video_impressions`)."
    ),
)
async def list_videos(
    _: AdminUserDep,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    sort: Annotated[str, Query(description=f"Одна из: {', '.join(VIDEO_SORTS)}")] = "views",
    published_only: PublishedOnly = False,
) -> VideosResponse:
    period = service.resolve_period(date_from, date_to)
    return await service.get_videos(period, sort, published_only)


@router.get(
    "/admin/analytics/content/videos/{video_post_id}",
    response_model=VideoContentAnalyticsResponse,
    summary="Один ролик: итоги, досматриваемость, график по дням",
)
async def get_video(
    _: AdminUserDep,
    service: ServiceDep,
    video_post_id: Annotated[int, Path(ge=1)],
    date_from: DateFrom = None,
    date_to: DateTo = None,
) -> VideoContentAnalyticsResponse:
    period = service.resolve_period(date_from, date_to)
    return await service.get_video(video_post_id, period)
