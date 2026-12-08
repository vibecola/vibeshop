"""Конвейер ленты: кандидаты → баллы → раскладка → снимок → страница.

Движок не знает, что такое проект. Он работает через FeedSource: источник
приносит кандидатов с признаками и собирает карточки по списку id. Товары и
видео подключаются как ещё один источник — с потолком пула кандидатов внутри
источника (см. дизайн), движок об этом не знает.

Источник сам считает балл (source.score) и сам получает сид сессии
(candidates(kind, feed_id=...)): у товаров своя формула и своя холодная
выборка, которая обязана быть разной у разных людей и воспроизводимой при
пересборке снимка.

Первая страница ранжирует всех кандидатов и кладёт порядок в Redis. Следующие
читают снимок и режут его. Снимок помнит, какой ленте он принадлежит
(entity_type): курсор чужой ленты — битый курсор, а не 200 с объектами,
у которых случайно те же id. Если снимка нет, а ленте меньше TTL (время зашито в
feed_id) — Redis недоступен: порядок пересобирается от того же сида и
воспроизводится, пока набор кандидатов не менялся. Старше TTL — FeedExpired,
роутер отвечает 410.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from app.config import settings
from app.redis import SafeRedis
from app.services.feed.arrange import arrange
from app.services.feed.ranking import RankableCandidate
from app.services.feed.session import (
    FeedSnapshot,
    InvalidCursor,
    decode_cursor,
    encode_cursor,
    feed_created_at_ms,
    load_snapshot,
    new_feed_id,
    save_snapshot,
)
from app.utils.logging import get_logger

logger = get_logger("feed.engine")


class FeedExpired(Exception):
    """Курсор старше TTL снимка, и снимка уже нет."""


class FeedSource(Protocol):
    entity_type: str
    algo: str

    async def candidates(self, kind: str, *, feed_id: str) -> list[RankableCandidate]: ...

    def score(self, candidates: Sequence[RankableCandidate], *, now: datetime) -> dict[int, float]: ...

    def random_order(self, kind: str) -> bool: ...

    # Необязательно: `arrange(candidates, scores, seed) -> list[int]` — своя
    # раскладка источника вместо общей arrange.py (товары, products_v3).

    # kind — чтобы страница перепроверила фильтр режима на свежих данных: снимок
    # собран часы назад, а объект мог за это время из режима выпасть.
    async def cards(self, ids: list[int], start_position: int, *, kind: str) -> list[dict]: ...


@dataclass(frozen=True)
class FeedPage:
    feed_id: str
    algo: str
    items: list[dict]
    next_cursor: str | None


class FeedEngine:
    def __init__(self, redis: SafeRedis, *, now: Callable[[], datetime] | None = None):
        self._redis = redis
        self._now = now or (lambda: datetime.now(UTC))

    async def _rank(self, source: FeedSource, kind: str, feed_id: str) -> tuple[list[int], int]:
        """Ранжирует кандидатов таба и раскладывает их в список id.

        Возвращает `(ids, warm_count)`: количество тёплых кандидатов нужно
        только для лога первой страницы, но раз кандидаты уже здесь, дешевле
        посчитать их тут же, чем запрашивать источник повторно.
        """
        candidates = await source.candidates(kind, feed_id=feed_id)
        if not candidates:
            return [], 0
        # Время берём из feed_id, а не из часов: пересборка снимка происходит позже
        # первой страницы, и свежесть, посчитанная по текущему времени, слегка
        # сдвинула бы баллы. Перестановка двух соседей через границу окна
        # перенесла бы карточку между страницами — дубль или пропуск. С временем
        # сессии пересборка побайтово совпадает с исходной раскладкой.
        ranked_at = datetime.fromtimestamp(feed_created_at_ms(feed_id) / 1000, UTC)
        # Формулу знает источник: у проектов и товаров они разные, а движок не
        # должен знать ни одной. Сид сессии источник уже получил в candidates.
        scores = source.score(candidates, now=ranked_at)
        # Раскладка — синхронный CPU: ограничение «автор подряд» квадратично,
        # когда одну компанию не удаётся развести. На пуле товаров в 800
        # карточек это 47 мс (одна компания) — 139 мс (700/100) на первую
        # страницу, а при лежащем Redis — на каждую. Воркер uvicorn один, поэтому
        # в поток: цикл событий за это время обслуживает остальные запросы.
        # Сама arrange не меняется, порядок тот же побайтово.
        # Источник со своей раскладкой (товары: круги по компаниям) отдаёт её
        # сам; остальные — общая раскладка по баллу.
        own_arrange = getattr(source, "arrange", None)
        if own_arrange is not None:
            ids = await asyncio.to_thread(own_arrange, candidates, scores, feed_id)
        else:
            ids = await asyncio.to_thread(
                arrange,
                candidates,
                scores,
                feed_id,
                explore_min_impressions=settings.FEED_EXPLORE_MIN_IMPRESSIONS,
                explore_every=settings.FEED_EXPLORE_EVERY,
                window=settings.FEED_SHUFFLE_WINDOW,
                max_same_author_run=settings.FEED_MAX_SAME_AUTHOR_RUN,
                random_order=source.random_order(kind),
            )
        warm_count = sum(1 for c in candidates if c.impressions_30d >= settings.FEED_EXPLORE_MIN_IMPRESSIONS)
        return ids, warm_count

    async def _page(self, source: FeedSource, snapshot: FeedSnapshot, offset: int, limit: int) -> FeedPage:
        ids = snapshot.ids[offset:offset + limit]
        items = await source.cards(ids, offset, kind=snapshot.kind) if ids else []
        end = offset + len(ids)
        next_cursor = encode_cursor(snapshot.feed_id, snapshot.kind, end) if end < len(snapshot.ids) else None
        return FeedPage(feed_id=snapshot.feed_id, algo=snapshot.algo, items=items, next_cursor=next_cursor)

    async def first_page(
        self,
        source: FeedSource,
        kind: str,
        *,
        limit: int,
        device_id: str | None,
        account_id: int | None,
    ) -> FeedPage:
        feed_id = new_feed_id(int(self._now().timestamp() * 1000))
        started = time.perf_counter()
        ids, warm_count = await self._rank(source, kind, feed_id)
        ranked_at = time.perf_counter()
        snapshot = FeedSnapshot(feed_id=feed_id, kind=kind, algo=source.algo, ids=ids,
                                device_id=device_id, account_id=account_id,
                                entity_type=source.entity_type)
        await save_snapshot(self._redis, snapshot, settings.FEED_SNAPSHOT_TTL_SECONDS)
        page = await self._page(source, snapshot, 0, limit)
        # Время по стадиям — чтобы ускорение (или замедление) первой страницы
        # было видно по логу прода, а не по ощущениям в браузере.
        logger.info("Лента %s/%s: feed_id=%s кандидатов=%s тёплых=%s холодных=%s device=%s account=%s "
                    "ранжирование=%.0fмс страница=%.0fмс",
                    source.entity_type, kind, feed_id, len(ids), warm_count, len(ids) - warm_count,
                    device_id, account_id, (ranked_at - started) * 1000,
                    (time.perf_counter() - ranked_at) * 1000)
        return page

    async def next_page(self, source: FeedSource, cursor: str, *, limit: int) -> FeedPage:
        feed_id, kind, offset = decode_cursor(cursor)
        snapshot = await load_snapshot(self._redis, feed_id)
        # Обе ленты кладут снимки под feed:<feed_id>, и без проверки курсор товаров,
        # присланный в ленту проектов, вернул бы проекты с теми же id. Снимок без
        # поля записан до его появления — принимаем как есть, пока жив TTL. algo
        # не сравниваем: смена версии формулы отвергала бы живые курсоры.
        if (snapshot is not None and snapshot.entity_type is not None
                and snapshot.entity_type != source.entity_type):
            raise InvalidCursor("курсор другой ленты")
        if snapshot is None:
            age_ms = int(self._now().timestamp() * 1000) - feed_created_at_ms(feed_id)
            if age_ms > settings.FEED_SNAPSHOT_TTL_SECONDS * 1000:
                raise FeedExpired
            logger.warning("Лента %s: снимок %s потерян, пересобираем от сида", source.entity_type, feed_id)
            try:
                ids, _ = await self._rank(source, kind, feed_id)
            except ValueError as e:
                # kind приехал из курсора: незнакомое значение — это битый курсор,
                # а не наша ошибка. Без перевода он уходил клиенту как 500.
                raise InvalidCursor("курсор несёт неизвестный kind") from e
            # device_id/account_id — зарезервированные поля для будущей персонализации
            # (история показов на человека). Курсор их не несёт, поэтому при пересборке
            # неоткуда их взять; когда персонализация появится, им нужно будет ехать в
            # курсоре или читаться заново из запроса.
            snapshot = FeedSnapshot(feed_id=feed_id, kind=kind, algo=source.algo, ids=ids,
                                    device_id=None, account_id=None, entity_type=source.entity_type)
            await save_snapshot(self._redis, snapshot, settings.FEED_SNAPSHOT_TTL_SECONDS)
        return await self._page(source, snapshot, offset, limit)
