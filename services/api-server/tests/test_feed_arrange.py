"""Раскладка: детерминизм от сида, без дублей, холодные слоты, лимит подряд по автору."""
from datetime import UTC, datetime, timedelta

from app.services.feed.arrange import arrange
from app.services.feed.ranking import Candidate

NOW = datetime(2026, 9, 10, tzinfo=UTC)
OPTS = dict(explore_min_impressions=100, explore_every=4, window=5, max_same_author_run=2)


def cand(id_, *, author="a", quality=50.0, impressions=1000):
    return Candidate(id=id_, author_key=author, quality_score=quality, created_at=NOW,
                     impressions_30d=impressions, views_30d=impressions // 20, manual_rank=None)


def warm(n, author="a"):
    # Баллы убывают с id, чтобы «по баллу» = «по id».
    cands = [cand(i, author=author) for i in range(1, n + 1)]
    scores = {c.id: 1.0 - c.id / 1000 for c in cands}
    return cands, scores


def test_same_seed_same_order():
    cands, scores = warm(40)
    assert arrange(cands, scores, "seed-1", **OPTS) == arrange(cands, scores, "seed-1", **OPTS)


def test_different_seed_different_order_but_same_set():
    cands, scores = warm(40)
    a = arrange(cands, scores, "seed-1", **OPTS)
    b = arrange(cands, scores, "seed-2", **OPTS)
    assert a != b
    assert sorted(a) == sorted(b) == list(range(1, 41))


def test_no_duplicates_and_nothing_lost():
    cands, scores = warm(30)
    cands += [cand(100 + i, impressions=0, quality=float(i)) for i in range(10)]
    scores.update({c.id: 0.1 for c in cands if c.id >= 100})
    result = arrange(cands, scores, "s", **OPTS)
    assert len(result) == len(set(result)) == 40


def test_shuffle_stays_inside_windows():
    cands, scores = warm(50)
    result = arrange(cands, scores, "s", **{**OPTS, "explore_min_impressions": 0, "max_same_author_run": 99})
    for start in range(0, 50, 5):
        assert sorted(result[start:start + 5]) == list(range(start + 1, start + 6))


def test_cold_items_take_every_fourth_slot():
    cands, scores = warm(30)
    cold = [cand(200 + i, impressions=5, quality=10.0 * i) for i in range(5)]
    scores.update({c.id: 0.0 for c in cold})
    result = arrange(cands + cold, scores, "s", **{**OPTS, "max_same_author_run": 99})
    cold_ids = {c.id for c in cold}
    cold_positions = [i for i, x in enumerate(result) if x in cold_ids]
    assert cold_positions == [3, 7, 11, 15, 19]


def test_cold_items_ordered_by_score_not_by_quality_alone():
    """Холодных упорядочивает балл: при равной заполненности свежий обгоняет старый."""
    cands, scores = warm(30)
    fresh = cand(200, impressions=5, quality=10.0)
    stale = Candidate(id=201, author_key="a", quality_score=10.0,
                      created_at=NOW - timedelta(days=400), impressions_30d=5,
                      views_30d=0, manual_rank=None)
    scores.update({200: 0.30, 201: 0.10})
    result = arrange([*cands, fresh, stale], scores, "s",
                     **{**OPTS, "window": 1, "max_same_author_run": 99})
    assert result.index(200) < result.index(201)


def test_cold_items_are_shuffled_by_the_seed():
    """Холодная фаза тоже персонализирована: разные сиды — разный порядок."""
    cands, scores = warm(4)
    cold = [cand(200 + i, impressions=0, quality=50.0) for i in range(12)]
    scores.update({c.id: 0.5 for c in cold})
    opts = {**OPTS, "max_same_author_run": 99}
    a = arrange([*cands, *cold], scores, "seed-1", **opts)
    b = arrange([*cands, *cold], scores, "seed-2", **opts)
    assert sorted(a) == sorted(b)
    assert a != b


def test_when_warm_runs_out_tail_is_cold():
    cands, scores = warm(2)
    cold = [cand(200 + i, impressions=0) for i in range(6)]
    scores.update({c.id: 0.0 for c in cold})
    result = arrange(cands + cold, scores, "s", **OPTS)
    assert len(result) == 8
    assert set(result[-5:]) <= {c.id for c in cold}


def test_all_cold_still_yields_everything():
    cold = [cand(300 + i, impressions=0, quality=float(i)) for i in range(7)]
    result = arrange(cold, {c.id: 0.0 for c in cold}, "s", **OPTS)
    assert sorted(result) == [300 + i for i in range(7)]


def test_no_more_than_two_in_a_row_from_one_author():
    cands = [cand(i, author="x") for i in range(1, 9)] + [cand(i, author="y") for i in range(9, 13)]
    scores = {c.id: 1.0 - c.id / 100 for c in cands}   # все x выше всех y
    result = arrange(cands, scores, "s", **{**OPTS, "window": 1})
    by_author = {c.id: c.author_key for c in cands}
    run = 1
    for prev, cur in zip(result, result[1:]):
        run = run + 1 if by_author[prev] == by_author[cur] else 1
        assert run <= 2, result


def test_author_cap_is_best_effort_when_only_one_author():
    cands, scores = warm(6, author="solo")
    assert sorted(arrange(cands, scores, "s", **OPTS)) == [1, 2, 3, 4, 5, 6]


def test_empty_input():
    assert arrange([], {}, "s", **OPTS) == []


def test_author_cap_holds_when_one_author_owns_the_tail():
    """Блок одного автора в хвосте: обмен «с ближайшим чужим справа» его не разбивал."""
    authors = "AAAABCCCC"
    cands = [cand(i, author=authors[i - 1]) for i in range(1, 10)]
    scores = {c.id: 1.0 - c.id / 100 for c in cands}
    result = arrange(cands, scores, "s", **{**OPTS, "window": 1})
    by_author = {c.id: c.author_key for c in cands}
    run = 1
    for prev, cur in zip(result, result[1:]):
        run = run + 1 if by_author[prev] == by_author[cur] else 1
        assert run <= 2, [by_author[x] for x in result]
    assert sorted(result) == list(range(1, 10))


def test_author_cap_leaves_valid_order_untouched():
    """Порядок по баллу обязан страдать только там, где иначе сломался бы кап."""
    authors = "AABBAABB"
    cands = [cand(i, author=authors[i - 1]) for i in range(1, 9)]
    scores = {c.id: 1.0 - c.id / 100 for c in cands}
    assert arrange(cands, scores, "s", **{**OPTS, "window": 1}) == list(range(1, 9))


def test_random_order_ignores_scores_and_windows():
    """Случайный режим: объект с худшим баллом может открыть ленту, окна не держат."""
    cands, scores = warm(20)
    opts = {**OPTS, "max_same_author_run": 99, "random_order": True}
    firsts = {arrange(cands, scores, f"seed-{i}", **opts)[0] for i in range(60)}
    assert any(first > 5 for first in firsts)
    assert len(firsts) > 5


def test_random_order_is_reproducible_by_seed_and_loses_nothing():
    cands, scores = warm(20)
    cands += [cand(100 + i, impressions=0) for i in range(5)]
    opts = {**OPTS, "random_order": True}
    a = arrange(cands, scores, "seed-1", **opts)
    assert a == arrange(list(reversed(cands)), scores, "seed-1", **opts)
    assert a != arrange(cands, scores, "seed-2", **opts)
    assert sorted(a) == sorted(c.id for c in cands)


def test_random_order_keeps_the_author_cap():
    cands = [cand(i, author="x" if i % 2 else "y") for i in range(1, 13)]
    by_author = {c.id: c.author_key for c in cands}
    for s in range(20):
        result = arrange(cands, {}, f"seed-{s}", **{**OPTS, "random_order": True})
        run = 1
        for prev, cur in zip(result, result[1:]):
            run = run + 1 if by_author[prev] == by_author[cur] else 1
            assert run <= 2, result


def test_author_cap_degrades_without_losing_anything():
    """Кап недостижим (все работы одного автора) — серия остаётся, объекты нет."""
    cands, scores = warm(6, author="solo")
    result = arrange(cands, scores, "s", **{**OPTS, "window": 1})
    assert sorted(result) == [1, 2, 3, 4, 5, 6]
