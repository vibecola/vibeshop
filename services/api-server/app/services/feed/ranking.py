"""Балл кандидата ленты, версия projects_v1.

    score = 0.45 × quality/100 + 0.20 × freshness + 0.35 × perf + bonus/100

  quality   — заполненность карточки (quality.py), 0..100;
  freshness — exp(-age_days / tau), половина примерно за месяц, никогда не 0;
  perf      — сглаженный CTR относительно среднего по кандидатам: средний = 0.5,
              вдвое лучше среднего = 1.0, потолок. Сглаживание к среднему
              (views + k·mean) / (impressions + k) — чтобы объект, вышедший из
              фазы исследования на сотом показе, не провалился на сотни мест:
              при малом числе показов оценка почти равна средней;
  bonus     — ручной приоритет специалиста, 20 / sqrt(priority_rank) баллов.
              Первое место стоит столько же, сколько отличное описание, и не
              гарантирует позицию (docs/plans/2026-07-14-content-ranking-design.md).

Всё чистое: ни БД, ни времени — `now` передаётся снаружи, чтобы балл был
воспроизводим и тестируем.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

ALGO = "projects_v1"

# Средний CTR, когда ни у одного кандидата нет показов (пустая аналитика).
DEFAULT_CTR = 0.05
_MANUAL_BONUS_MAX = 20.0

_W_QUALITY = 0.45
_W_FRESHNESS = 0.20
_W_PERFORMANCE = 0.35


@dataclass(frozen=True)
class Candidate:
    id: int
    author_key: str
    quality_score: float
    created_at: datetime
    impressions_30d: int
    views_30d: int
    manual_rank: int | None


class RankableCandidate(Protocol):
    """Что нужно раскладке и движку от кандидата любого типа объекта.

    Формулу балла знает источник (FeedSource.score), а раскладке нужны только
    эти три поля — поэтому товары подключаются со своим ProductCandidate, не
    наследуя Candidate проектов.
    """

    id: int
    author_key: str
    impressions_30d: int


def mean_rate(events: int, base: int, default: float) -> float:
    """Средняя ставка по кандидатам; пустая аналитика — приор.

    Ноль событий при живом знаменателе тоже даёт приор: это не «ставка ноль»,
    а «аналитика ещё не набрала», и делить на ноль в normalized_rate нельзя.
    """
    if base <= 0 or events <= 0:
        return default
    return events / base


def mean_ctr(candidates: Sequence[Candidate]) -> float:
    return mean_rate(
        sum(c.views_30d for c in candidates),
        sum(c.impressions_30d for c in candidates),
        DEFAULT_CTR,
    )


def freshness(created_at: datetime, now: datetime, tau_days: float) -> float:
    """exp(-возраст/τ). Наивное время считается UTC.

    mydb.products.created_at — `timestamp without time zone` (DEFAULT
    CURRENT_TIMESTAMP в сессии с TimeZone=GMT, то есть UTC), а у проектов
    колонка timestamptz. Время ранжирования всегда с поясом, и вычитание
    наивного из осведомлённого падало TypeError — вся лента товаров отвечала
    500. Нормализуем здесь, в одном месте для всех типов объектов.
    """
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    age_days = max(0.0, (now - created_at).total_seconds() / 86400.0)
    return math.exp(-age_days / tau_days)


def normalized_rate(events: int, base: int, mean: float, smoothing: int) -> float:
    """Сглаженная к среднему ставка, нормированная: средний = 0.5, вдвое лучше = 1.0, потолок.

    Сглаживание (events + k·mean) / (base + k) — чтобы объект, вышедший из фазы
    исследования на сотом показе, не провалился на сотни мест: при малом
    знаменателе оценка почти равна средней.
    """
    # smoothing — настройка из env; 0 обнулил бы знаменатель, если её так выставят.
    k = max(smoothing, 1)
    if mean <= 0:
        return 0.5
    smoothed = (events + k * mean) / (base + k)
    return min(max(smoothed / mean, 0.0), 2.0) / 2.0


def manual_bonus(rank: int | None) -> float:
    if rank is None or rank <= 0:
        return 0.0
    return _MANUAL_BONUS_MAX / math.sqrt(rank)


def score_candidates(
    candidates: Sequence[Candidate],
    *,
    now: datetime,
    tau_days: float,
    smoothing: int,
) -> dict[int, float]:
    mean = mean_ctr(candidates)
    scores: dict[int, float] = {}
    for c in candidates:
        scores[c.id] = round(
            _W_QUALITY * c.quality_score / 100.0
            + _W_FRESHNESS * freshness(c.created_at, now, tau_days)
            + _W_PERFORMANCE * normalized_rate(c.views_30d, c.impressions_30d, mean, smoothing)
            + manual_bonus(c.manual_rank) / 100.0,
            6,
        )
    return scores
