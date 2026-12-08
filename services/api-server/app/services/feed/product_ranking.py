"""Балл товара в товарной ленте.

С products_v3 балл упорядочивает товары только внутри компании: порядок между
компаниями решает раскладка (company_layout.py) — приоритет, близость к разделу,
круги. Ниже — история формулы с products_v2, она не менялась; уценка повторов
(spread_companies) удалена вместе с пулом: круги разводят компании сами.

    score = 0.50 × заполненность/100 + 0.10 × свежесть + 0.40 × реакция + 0.5 × бонус/100
    реакция = 0.6 × (показ → открытие) + 0.4 × (открытие → корзина)

и затем k-й по баллу товар компании в пуле умножается на decay^k
(spread_companies). Отличия от products_v1 — оба из прода сентября 2026, где у
товаров ещё нет показов и балл решают заполненность и бонус, то есть свойства
компании, а не товара:

  - Бонус за ручной приоритет вдвое меньше: 20/sqrt(rank) × 0.5, первое место —
    20 баллов заполненности. При полном весе оно стоило 40, и компания с первым
    местом стояла над лучшей карточкой любой другой.
  - Уценка повторов. Две компании с баллом выше, чем у лучшего товара всех
    остальных, занимали ленту страницами: ограничение «не больше двух подряд»
    только чередовало их между собой. С уценкой второй товар сильной компании
    уступает первому товару следующей, и порядок остаётся порядком качества —
    просто качество компании засчитывается не по разу на каждый её товар.

Заполненность весит больше, чем у проектов (0.45): пустая карточка — главная
беда каталога. Свежесть меньше (0.20): товар не новость, а дозированный ввод
нового делают слоты исследования в раскладке, а не прибавка к баллу.

Две ставки вместо одной: первая отвечает на «работает ли обложка и цена»,
вторая — «работает ли сама карточка». Веса 0.6/0.4: у первой знаменатель
больше и она надёжнее, у второй сильнее смысл. Пороги сглаживания разные,
потому что разные знаменатели: показов много (ANALYTICS_CTR_MIN_IMPRESSIONS),
открытий на порядок меньше (FEED_CART_MIN_VIEWS).

Скидка в балл не входит: это решение продавца, а не качество карточки.
feed_rank тоже: чередование поставщиков делают квота компании в пуле и
ограничение «не больше двух подряд» в раскладке.

Всё чистое: ни БД, ни времени — `now` передаётся снаружи, чтобы балл был
воспроизводим и тестируем.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from app.services.feed.ranking import (
    DEFAULT_CTR,
    freshness,
    manual_bonus,
    mean_rate,
    normalized_rate,
)

ALGO = "products_v3"

# Приор средней ставки «открытие → корзина», когда аналитика пуста. Тот же
# смысл, что у DEFAULT_CTR в ranking.py; калибруется по первым данным.
DEFAULT_CART_RATE = 0.08

_W_QUALITY = 0.50
_W_FRESHNESS = 0.10
_W_PERFORMANCE = 0.40
_W_CTR = 0.6
_W_CART = 0.4
# Доля бонуса ranking.manual_bonus: у проектов он входит целиком, здесь — половиной.
_W_MANUAL = 0.5


@dataclass(frozen=True)
class ProductCandidate:
    id: int
    author_key: str
    quality_score: float
    created_at: datetime
    impressions_30d: int
    views_30d: int
    cart_30d: int
    manual_rank: int | None


def mean_rates(candidates: Sequence[ProductCandidate]) -> tuple[float, float]:
    """Средние по пулу: (показ → открытие, открытие → корзина)."""
    impressions = sum(c.impressions_30d for c in candidates)
    views = sum(c.views_30d for c in candidates)
    cart = sum(c.cart_30d for c in candidates)
    return (
        mean_rate(views, impressions, DEFAULT_CTR),
        mean_rate(cart, views, DEFAULT_CART_RATE),
    )


def _score_one(
    c: ProductCandidate,
    *,
    now: datetime,
    tau_days: float,
    ctr_mean: float,
    cart_mean: float,
    ctr_smoothing: int,
    cart_smoothing: int,
) -> float:
    performance = (
        _W_CTR * normalized_rate(c.views_30d, c.impressions_30d, ctr_mean, ctr_smoothing)
        + _W_CART * normalized_rate(c.cart_30d, c.views_30d, cart_mean, cart_smoothing)
    )
    return round(
        _W_QUALITY * c.quality_score / 100.0
        + _W_FRESHNESS * freshness(c.created_at, now, tau_days)
        + _W_PERFORMANCE * performance
        + _W_MANUAL * manual_bonus(c.manual_rank) / 100.0,
        6,
    )


def preliminary_score(
    c: ProductCandidate,
    *,
    now: datetime,
    tau_days: float,
    ctr_smoothing: int,
    cart_smoothing: int,
) -> float:
    """Та же формула с приорами вместо средних по пулу — для отсечки пула.

    Средние считаются по пулу, а пул ещё не собран, поэтому отсечка «верхние
    600» приблизительна: итоговый балл переставит отобранных между собой, но
    не вернёт 601-го (docs/plans/2026-09-10-products-feed-design.md).
    """
    return _score_one(
        c, now=now, tau_days=tau_days, ctr_mean=DEFAULT_CTR, cart_mean=DEFAULT_CART_RATE,
        ctr_smoothing=ctr_smoothing, cart_smoothing=cart_smoothing,
    )


def score_product_candidates(
    candidates: Sequence[ProductCandidate],
    *,
    now: datetime,
    tau_days: float,
    ctr_smoothing: int,
    cart_smoothing: int,
) -> dict[int, float]:
    ctr_mean, cart_mean = mean_rates(candidates)
    return {
        c.id: _score_one(
            c, now=now, tau_days=tau_days, ctr_mean=ctr_mean, cart_mean=cart_mean,
            ctr_smoothing=ctr_smoothing, cart_smoothing=cart_smoothing,
        )
        for c in candidates
    }
