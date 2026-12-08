"""Раскладка products_v3: приоритетные компании, остальные по близости, круги 2:1."""
from collections import Counter
from dataclasses import dataclass

from app.services.feed.company_layout import layout_by_companies


@dataclass(frozen=True)
class P:
    id: int
    company_id: int
    manual_rank: int | None = None
    is_featured: bool = False
    tier: tuple[int, ...] = ()


def lay(products, scores=None, seed="1a08-aaa", window=1):
    scores = scores if scores is not None else {p.id: 0.5 for p in products}
    return layout_by_companies(products, scores, seed, window=window)


def companies_of(ids, products):
    company = {p.id: p.company_id for p in products}
    return [company[i] for i in ids]


def test_empty_scope_is_an_empty_feed():
    assert lay([]) == []


def test_every_product_appears_exactly_once():
    products = [P(i, i % 4, manual_rank=1 if i % 4 == 0 else None) for i in range(1, 60)]
    ids = lay(products)
    assert sorted(ids) == [p.id for p in products]


def test_priority_companies_open_the_feed_in_rank_order_one_product_each():
    products = [
        P(1, 10, manual_rank=2), P(2, 10, manual_rank=2),
        P(3, 20, manual_rank=1), P(4, 20, manual_rank=1),
        P(5, 30), P(6, 30),
    ]
    ids = lay(products)
    assert companies_of(ids[:3], products) == [20, 10, 30]


def test_featured_product_opens_its_company():
    products = [P(i, 10, manual_rank=1) for i in range(1, 20)] + [P(50, 10, manual_rank=1, is_featured=True)]
    for seed in ("a", "b", "c", "d"):
        assert lay(products, seed=seed)[0] == 50


def test_without_featured_the_opening_product_is_random_per_seed():
    products = [P(i, 10) for i in range(1, 40)]
    firsts = {lay(products, seed=f"s{n}")[0] for n in range(20)}
    assert len(firsts) > 1
    # Тот же сид — тот же порядок: пересборка снимка совпадает побайтово.
    assert lay(products, seed="x") == lay(list(reversed(products)), seed="x")


def test_non_priority_companies_go_by_closeness_to_the_category():
    products = [
        P(1, 10, tier=(0, 2)),
        P(2, 20, tier=(0, 0)), P(3, 20, tier=(0, 1)),
        P(4, 30, tier=(0, 1)),
    ]
    for seed in ("a", "b", "c"):
        ids = lay(products, seed=seed)
        assert companies_of(ids[:3], products) == [20, 30, 10]
        # Компания открывается товаром своего ближайшего уровня.
        assert ids[0] == 2


def test_room_rank_beats_depth():
    products = [P(1, 10, tier=(1, 0)), P(2, 20, tier=(0, 3))]
    assert companies_of(lay(products)[:2], products) == [20, 10]


def test_priority_wins_over_closeness():
    products = [P(1, 10, tier=(0, 0)), P(2, 20, manual_rank=1, tier=(0, 3))]
    assert companies_of(lay(products)[:2], products) == [20, 10]


def test_recommended_spreads_companies_differently_per_session():
    products = [P(i, i) for i in range(1, 30)]
    heads = {tuple(lay(products, seed=f"s{n}")[:5]) for n in range(10)}
    assert len(heads) > 1


def test_tail_rounds_give_priority_companies_two_products_and_others_one():
    products = ([P(i, 10, manual_rank=1) for i in range(1, 11)]
                + [P(i, 20) for i in range(11, 21)]
                + [P(i, 30) for i in range(21, 31)])
    ids = lay(products)
    head, tail = ids[:3], ids[3:]
    assert companies_of(head, products)[0] == 10
    # Первые круги хвоста: 10, 10, затем по одному у 20 и 30 (в их порядке из головы).
    others = companies_of(head, products)[1:]
    assert companies_of(tail[:8], products) == [10, 10, *others, 10, 10, *others]


def test_finished_companies_drop_out_of_the_rounds():
    products = [P(1, 10), P(2, 10), P(3, 20), P(4, 20), P(5, 20), P(6, 20)]
    ids = lay(products)
    tail = companies_of(ids[2:], products)
    assert Counter(tail) == {10: 1, 20: 3}
    assert tail[-2:] == [20, 20]


def test_tail_inside_a_company_follows_the_score():
    products = [P(i, 10) for i in range(1, 6)]
    scores = {1: 0.1, 2: 0.9, 3: 0.5, 4: 0.7, 5: 0.3}
    ids = lay(products, scores=scores, window=1)
    tail = ids[1:]
    assert tail == sorted(tail, key=lambda i: -scores[i])


def test_featured_outside_the_scope_falls_back_to_random():
    """Отмеченный товар не в разделе — его нет среди кандидатов, и компания
    открывается случайным товаром ближайшего уровня."""
    products = [P(1, 10, tier=(0, 0)), P(2, 10, tier=(0, 1))]
    assert lay(products)[0] == 1
