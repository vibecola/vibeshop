"""Отчёт по контенту платформы: как читают статьи и досматривают ролики.

Строится из тех же дневных агрегатов, что кабинет компании, и через тот же
внутренний API сервиса аналитики. Своих чисел не считает ни одного: `reads`,
`read_time_ms`, `read_depth_sum`, `completions` и корзины удержания уже лежат
в `view_daily` (миграции 008 и 017 сервиса аналитики). Здесь только выбор
объектов, деление сумм на знаменатели и подписи из `mydb`.

**Сортировка делается здесь, а не в сервисе аналитики, и это осознанно.**
Белый список `topOrderBy` в `internal/reports/reports.go` знает `views`,
`card_impressions`, `completions`, `watch_time_ms`, `ctr` и остальное, что
нужно кабинету, — но не знает ни `reads`, ни средней глубины, ни среднего
времени чтения. Добавлять их туда пришлось бы ради экрана, который и так
забирает **весь** набор целиком: статей и роликов на платформе сотни, не
десятки тысяч, и страницы у этого списка нет. Пока набор влезает в один
запрос, сортировать его в памяти дешевле, чем держать одно правило в двух
сервисах и деплоить их согласованно. Потолок — `MaxEntityIDs` (20 000);
упрёмся в него — вот тогда и появится причина учить Go новым колонкам.

**Объект без событий остаётся в списке.** Полный набор id известен (он же и
уезжает в аналитику), а топ возвращает только то, о чём есть данные —
разность и есть «эту статью никто не открывал». Молчание о статье не должно
выглядеть как её отсутствие, поэтому такие строки едут с честными нулями и
прочерками вместо долей. Тот же приём, что `unseen` у товаров.
"""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status

from app.clients import analytics as analytics_client
from app.config import settings
from app.models.company_analytics import build_retention_curve
from app.models.content_analytics import (
    ArticleAnalyticsResponse,
    ArticleCard,
    ArticleRow,
    ArticlesResponse,
    ArticleTotals,
    ContentTimelinePoint,
    Period,
    RetentionCurve,
    VideoContentAnalyticsResponse,
    VideoContentCard,
    VideoContentRow,
    VideoContentTotals,
    VideosResponse,
)
from app.repositories.content_analytics import ContentAnalyticsRepository
from app.utils.logging import get_logger

logger = get_logger("services.content_analytics")

# Сортировки списка статей. Все считаются здесь (см. докстринг модуля).
# `low_depth` — обратная: «открывают, но бросают на первом экране». Отвечает на
# вопрос, который прямая сортировка не задаёт вовсе.
ARTICLE_SORTS = (
    "views", "card_impressions", "reads", "read_time", "depth",
    "completions", "low_depth",
)

VIDEO_SORTS = (
    "views", "card_impressions", "video_impressions", "watch_time",
    "completions", "retention", "low_retention",
)

# Ролики и статьи берутся целиком, без страниц. Потолок — тот же, что у списка
# entity_ids в сервисе аналитики (`MaxEntityIDs` в reports.go): просить больше
# бессмысленно, он всё равно откажет.
_MAX_ENTITIES = 20_000

# Порог значимости долей. Тот же, что в кабинете: доля, посчитанная по двум
# показам, выглядит на экране убедительнее всех остальных чисел и не значит
# ничего.
_MIN_FOR_RATE = settings.ANALYTICS_CTR_MIN_IMPRESSIONS


def _today_msk() -> date:
    """Сегодня в поясе, в котором сервис аналитики режет сутки.

    Через zoneinfo, а не фиксированным +3 — по той же причине, что в
    `services/company_analytics.py`: смещение это знание о правилах страны.
    """
    return datetime.now(ZoneInfo("Europe/Moscow")).date()


def _rate(numerator: int, denominator: int | None, minimum: int = 0) -> float | None:
    """Доля с порогом. Ниже порога — None, а не ноль.

    Ноль означал бы «никто не дочитал», а на самом деле это «чтений было
    столько, что доля ничего не значит». На экране разница видна: 0.0 рисуется
    честным нулём, отсутствие — прочерком.
    """
    if not denominator or denominator < minimum:
        return None
    return round(numerator / denominator, 4)


def _avg(total: int, count: int) -> int | None:
    """Среднее целое. None при нулевом знаменателе — делить не на что."""
    if not count:
        return None
    return round(total / count)


def _duration_ms(duration_seconds: int | None) -> int | None:
    if duration_seconds is None:
        return None
    return duration_seconds * 1000


def _curve(metrics: dict, base: int) -> RetentionCurve:
    """Кривая удержания. Знаменатель приходит снаружи — он разный у сущностей.

    У ролика это засчитанные просмотры, у статьи — засчитанные чтения: корзины
    заполняет `article_read`, и делить их на открытия значило бы включить в
    знаменатель тех, кто закрыл статью на первом экране.

    Сама сборка — в `build_retention_curve`: сетку (десятые доли или четверти)
    выбирает она, и выбирает в одном месте на все экраны.
    """
    return build_retention_curve(metrics, base)


class ContentAnalyticsService:
    """Админский отчёт по контенту. Прав не проверяет — это делает роутер.

    Проверять здесь нечего: у статьи и ролика нет владельца, от которого
    зависел бы доступ (см. `repositories/content_analytics.py`), а сам экран
    админский целиком. Ровно поэтому у него нет и не будет копии в кабинете:
    он отвечает про весь контент платформы разом.
    """

    def __init__(self, repo: ContentAnalyticsRepository) -> None:
        self.repo = repo

    @staticmethod
    def resolve_period(date_from: date | None, date_to: date | None) -> Period:
        """Период с проверками. Повторяет правила кабинета, включая пояс."""
        today = _today_msk()
        if date_to is None:
            date_to = today
        if date_from is None:
            date_from = date_to - timedelta(
                days=settings.ANALYTICS_REPORT_DEFAULT_DAYS - 1
            )
        if date_from > date_to:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, "Начало периода позже его конца"
            )
        days = (date_to - date_from).days + 1
        if days > settings.ANALYTICS_REPORT_MAX_DAYS:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Период больше {settings.ANALYTICS_REPORT_MAX_DAYS} дней",
            )
        return Period(date_from=date_from, date_to=date_to, days=days)

    # ------------------------------------------------------------------ #
    # Общее
    # ------------------------------------------------------------------ #

    async def _metrics_by_entity(
        self, entity_type: str, entity_ids: list[int], period: Period
    ) -> dict[int, dict]:
        """entity_id → метрики за период, для всего набора сразу.

        Один запрос на весь список, а не по объекту: у топа нет страницы, а
        `limit` равен размеру набора именно затем, чтобы вернулось всё.
        """
        if not entity_ids:
            return {}
        items = await analytics_client.top(
            date_from=str(period.date_from),
            date_to=str(period.date_to),
            entity_type=entity_type,
            entity_ids=entity_ids,
            # Сортировка тут не имеет значения — набор всё равно забирается
            # целиком и переупорядочивается ниже. `views` просто валидное
            # значение из белого списка сервиса аналитики.
            sort="views",
            limit=min(len(entity_ids), _MAX_ENTITIES),
        )
        return {int(i["entity_id"]): (i.get("metrics") or {}) for i in items}

    @staticmethod
    def _timeline_points(days: list[dict]) -> list[ContentTimelinePoint]:
        points = []
        for day in days:
            metrics = day.get("metrics") or {}
            points.append(ContentTimelinePoint(
                day=day["day"],
                card_impressions=metrics.get("card_impressions", 0),
                views=metrics.get("views", 0),
                reads=metrics.get("reads", 0),
                read_time_ms=metrics.get("read_time_ms", 0),
                watch_time_ms=metrics.get("watch_time_ms", 0),
                completions=metrics.get("completions", 0),
            ))
        return points

    # ------------------------------------------------------------------ #
    # Статьи
    # ------------------------------------------------------------------ #

    @staticmethod
    def _article_row(card: dict, metrics: dict) -> ArticleRow:
        """Строка статьи. Единственное место, где считаются её доли.

        Одна функция на список и на карточку объекта — иначе «средняя глубина»
        в таблице и на экране статьи однажды посчиталась бы по-разному.
        """
        impressions = metrics.get("card_impressions", 0)
        views = metrics.get("views", 0)
        reads = metrics.get("reads", 0)
        read_time = metrics.get("read_time_ms", 0)
        depth_sum = metrics.get("read_depth_sum", 0.0)
        completions = metrics.get("completions", 0)
        return ArticleRow(
            article_id=card["id"],
            title=card.get("title"),
            cover_url=card.get("cover_url"),
            author_name=card.get("author_name"),
            specialist_id=card.get("specialist_id"),
            is_published=bool(card.get("is_published")),
            published_at=card.get("published_at"),
            reading_minutes=card.get("reading_minutes"),
            views_count=card.get("views_count"),
            card_impressions=impressions,
            views=views,
            ctr=_rate(views, impressions, _MIN_FOR_RATE),
            reads=reads,
            read_rate=_rate(reads, views),
            avg_read_time_ms=_avg(read_time, reads),
            # Глубина уже доля: сумма долей на число чтений, без порога — здесь
            # знаменатель это сами чтения, и одно чтение даёт осмысленную
            # глубину, в отличие от CTR на одном показе.
            avg_depth=round(depth_sum / reads, 4) if reads else None,
            completions=completions,
            completion_rate=_rate(completions, reads),
        )

    @staticmethod
    def _sort_articles(rows: list[ArticleRow], sort: str) -> list[ArticleRow]:
        """Сортировка в памяти. None всегда внизу, в обе стороны.

        Строка без знаменателя не «худшая» и не «лучшая» — про неё просто
        нечего сказать, и в обратных сортировках она обязана остаться внизу,
        иначе «где хуже всего дочитывают» возглавят статьи без единого чтения.
        """
        def key_desc(value: float | int | None) -> tuple[int, float]:
            return (0, 0.0) if value is None else (1, float(value))

        def key_asc(value: float | int | None) -> tuple[int, float]:
            return (1, 0.0) if value is None else (0, float(value))

        keys = {
            "views": lambda r: key_desc(r.views),
            "card_impressions": lambda r: key_desc(r.card_impressions),
            "reads": lambda r: key_desc(r.reads),
            "read_time": lambda r: key_desc(r.avg_read_time_ms),
            "depth": lambda r: key_desc(r.avg_depth),
            "completions": lambda r: key_desc(r.completions),
            "low_depth": lambda r: key_asc(r.avg_depth),
        }
        reverse = sort != "low_depth"
        return sorted(rows, key=keys[sort], reverse=reverse)

    async def get_articles(
        self, period: Period, sort: str, published_only: bool
    ) -> ArticlesResponse:
        article_ids = await self.repo.get_article_ids(published_only)
        return await self.build_articles(article_ids, period, sort, published_only)

    async def build_articles(
        self, article_ids: list[int], period: Period, sort: str, published_only: bool
    ) -> ArticlesResponse:
        """Отчёт по ГОТОВОМУ набору id.

        Набор приходит снаружи, потому что «какие статьи считать» — единственное,
        чем отличается кабинет специалиста от админского экрана: там весь
        контент платформы, здесь статьи одного автора. Всё остальное — доли,
        пороги, сортировки, прочерки вместо нулей — обязано совпадать до
        последнего знака, поэтому считается тут, а не копией в соседнем сервисе.
        """
        if sort not in ARTICLE_SORTS:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Неизвестная сортировка {sort!r}; допустимы: {', '.join(ARTICLE_SORTS)}",
            )

        if not article_ids:
            return ArticlesResponse(
                period=period, sort=sort, published_only=published_only, items=[]
            )

        metrics_by_id, cards = await asyncio.gather(
            self._metrics_by_entity("article", article_ids, period),
            self.repo.get_article_cards(article_ids),
        )
        rows = [
            self._article_row(card, metrics_by_id.get(article_id, {}))
            for article_id in article_ids
            if (card := cards.get(article_id)) is not None
        ]
        return ArticlesResponse(
            period=period,
            sort=sort,
            published_only=published_only,
            items=self._sort_articles(rows, sort),
        )

    async def get_article(self, article_id: int, period: Period) -> ArticleAnalyticsResponse:
        card = await self.repo.get_article_card(article_id)
        if card is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Статья не найдена")

        summary, days = await asyncio.gather(
            analytics_client.summary(
                date_from=str(period.date_from), date_to=str(period.date_to),
                entity_type="article", entity_ids=[article_id],
            ),
            analytics_client.timeline(
                date_from=str(period.date_from), date_to=str(period.date_to),
                entity_type="article", entity_ids=[article_id],
            ),
        )
        metrics = summary.get("metrics") or {}
        row = self._article_row(card, metrics)
        return ArticleAnalyticsResponse(
            period=period,
            article=ArticleCard(**row.model_dump(include=set(ArticleCard.model_fields))),
            totals=ArticleTotals(**row.model_dump()),
            retention_curve=_curve(metrics, metrics.get("reads", 0)),
            timeline=self._timeline_points(days),
        )

    # ------------------------------------------------------------------ #
    # Ролики
    # ------------------------------------------------------------------ #

    @staticmethod
    def _video_row(card: dict, metrics: dict) -> VideoContentRow:
        impressions = metrics.get("card_impressions", 0)
        starts = metrics.get("video_impressions", 0)
        views = metrics.get("views", 0)
        completions = metrics.get("completions", 0)
        watch_time = metrics.get("watch_time_ms", 0)
        return VideoContentRow(
            video_post_id=card["id"],
            title=card.get("title"),
            author_name=card.get("author_name"),
            author_type=card.get("author_type"),
            author_id=card.get("author_id"),
            cover_url=card.get("poster_url"),
            duration_ms=_duration_ms(card.get("duration_seconds")),
            is_published=bool(card.get("is_published")),
            status=card.get("status"),
            card_impressions=impressions,
            video_impressions=starts,
            views=views,
            # Удержание — от ЗАПУСКОВ плеера, а не от показов карточки: показ
            # это «увидел обложку в ленте», и делить досмотры на него значило бы
            # смешать два разных вопроса.
            retention=_rate(views, starts, _MIN_FOR_RATE),
            completions=completions,
            completion_rate=_rate(completions, starts),
            watch_time_ms=watch_time,
            avg_watch_time_ms=_avg(watch_time, starts),
        )

    @staticmethod
    def _sort_videos(rows: list[VideoContentRow], sort: str) -> list[VideoContentRow]:
        def key_desc(value: float | int | None) -> tuple[int, float]:
            return (0, 0.0) if value is None else (1, float(value))

        def key_asc(value: float | int | None) -> tuple[int, float]:
            return (1, 0.0) if value is None else (0, float(value))

        keys = {
            "views": lambda r: key_desc(r.views),
            "card_impressions": lambda r: key_desc(r.card_impressions),
            "video_impressions": lambda r: key_desc(r.video_impressions),
            "watch_time": lambda r: key_desc(r.avg_watch_time_ms),
            "completions": lambda r: key_desc(r.completions),
            "retention": lambda r: key_desc(r.retention),
            "low_retention": lambda r: key_asc(r.retention),
        }
        reverse = sort != "low_retention"
        return sorted(rows, key=keys[sort], reverse=reverse)

    async def get_videos(
        self, period: Period, sort: str, published_only: bool
    ) -> VideosResponse:
        video_ids = await self.repo.get_video_ids(published_only)
        return await self.build_videos(video_ids, period, sort, published_only)

    async def build_videos(
        self, video_ids: list[int], period: Period, sort: str, published_only: bool
    ) -> VideosResponse:
        """Отчёт по готовому набору id — см. `build_articles`."""
        if sort not in VIDEO_SORTS:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"Неизвестная сортировка {sort!r}; допустимы: {', '.join(VIDEO_SORTS)}",
            )

        if not video_ids:
            return VideosResponse(
                period=period, sort=sort, published_only=published_only, items=[]
            )

        metrics_by_id, cards = await asyncio.gather(
            self._metrics_by_entity("video_post", video_ids, period),
            self.repo.get_video_cards(video_ids),
        )
        rows = [
            self._video_row(card, metrics_by_id.get(video_id, {}))
            for video_id in video_ids
            if (card := cards.get(video_id)) is not None
        ]
        return VideosResponse(
            period=period,
            sort=sort,
            published_only=published_only,
            items=self._sort_videos(rows, sort),
        )

    async def get_video(
        self, video_post_id: int, period: Period
    ) -> VideoContentAnalyticsResponse:
        card = await self.repo.get_video_card(video_post_id)
        if card is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Ролик не найден")

        summary, days = await asyncio.gather(
            analytics_client.summary(
                date_from=str(period.date_from), date_to=str(period.date_to),
                entity_type="video_post", entity_ids=[video_post_id],
            ),
            analytics_client.timeline(
                date_from=str(period.date_from), date_to=str(period.date_to),
                entity_type="video_post", entity_ids=[video_post_id],
            ),
        )
        metrics = summary.get("metrics") or {}
        row = self._video_row(card, metrics)
        return VideoContentAnalyticsResponse(
            period=period,
            video=VideoContentCard(
                **row.model_dump(include=set(VideoContentCard.model_fields))
            ),
            totals=VideoContentTotals(**row.model_dump()),
            retention_curve=_curve(metrics, metrics.get("views", 0)),
            timeline=self._timeline_points(days),
        )
