"""Приём сессий чтения статьи: глубина дочитывания и публикация в стрим.

Главное решение здесь одно: **глубину считает сервер, а не клиент**. Клиент
сообщает номер самого дальнего увиденного блока, сервер переводит его в долю
прочитанного ТЕКСТА по карте длины статьи. Это тот же приём, что с
длительностью ролика в video_views.py, и по той же причине: приняв глубину
готовой, мы бы проверяли клиента им же самим.

Почему доля текста, а не проценты скролла или номер блока сам по себе:

  * проценты пикселей зависят от экрана, размера шрифта и доли картинок —
    50% высоты у статьи с галереей может быть 15% текста, и сравнивать такую
    глубину между статьями нельзя;
  * номер блока от устройства не зависит, но блоки разного размера: «30-й из
    60» не значит «половина», если первые тридцать — заголовок и список.

Карта длины (слов накопительно до каждого блока) строится из того же
`app/utils/article_text.py`, которым считается `reading_minutes`: числитель и
знаменатель одной дроби обязаны считаться одинаково.

Антинакрутка здесь лёгкая и без состояния: правдоподобие проверяется
арифметикой, которая у сервера уже есть, — сколько слов зритель якобы прочитал
и за сколько времени. Скорость выше человеческой означает скролл в конец, а не
чтение; такая сессия сохраняется с `counted=false` (сырьё нужно целиком) и не
двигает счётчики. Ни Redis-капов, ни весов: у глубины чтения нет витринного
счётчика, который стоило бы накручивать.
"""
import json
import time

import asyncpg

from app.config import settings
from app.models.analytics_sources import normalize as normalize_source
from app.models.article_reads import ArticleReadBatch, ArticleReadSession
from app.redis import SafeRedis
from app.utils.article_text import block_word_counts
from app.utils.logging import get_logger

logger = get_logger("services.article_reads")

_STREAM = "analytics:article_read"
# Совпадает с STREAM_MAXLEN воркера.
_STREAM_MAXLEN = 10_000

# Кеш карты длины статьи. Ключ без версии, поэтому правка статьи до истечения
# TTL считается по прежней карте — расхождение на одну кешируемую минуту в
# метрике, которая всё равно усредняется по дням. Версионировать ключ значило бы
# спрашивать updated_at у БД, то есть ровно тот запрос, которого кеш избегает.
_MAP_CACHE_PREFIX = "ar:map:"
# Статьи нет (не опубликована, удалена) — короткий отрицательный кеш: статью
# могли опубликовать секунду назад.
_MAP_UNKNOWN = "-"
_MAP_MISS_TTL_SECONDS = 60


class ArticleReadTracker:
    """Считает глубину дочитывания по батчу сессий и публикует их в стрим."""

    def __init__(self, redis: SafeRedis, pool: asyncpg.Pool) -> None:
        self.redis = redis
        self.pool = pool

    async def track(
        self,
        batch: ArticleReadBatch,
        *,
        user_id: int | None,
        account_id: int | None,
        client: dict[str, str] | None = None,
    ) -> dict[str, int]:
        """Принимает батч; возвращает счётчики для лога (не для клиента).

        `client` — свойства приложения из заголовков (app/utils/client_meta.py).
        """
        received_ms = int(time.time() * 1000)
        maps = await self._resolve_word_maps({s.article_id for s in batch.sessions})

        records: list[dict[str, str]] = []
        counted_total = 0
        for session in batch.sessions:
            words = maps.get(session.article_id)
            # Единственное, что отбрасывается совсем: статьи нет, значит нет и
            # знаменателя. FK между mydb и БД аналитики не существует, и это
            # единственная проверка существования article_id.
            if words is None:
                continue

            depth = self._depth(session, words)
            counted = self._is_plausible(session, depth=depth, total_words=words[-1])
            counted_total += counted
            records.append(
                self._to_fields(
                    session, batch, depth=depth, counted=counted,
                    total_words=words[-1], user_id=user_id, account_id=account_id,
                    received_ms=received_ms, client=client,
                )
            )

        stored = await self.redis.xadd_many(_STREAM, records, maxlen=_STREAM_MAXLEN)
        logger.debug(
            "article reads | received=%d stored=%d counted=%d",
            len(batch.sessions), stored, counted_total,
        )
        return {"received": len(batch.sessions), "stored": stored, "counted": counted_total}

    # ------------------------------------------------------------------ #
    # Карта длины статьи
    # ------------------------------------------------------------------ #

    async def _resolve_word_maps(self, article_ids: set[int]) -> dict[int, list[int]]:
        """id → накопительное число слов по блокам. Чего нет — того нет.

        Список длиной `len(blocks) + 1`: элемент i — сколько слов лежит ДО
        блока i, последний элемент — всего слов в статье. Такая форма и даёт
        глубину одним индексированием, и хранит знаменатель.

        Кешируется: карта меняется только при правке статьи, а читают статью
        куда чаще, чем правят.
        """
        ids = sorted(article_ids)
        cached = await self.redis.mget(*[f"{_MAP_CACHE_PREFIX}{i}" for i in ids])

        maps: dict[int, list[int]] = {}
        missing: list[int] = []
        for article_id, raw in zip(ids, cached):
            if raw is None:
                missing.append(article_id)
            elif raw != _MAP_UNKNOWN:
                maps[article_id] = json.loads(raw)
        if not missing:
            return maps

        rows = await self.pool.fetch(
            """
            SELECT id, content
            FROM mydb.articles
            WHERE id = ANY($1::int[])
              AND is_published = true
            """,
            missing,
        )
        found = {r["id"]: self._cumulative(r["content"]) for r in rows}
        maps.update(found)

        for article_id in missing:
            words = found.get(article_id)
            if words is not None:
                await self.redis.set(
                    f"{_MAP_CACHE_PREFIX}{article_id}",
                    json.dumps(words),
                    ex=settings.ARTICLE_READ_MAP_CACHE_SECONDS,
                )
            else:
                logger.warning(
                    "article reads | чтение несуществующей/неопубликованной статьи id=%s",
                    article_id,
                )
                await self.redis.set(
                    f"{_MAP_CACHE_PREFIX}{article_id}",
                    _MAP_UNKNOWN,
                    ex=_MAP_MISS_TTL_SECONDS,
                )
        return maps

    @staticmethod
    def _cumulative(content) -> list[int]:
        """Накопительные суммы слов по блокам: [0, w0, w0+w1, ...]."""
        if isinstance(content, str):
            content = json.loads(content)
        totals = [0]
        for words in block_word_counts(content):
            totals.append(totals[-1] + words)
        return totals

    # ------------------------------------------------------------------ #
    # Глубина и правдоподобие
    # ------------------------------------------------------------------ #

    @staticmethod
    def _depth(session: ArticleReadSession, words: list[int]) -> float:
        """Доля прочитанного текста: слов до самого дальнего блока / всего.

        Индекс зажимается по длине статьи: между чтением и отправкой пачки её
        могли отредактировать, и блока с таким номером уже может не быть.

        Статья без текста (одни картинки) даёт глубину 1.0 у любого, кто её
        открыл: делить не на что, а объявлять галерею непрочитанной неверно —
        читать в ней нечего.
        """
        total = words[-1]
        if total == 0:
            return 1.0
        # Блок, доехавший до порога видимости, считается прочитанным целиком —
        # отсюда +1: слова САМОГО дальнего блока входят в числитель.
        index = min(session.max_block_index + 1, len(words) - 1)
        return min(1.0, words[index] / total)

    @staticmethod
    def _is_plausible(
        session: ArticleReadSession, *, depth: float, total_words: int
    ) -> bool:
        """Считать ли эту сессию чтением.

        Два рубежа, оба — арифметика по уже известным величинам:

        1. Скорость. Прочитать 3000 слов за десять секунд нельзя; это скролл до
           конца, а не чтение. Порог берётся с большим запасом относительно
           живого чтения (160 слов/мин) — режется невозможное, а не быстрое.
        2. Минимальное активное время. Открыл и сразу закрыл — это `view`,
           который уже посчитан отдельным событием; засчитывать это ещё и
           чтением значило бы считать одно действие дважды.

        Не прошедшее НЕ выбрасывается: сессия пишется с counted=false и остаётся
        в сырье. Она по-прежнему нужна для кривой удержания по блокам — уход на
        третьем блоке это факт о статье, а не мусор.
        """
        if session.active_ms < settings.ARTICLE_READ_MIN_ACTIVE_MS:
            return False
        words_read = depth * total_words
        minutes = session.active_ms / 60_000
        if minutes <= 0:
            return words_read == 0
        return words_read / minutes <= settings.ARTICLE_READ_MAX_WPM

    # ------------------------------------------------------------------ #
    # Событие
    # ------------------------------------------------------------------ #

    def _to_fields(
        self,
        session: ArticleReadSession,
        batch: ArticleReadBatch,
        *,
        depth: float,
        counted: bool,
        total_words: int,
        user_id: int | None,
        account_id: int | None,
        received_ms: int,
        client: dict[str, str] | None = None,
    ) -> dict[str, str]:
        """Строка события для стрима. Все значения — строки, как требует XADD."""
        # Дочитал — не «доскроллил до последнего блока»: внизу статьи почти
        # всегда стоит карточка автора и похожие материалы, и требовать
        # буквально последний блок значило бы объявить недочитавшими всех.
        completed = counted and depth >= settings.ARTICLE_READ_COMPLETION_DEPTH

        # source входит в первичный ключ action_daily — произвольная строка
        # завела бы там по строке на событие (models/analytics_sources.py).
        # Незнакомое значение больше НЕ выбрасывает сессию: новая сборка может
        # завести поверхность раньше бэкенда, и терять из-за этого дочитывания
        # хуже, чем на время потерять их разрез по источнику.
        source, source_raw = normalize_source(session.source)

        attributes = {
            "active_ms": session.active_ms,
            "max_block_index": session.max_block_index,
            "total_words": total_words,
            "words_read": round(depth * total_words),
            "completed": completed,
            # Время получения пачки сервером — тот же дешёвый сигнал живого
            # клиента, что и у видео: у него разница со started_at размазана,
            # у скрипта постоянна.
            "received_ms": received_ms,
            **(client or {}),
        }
        if source_raw:
            attributes["source_raw"] = source_raw
        if session.scroll_percent is not None:
            attributes["scroll_percent"] = session.scroll_percent
        if account_id is not None:
            # id мобильного customer — в attributes, а НЕ в колонку user_id:
            # там id из mydb, это другая последовательность, и в одной колонке
            # они склеились бы в несуществующего человека.
            attributes["account_id"] = account_id

        fields: dict[str, str] = {
            "event_id": str(session.event_id),
            "entity_type": "article",
            "entity_id": str(session.article_id),
            "action": "article_read",
            "ts": str(int(session.started_at.timestamp() * 1000)),
            "device_id": str(batch.device_id),
            "counted": "1" if counted else "0",
            # Доля прочитанного едет в ту же колонку, что доля досмотра у видео:
            # величина одна и та же — качество взаимодействия с объектом.
            "engagement": f"{depth:.4f}",
            "attributes": json.dumps(attributes, ensure_ascii=False),
        }
        if source:
            fields["source"] = source
        if user_id is not None:
            fields["user_id"] = str(user_id)
        return fields
