"""Мозаика компаний в поиске товаров (docs/plans/2026-09-16-products-search-design.md).

Вход — компании выдачи, у каждой — её товары в порядке пресета Typesense,
пришедшие окнами: первое окно даёт сгруппированный запрос, следующие
дозапрашиваются через `fetch`, только когда до них дошла очередь. Выход —
первые `count` id в порядке выдачи. Порядок зависит только от товаров и
оценок, не от размера окон и не от `count`: меньший `count` — префикс
большего, поэтому страницу можно считать заново с начала.

Уровень схожести — старшие биты оценки Typesense (`score >> TIER_SHIFT`).
Младшие различают товары внутри одного смысла (позиция слова, вес поля) и
именно они давали сплошные серии одной компании; по ним уровни не делятся.
Уровни выдаются строго по порядку. Внутри уровня идут круги: в каждом
компания ставит `block` товаров, компания из списка приоритетов —
`priority_block`. Товары круга перемешиваются жребием от `seed`: у каждой
компании свои — в её порядке, но две подряд одной компании не встают, пока в
круге есть с кем чередовать. Блоки подряд («8 товаров одной компании») на
экране читались как та же монополия, только короче. Жребий детерминирован:
страница считается заново с начала, и `page=2` должна продолжать `page=1`.
Уровень открывает компания с лучшей оценкой (при равенстве — по priority_rank,
без ранга — после, затем по порядку групп).

Уровень — тройка (`Item.lead`, старшие биты оценки, `Item.unique`), аудит
2026-11-23: сначала товары из категорий, которые называет запрос («кухня» —
кухни, а не обои «для кухни»), внутри — по схожести, и в ней повторы названия
(варианты одной доски по размерам) после уникальных. Товары компании приходят
уже в этом порядке: lead — сортировкой Typesense (`_eval` в service), unique —
перестановкой первого окна в снимке.

Кандидаты берутся по компаниям, а не общим топом: в общем топе крупный
поставщик с чуть большей оценкой занимает тысячи мест подряд, и остальных
компаний в нём нет вовсе (так было с «обоями» на проде).
"""
from __future__ import annotations

import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

# Проверено на выдаче прода 2026-09-16 (13 запросов): `score >> 32` идёт
# сплошными отрезками в порядке Typesense, 1–4 уровня на запрос. Кортеж
# «слова, опечатки, вес поля» — нет: вес поля в сортировке не участвует.
TIER_SHIFT = 32

# Больше любого priority_rank: компании без ранга идут после ранжированных.
_NO_RANK = 2**31


@dataclass(slots=True)
class Item:
    id: str
    # text_match_info.score — целое, Typesense отдаёт его строкой.
    score: int
    # 1 — товар из категории, которую называет запрос (или её потомка).
    lead: int = 0
    # 0 — повтор названия, уже встреченного у компании в первом окне.
    unique: int = 1


@dataclass(slots=True)
class Company:
    id: int | None
    # Сколько товаров компании нашлось всего (found группы).
    total: int
    priority_rank: int | None
    # Уже полученные товары в порядке Typesense; fetch дописывает следующее окно.
    items: list[Item] = field(default_factory=list)


Fetch = Callable[[list[Company]], Awaitable[None]]


def _tier(item: Item) -> tuple[int, int, int]:
    return item.lead, item.score >> TIER_SHIFT, item.unique


def _pick(rng: random.Random, left: dict[int, int], prev: int | None, leader: int | None) -> int:
    """Чья очередь в круге: случайно, пропорционально остатку, но не prev подряд.

    Кандидат годится, если после него остаток ещё раскладывается без двух
    товаров одной компании рядом: на L мест компания, только что стоявшая,
    занимает не больше L // 2, остальные — не больше (L + 1) // 2. Годных нет
    (одна компания остаётся в круге одна) — повтор неизбежен.
    """
    # Лучший товар уровня встаёт первым, даже ценой одной пары соседей в круге.
    if leader is not None and leader != prev:
        return leader
    rest = sum(left.values()) - 1

    def fits(x: int) -> bool:
        return all(
            (n - 1 if c == x else n) <= (rest // 2 if c == x else (rest + 1) // 2)
            for c, n in left.items()
        )

    ok = [c for c in left if c != prev and fits(c)] or [c for c in left if c != prev] or list(left)
    return rng.choices(ok, weights=[left[c] for c in ok])[0]


async def arrange(
    companies: list[Company],
    *,
    count: int,
    fetch: Fetch,
    seed: str = "",
    block: int = 2,
    priority_block: int = 4,
) -> list[str]:
    pos = [0] * len(companies)
    out: list[str] = []
    seen: set[str] = set()
    rng = random.Random(seed)
    prev: int | None = None

    def has_more(i: int) -> bool:
        return pos[i] < companies[i].total

    async def ensure(indexes: list[int]) -> None:
        """Дозапросить окно тем, у кого полученные товары кончились, а найденные — нет."""
        need = [i for i in indexes if has_more(i) and pos[i] >= len(companies[i].items)]
        if not need:
            return
        await fetch([companies[i] for i in need])
        for i in need:
            if pos[i] >= len(companies[i].items):
                # Окно пришло пустым: индекс похудел после подсчёта. Компания
                # на этом кончается, иначе цикл просил бы окно бесконечно.
                companies[i].total = pos[i]

    async def next_tier(i: int) -> tuple[int, int, int] | None:
        await ensure([i])
        return _tier(companies[i].items[pos[i]]) if has_more(i) else None

    while len(out) < count:
        active = [i for i in range(len(companies)) if has_more(i)]
        await ensure(active)
        active = [i for i in active if has_more(i)]
        if not active:
            break

        tier = max(_tier(companies[i].items[pos[i]]) for i in active)

        def order_key(i: int) -> tuple[int, int, int]:
            rank = companies[i].priority_rank
            # Товары компании идут по убыванию оценки, значит следующий — лучший.
            return (-companies[i].items[pos[i]].score, _NO_RANK if rank is None else rank, i)

        members = sorted((i for i in active if _tier(companies[i].items[pos[i]]) == tier), key=order_key)
        # Уровень открывает лучший товар — компания-лидер; дальше жребий.
        leader: int | None = members[0]

        while members and len(out) < count:
            # Круг собирается целиком, независимо от count: иначе меньший count
            # дал бы другой круг, и страница перестала бы быть префиксом.
            share: dict[int, list[Item]] = {}
            still = []
            for i in members:
                size = block if companies[i].priority_rank is None else priority_block
                taken: list[Item] = []
                while len(taken) < size and await next_tier(i) == tier:
                    item = companies[i].items[pos[i]]
                    pos[i] += 1
                    if item.id in seen:
                        # Индекс поменялся между окнами, и товар съехал в
                        # следующее. Второй раз не показываем.
                        continue
                    seen.add(item.id)
                    taken.append(item)
                if taken:
                    share[i] = taken
                if await next_tier(i) == tier:
                    still.append(i)
            members = still

            # Доли круга перемешиваются: каждая компания ставит свои товары в
            # своём порядке, но не подряд, пока есть с кем чередовать.
            left = {i: len(items) for i, items in share.items()}
            while left:
                i = _pick(rng, left, prev, leader)
                leader = None
                items = share[i]
                out.append(items[len(items) - left[i]].id)
                left[i] -= 1
                if not left[i]:
                    del left[i]
                prev = i

    return out[:count]
