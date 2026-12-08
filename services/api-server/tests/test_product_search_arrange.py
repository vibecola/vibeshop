"""arrange: мозаика компаний внутри уровней схожести поиска товаров.

Товары компании приходят окнами (как из Typesense: сгруппированный запрос даёт
первое окно, следующие дозапрашиваются), поэтому тесты гоняют и маленькие окна —
порядок от размера окна зависеть не должен.
"""
from itertools import groupby

import pytest

from app.services.product_search.arrange import Company, Item, arrange

pytestmark = pytest.mark.asyncio

TIER_HIGH = 5 << 32
TIER_LOW = 4 << 32


class Source:
    """Все товары в порядке Typesense; компании видят их окнами размера window."""

    def __init__(self, spec: list[tuple[int | None, int, int | None]], window: int = 99):
        # spec: (company_id, score, priority_rank) в порядке Typesense
        self.window = window
        self.all: dict[int | None, list[Item]] = {}
        self.rank: dict[int | None, int | None] = {}
        for i, (c, s, p) in enumerate(spec):
            self.all.setdefault(c, []).append(Item(id=str(i), score=s))
            self.rank[c] = p
        self.fetches: list[list[int | None]] = []

    def companies(self) -> list[Company]:
        # Группы — в порядке лучшего товара, как отдаёт group_by.
        return [
            Company(id=c, total=len(items), priority_rank=self.rank[c], items=items[:self.window])
            for c, items in self.all.items()
        ]

    async def fetch(self, companies: list[Company]) -> None:
        self.fetches.append([c.id for c in companies])
        for c in companies:
            have = len(c.items)
            c.items.extend(self.all[c.id][have:have + self.window])


async def _arrange(spec, count=10_000, window=99, **kw):
    src = Source(spec, window)
    ids = await arrange(src.companies(), count=count, fetch=src.fetch, **kw)
    return ids, src


def _runs(ids: list[str], spec) -> list[tuple[int | None, int]]:
    return [(k, len(list(g))) for k, g in groupby(ids, key=lambda i: spec[int(i)][0])]


def _companies(ids: list[str], spec) -> list[int | None]:
    return [spec[int(i)][0] for i in ids]


def _no_neighbours(seq: list) -> bool:
    return all(a != b for a, b in zip(seq, seq[1:]))


@pytest.fixture(params=[99, 1, 3, 7])
def window(request):
    return request.param


async def test_one_dominant_company_alternates_while_there_is_someone_to_alternate_with(window):
    spec = [(1, TIER_HIGH, None)] * 12 + [(2, TIER_HIGH, None)] * 3
    ids, _ = await _arrange(spec, window=window)
    # Первый круг — по 3 от каждой, вперемешку; компания 2 кончилась — дальше
    # только компания 1, чередовать не с кем.
    assert _no_neighbours(_companies(ids, spec)[:6])
    assert _companies(ids, spec)[6:] == [1] * 9


async def test_each_round_gives_a_company_its_share(window):
    spec = [(1, TIER_HIGH, 3)] * 20 + [(2, TIER_HIGH, None)] * 20
    ids, _ = await _arrange(spec, window=window)
    seq = _companies(ids, spec)
    # Приоритетной — 4 за круг, обычной — 2 (2026-11-23, было 3).
    for r in range(5):
        chunk = seq[r * 6:(r + 1) * 6]
        assert chunk.count(1) == 4 and chunk.count(2) == 2
    # Пока обе в круге — не больше трёх подряд: на 4 из 6 мест в круге и стык
    # кругов два подряд неизбежны; хвост компании 2 — одна она.
    assert max(n for _, n in _runs(ids[:30], spec)) <= 3
    assert seq[30:] == [2] * 10


async def test_block_sizes_are_configurable():
    spec = [(1, TIER_HIGH, 3)] * 4 + [(2, TIER_HIGH, None)] * 4
    ids, _ = await _arrange(spec, block=1, priority_block=2)
    seq = _companies(ids, spec)
    assert seq[:3].count(1) == 2 and seq[3:6].count(1) == 2


async def test_company_never_stands_twice_in_a_row_while_rounds_allow_it(window):
    spec = [(c, TIER_HIGH, 5 if c == 1 else None) for c in (1, 2, 3, 4) for _ in range(30)]
    for seed in ("обои", "стул", "двери", ""):
        ids, _ = await _arrange(spec, window=window, seed=seed)
        assert _no_neighbours(_companies(ids, spec))


async def test_order_is_deterministic_for_a_seed_and_differs_between_seeds():
    spec = [(c, TIER_HIGH, None) for c in range(1, 6) for _ in range(12)]
    a, _ = await _arrange(spec, seed="обои")
    b, _ = await _arrange(spec, seed="обои")
    c, _ = await _arrange(spec, seed="стул")
    assert a == b
    assert a != c


async def test_result_is_a_permutation_of_all_products(window):
    spec = sorted(
        [(i % 7 or None, TIER_HIGH if i % 3 else TIER_LOW, 2 if i % 7 == 3 else None) for i in range(137)],
        key=lambda s: -s[1],
    )
    ids, _ = await _arrange(spec, window=window)
    assert sorted(ids, key=int) == [str(i) for i in range(137)]


async def test_tiers_are_emitted_strictly_in_order(window):
    spec = ([(1, TIER_HIGH, None)] * 3 + [(2, TIER_HIGH, None)] * 2
            + [(1, TIER_LOW, None)] * 3 + [(2, TIER_LOW, None)] * 3)
    ids, _ = await _arrange(spec, window=window)
    tiers = [spec[int(i)][1] >> 32 for i in ids]
    assert tiers == sorted(tiers, reverse=True)
    assert sorted(ids[:5], key=int) == ["0", "1", "2", "3", "4"]


async def test_small_company_of_a_lower_tier_waits_for_the_big_one(window):
    # Решающий случай с прода: у крупной компании сотни точных совпадений,
    # у мелкой — только менее точные. Мелкая ждёт, пока кончится уровень выше.
    spec = [(1, TIER_HIGH, None)] * 12 + [(2, TIER_HIGH, None)] * 2 + [(3, TIER_LOW, None)] * 4
    ids, _ = await _arrange(spec, window=window)
    assert _companies(ids, spec)[-4:] == [3] * 4
    assert 3 not in _companies(ids, spec)[:14]


async def test_companies_far_down_the_typesense_order_still_get_their_turn():
    # «обои» на проде: у компании 1 тысячи товаров с чуть большей оценкой, и в
    # общем топе Typesense остальных просто нет. Группы дают их сразу.
    spec = [(1, TIER_HIGH + 9, None)] * 3000 + [(2, TIER_HIGH + 1, None)] * 5 + [(3, TIER_HIGH, None)] * 5
    ids, _ = await _arrange(spec, count=20)
    seq = _companies(ids, spec)
    assert seq[0] == 1
    assert seq.count(2) == 5 and seq.count(3) == 5


async def test_low_bits_of_the_score_do_not_split_a_tier():
    spec = [(1, TIER_HIGH + 900, None)] * 10 + [(2, TIER_HIGH + 5, None)] * 10
    ids, _ = await _arrange(spec)
    assert _no_neighbours(_companies(ids, spec))


async def test_company_order_follows_best_score_within_tier():
    # Уровень открывает лучший товар, даже против приоритета.
    spec = [(2, TIER_HIGH + 20, None)] * 6 + [(1, TIER_HIGH + 10, 1)] * 6
    for seed in ("a", "b", "c"):
        ids, _ = await _arrange(spec, seed=seed)
        assert ids[0] == "0"


async def test_equal_best_score_is_broken_by_priority_rank():
    spec = [(1, TIER_HIGH, None)] * 3 + [(2, TIER_HIGH, 9)] * 3 + [(3, TIER_HIGH, 2)] * 3
    for seed in ("a", "b", "c"):
        ids, _ = await _arrange(spec, seed=seed)
        assert _companies(ids, spec)[0] == 3


async def test_equal_best_score_without_rank_keeps_group_order():
    spec = [(5, TIER_HIGH, None)] * 2 + [(4, TIER_HIGH, None)] * 2 + [(6, TIER_HIGH, None)] * 2
    for seed in ("a", "b", "c"):
        ids, _ = await _arrange(spec, seed=seed)
        assert _companies(ids, spec)[0] == 5


async def test_order_does_not_depend_on_window(window):
    spec = [(c, TIER_HIGH + c, 2 if c == 3 else None) for c in (1, 2, 3, 4) for _ in range(25)]
    ref, _ = await _arrange(spec, window=99, seed="q")
    ids, _ = await _arrange(spec, window=window, seed="q")
    assert ids == ref


async def test_products_keep_typesense_order_within_company(window):
    spec = [(1, TIER_HIGH, None)] * 7 + [(2, TIER_HIGH, None)] * 7
    ids, _ = await _arrange(spec, window=window)
    own = [i for i in ids if int(i) < 7]
    assert own == sorted(own, key=int)


async def test_count_stops_early_and_is_a_prefix_of_the_full_order(window):
    spec = [(i % 4, TIER_HIGH, None) for i in range(60)]
    full, _ = await _arrange(spec, window=window, seed="q")
    for count in (1, 7, 20, 33):
        part, _ = await _arrange(spec, count=count, window=window, seed="q")
        assert part == full[:count]


async def test_windows_are_fetched_only_when_needed():
    spec = [(1, TIER_HIGH, None)] * 30 + [(2, TIER_HIGH, None)] * 30
    # Круги по 2: четыре круга — 16 товаров, по 8 каждой. Пятый доедает окно
    # в 10 и заглядывает за него — узнать, продолжается ли уровень.
    _, src = await _arrange(spec, count=16, window=10)
    assert src.fetches == []
    _, src = await _arrange(spec, count=17, window=10)
    assert src.fetches == [[1], [2]]


async def test_short_window_ends_the_company_instead_of_looping():
    # Индекс похудел между запросами: total обещает больше, чем отдаётся.
    src = Source([(1, TIER_HIGH, None)] * 3, window=2)
    companies = src.companies()
    companies[0].total = 10
    ids = await arrange(companies, count=100, fetch=src.fetch)
    assert ids == ["0", "1", "2"]


async def test_duplicate_ids_across_windows_are_served_once():
    src = Source([(1, TIER_HIGH, None)] * 4, window=2)
    companies = src.companies()

    async def overlapping(cs):
        for c in cs:
            c.items.extend([Item(id="1", score=TIER_HIGH), Item(id="2", score=TIER_HIGH)])

    ids = await arrange(companies, count=100, fetch=overlapping)
    assert sorted(ids) == ["0", "1", "2"]


async def test_empty_input():
    assert await arrange([], count=10, fetch=Source([]).fetch) == []
