"""Формула балла: сглаженный CTR без обрыва, свежесть, ограниченный бонус."""
from datetime import UTC, datetime, timedelta

import pytest

from app.services.feed.ranking import Candidate, mean_ctr, score_candidates

NOW = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)


def cand(id_, *, quality=50.0, age_days=0, impressions=0, views=0, rank=None, author="a"):
    return Candidate(id=id_, author_key=author, quality_score=quality,
                     created_at=NOW - timedelta(days=age_days),
                     impressions_30d=impressions, views_30d=views, manual_rank=rank)


def score(c, others=()):
    return score_candidates([c, *others], now=NOW, tau_days=45, smoothing=100)[c.id]


def test_mean_ctr_falls_back_when_no_impressions():
    assert mean_ctr([cand(1), cand(2)]) == 0.05


def test_mean_ctr_is_total_views_over_total_impressions():
    assert mean_ctr([cand(1, impressions=100, views=10), cand(2, impressions=300, views=10)]) == 0.05


def test_same_input_same_score():
    a, b = cand(1, quality=70, age_days=3), cand(1, quality=70, age_days=3)
    assert score(a) == score(b)


def test_quality_raises_score():
    assert score(cand(1, quality=90)) > score(cand(1, quality=10))


def test_fresh_beats_old_with_equal_quality():
    assert score(cand(1, age_days=0)) > score(cand(1, age_days=90))


def test_freshness_never_reaches_zero():
    fresh = score(cand(1, age_days=0, quality=0))
    ancient = score(cand(1, age_days=3650, quality=0))
    assert ancient > 0
    assert ancient < fresh


def test_smoothed_ctr_has_no_cliff():
    """Объект с 99 и со 101 показом при среднем CTR получает почти один балл."""
    peers = [cand(9, impressions=10_000, views=500)]  # средний CTR 5%
    before = score(cand(1, impressions=99, views=5), peers)
    after = score(cand(1, impressions=101, views=5), peers)
    assert abs(before - after) < 0.005


def test_better_ctr_scores_higher_once_evidence_accumulates():
    peers = [cand(9, impressions=10_000, views=500)]
    good = score(cand(1, impressions=1000, views=150), peers)   # 15%
    bad = score(cand(1, impressions=1000, views=10), peers)     # 1%
    avg = score(cand(1, impressions=1000, views=50), peers)     # 5%
    assert bad < avg < good


def test_performance_is_capped_at_twice_the_mean():
    # Средний CTR считается по всем кандидатам, включая проверяемого, поэтому
    # соседи должны быть тяжёлыми, чтобы задавать средний (~5%).
    peers = [cand(9, impressions=1_000_000, views=50_000)]
    high = score(cand(1, impressions=10_000, views=3000), peers)     # 30%: ratio > 2
    higher = score(cand(1, impressions=10_000, views=5000), peers)   # 50%: тоже > 2
    assert high == higher


def test_manual_rank_is_a_bounded_bonus():
    plain = score(cand(1))
    first = score(cand(1, rank=1))
    fourth = score(cand(1, rank=4))
    assert first - plain == pytest.approx(0.2)    # 20 баллов / 100
    assert fourth - plain == pytest.approx(0.1)   # 20 / sqrt(4) / 100
    # Первое ручное место не перебивает отличное описание против пустого.
    assert score(cand(1, quality=100)) > score(cand(1, quality=40, rank=1))


def test_invalid_manual_rank_gives_no_bonus():
    assert score(cand(1, rank=0)) == score(cand(1))
    assert score(cand(1, rank=-3)) == score(cand(1))
