"""Схемы админского отчёта по контенту: статьи и ролики платформы.

Тот же набор правил, что в `models/company_analytics.py`, и по той же причине:

  * **доли нет там, где нет знаменателя.** Средняя глубина при нуле чтений —
    `None`, а не 0.0: делить не на что, и «0%» читалось бы как «дочитывают до
    нуля», хотя на деле никто не открывал;

  * **служебных величин ранжирования наружу не уходит** — ни `weighted_views`,
    ни `counted`, ни `weight`.

Отдельная от `company_analytics` пара моделей, а не переиспользование `VideoRow`
оттуда: там строка живёт внутри кабинета компании и не несёт автора, потому что
автор там один и известен заранее. Здесь автор — главная подпись строки, а
владельца нет вовсе.
"""
from datetime import date, datetime

from pydantic import BaseModel, Field

from app.models.company_analytics import DATA_SOURCE_NOTE, Period, RetentionCurve

__all__ = [
    "DATA_SOURCE_NOTE",
    "Period",
    "RetentionCurve",
    "ArticleCard",
    "ArticleRow",
    "ArticlesResponse",
    "ArticleTotals",
    "ArticleAnalyticsResponse",
    "ContentTimelinePoint",
    "ContentTimelineResponse",
    "VideoContentCard",
    "VideoContentRow",
    "VideosResponse",
    "VideoContentTotals",
    "VideoContentAnalyticsResponse",
]


class ArticleCard(BaseModel):
    """Подпись статьи в отчёте.

    `views_count` едет рядом с аналитикой намеренно и подписан на экране как
    счётчик карточки: он инкрементится в `mydb` на каждом открытии, включая
    веб, а аналитику шлёт только приложение. Числа обязаны расходиться, и
    показать их рядом дешевле, чем объяснять расхождение в поддержке.
    """
    article_id: int
    title: str | None = None
    cover_url: str | None = Field(
        default=None,
        description="Обложка из mydb.article_images; None — её не загружали",
    )
    author_name: str | None = Field(
        default=None,
        description="Специалист или подпись админа; None — автор не найден",
    )
    specialist_id: int | None = None
    is_published: bool = False
    published_at: datetime | None = None
    reading_minutes: int | None = None
    views_count: int | None = Field(
        default=None, description="Счётчик карточки из mydb, не из аналитики"
    )


class ArticleRow(ArticleCard):
    """Строка списка статей.

    `reads` — ЗАСЧИТАННЫЕ сессии чтения (порог активного времени и скорости в
    `services/article_reads.py`), а не открытия: открытия это `views`. Их
    отношение и есть «сколько открытий превратилось в чтение», поэтому оба в
    строке.
    """
    card_impressions: int = 0
    views: int = 0
    ctr: float | None = Field(
        default=None, description="Открытий на показ карточки; None — показов мало"
    )
    reads: int = 0
    read_rate: float | None = Field(
        default=None, description="Доля открытий, ставших чтением"
    )
    avg_read_time_ms: int | None = Field(
        default=None, description="Среднее активное время чтения; None — чтений нет"
    )
    avg_depth: float | None = Field(
        default=None, description="Средняя доля прочитанного; None — чтений нет"
    )
    completions: int = 0
    completion_rate: float | None = Field(
        default=None, description="Доля дочитываний от засчитанных чтений"
    )


class ArticlesResponse(BaseModel):
    period: Period
    sort: str
    published_only: bool
    data_source_note: str = DATA_SOURCE_NOTE
    items: list[ArticleRow]


class ArticleTotals(ArticleRow):
    """Итоги по одной статье за период. Форма строки списка — намеренно.

    Одна форма на строку и на карточку значит, что «средняя глубина» считается
    в одном месте и не может разойтись между таблицей и экраном объекта.
    """


class ContentTimelinePoint(BaseModel):
    """Один день. Дни без событий не приезжают — пропуски достраивает клиент."""
    day: date
    card_impressions: int = 0
    views: int = 0
    reads: int = 0
    read_time_ms: int = 0
    watch_time_ms: int = 0
    completions: int = 0


class ContentTimelineResponse(BaseModel):
    period: Period
    data_source_note: str = DATA_SOURCE_NOTE
    points: list[ContentTimelinePoint] = Field(default_factory=list)


class ArticleAnalyticsResponse(BaseModel):
    period: Period
    data_source_note: str = DATA_SOURCE_NOTE
    article: ArticleCard
    totals: ArticleTotals
    # Знаменатель кривой у статьи — засчитанные ЧТЕНИЯ, а не просмотры: корзины
    # заполняет `article_read`, и считать их от открытий значило бы делить на
    # число, в которое входят закрывшие статью на первом экране.
    retention_curve: RetentionCurve
    timeline: list[ContentTimelinePoint] = Field(default_factory=list)


class VideoContentCard(BaseModel):
    video_post_id: int
    title: str | None = None
    author_name: str | None = None
    author_type: str | None = Field(
        default=None, description="company | specialist | admin"
    )
    author_id: int | None = None
    cover_url: str | None = None
    duration_ms: int | None = None
    is_published: bool = False
    status: str | None = Field(
        default=None, description="Состояние транскодинга; not ready — ролика ещё нет"
    )


class VideoContentRow(VideoContentCard):
    """Строка списка роликов.

    `views` у видео — ДОСМОТРЫ, а не открытия карточки, поэтому удержание
    считается от `video_impressions` (запусков плеера). Слитые в одно число, они
    перестали бы отвечать, почему показанный ролик не смотрят.
    """
    card_impressions: int = 0
    video_impressions: int = 0
    views: int = 0
    retention: float | None = None
    completions: int = 0
    completion_rate: float | None = Field(
        default=None, description="Доля досмотров от запусков плеера"
    )
    watch_time_ms: int = 0
    avg_watch_time_ms: int | None = Field(
        default=None, description="Среднее время на запуск; None — запусков нет"
    )


class VideosResponse(BaseModel):
    period: Period
    sort: str
    published_only: bool
    data_source_note: str = DATA_SOURCE_NOTE
    items: list[VideoContentRow]


class VideoContentTotals(VideoContentRow):
    """Итоги по одному ролику. Форма строки — по той же причине, что у статей."""


class VideoContentAnalyticsResponse(BaseModel):
    period: Period
    data_source_note: str = DATA_SOURCE_NOTE
    video: VideoContentCard
    totals: VideoContentTotals
    retention_curve: RetentionCurve
    timeline: list[ContentTimelinePoint] = Field(default_factory=list)
