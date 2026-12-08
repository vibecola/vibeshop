"""Раскладка товарной ленты по компаниям, версия products_v3.

Лента идёт тремя частями, и всё детерминировано от сида (feed_id):

1. **Компании с приоритетом** (`companies.priority_rank`), по возрастанию ранга —
   по одному товару каждой.
2. **Компании без приоритета** — тоже по одному товару. В категории и комнате
   они идут по близости к разделу (`CatalogProduct.tier`: категория самого
   раздела раньше подкатегорий, в комнате — категории в её ручном порядке
   `room_categories.sort_order`), равные между собой — в случайном порядке
   сессии. В «Рекомендуем» близости нет, и порядок компаний просто
   перемешан сидом: у разных людей наверху разные компании.
3. **Хвост** — круги по всем компаниям в том же порядке: компания с
   приоритетом за круг даёт два товара, без приоритета — один. Кончившаяся
   компания из кругов выпадает, лента кончается вместе с товарами раздела.

Товар компании в частях 1–2 — выбранный ею самой (`is_featured`, миграция
217), а если в разделе таких нет — случайный, причём из самого близкого к
разделу уровня её товаров: в комнате «Кухня» поставщик и кухонь, и
смесителей открывается кухней. В хвосте товары компании идут по баллу
(product_ranking), перемешанному окнами по `window`: порядок качества
сохраняется, а соседние места у разных людей разные.

Балл больше не решает порядок между компаниями — его решают приоритет, близость
и круги. Поэтому ни уценки повторов, ни слотов исследования, ни ограничения
«не больше двух подряд» здесь нет: подряд два товара одной компании дают только
её два места в круге (или компания, оставшаяся последней).

Все вызовы генератора идут в порядке, зафиксированном сортировкой по id, —
иначе раскладка зависела бы от порядка строк каталога, и пересборка
потерянного снимка не совпала бы с исходной.
"""
from __future__ import annotations

import random
from collections import deque
from collections.abc import Mapping, Sequence
from typing import Protocol

# Сколько товаров за круг хвоста даёт компания с приоритетом и без.
PRIORITY_PER_ROUND = 2
REGULAR_PER_ROUND = 1


class LayoutProduct(Protocol):
    id: int
    company_id: int
    manual_rank: int | None
    is_featured: bool
    tier: tuple[int, ...]


def _has_priority(product: LayoutProduct) -> bool:
    return product.manual_rank is not None and product.manual_rank > 0


def _windowed(ids: list[int], window: int, rng: random.Random) -> list[int]:
    if window <= 1:
        return ids
    out: list[int] = []
    for start in range(0, len(ids), window):
        chunk = ids[start:start + window]
        rng.shuffle(chunk)
        out.extend(chunk)
    return out


def layout_by_companies(
    candidates: Sequence[LayoutProduct],
    scores: Mapping[int, float],
    seed: str,
    *,
    window: int,
    priority_per_round: int = PRIORITY_PER_ROUND,
    regular_per_round: int = REGULAR_PER_ROUND,
) -> list[int]:
    if not candidates:
        return []
    rng = random.Random(seed)

    by_company: dict[int, list[LayoutProduct]] = {}
    for p in sorted(candidates, key=lambda p: p.id):
        by_company.setdefault(p.company_id, []).append(p)
    company_ids = sorted(by_company)

    # Ранг приоритета — свойство компании, у всех её строк каталога он один.
    rank = {cid: by_company[cid][0].manual_rank for cid in company_ids}
    best_tier = {cid: min(p.tier for p in by_company[cid]) for cid in company_ids}

    # Товар первого показа: выбранный компанией, иначе случайный из самого
    # близкого к разделу уровня. Один вызов генератора на компанию, в порядке id.
    showcase: dict[int, int] = {}
    for cid in company_ids:
        products = by_company[cid]
        featured = [p for p in products if p.is_featured]
        pick_from = featured or [p for p in products if p.tier == best_tier[cid]]
        showcase[cid] = rng.choice(pick_from).id

    # Случайный ключ компании — для равных по близости (и для всех в «Рекомендуем»).
    tiebreak = {cid: rng.random() for cid in company_ids}

    priority = sorted(
        (cid for cid in company_ids if _has_priority(by_company[cid][0])),
        key=lambda cid: (rank[cid], cid),
    )
    regular = sorted(
        (cid for cid in company_ids if not _has_priority(by_company[cid][0])),
        key=lambda cid: (best_tier[cid], tiebreak[cid], cid),
    )
    order = priority + regular

    # Хвост компании — её товары по баллу, перемешанные окнами; товар первого
    # показа в хвост не возвращается. Генератор зовётся в порядке id компаний.
    queues: dict[int, deque[int]] = {}
    for cid in company_ids:
        ranked = sorted(
            (p.id for p in by_company[cid] if p.id != showcase[cid]),
            key=lambda pid: (-scores.get(pid, 0.0), -pid),
        )
        queues[cid] = deque(_windowed(ranked, window, rng))

    result = [showcase[cid] for cid in order]
    per_round = {
        cid: priority_per_round if _has_priority(by_company[cid][0]) else regular_per_round
        for cid in order
    }
    active = [cid for cid in order if queues[cid]]
    while active:
        for cid in active:
            queue = queues[cid]
            for _ in range(per_round[cid]):
                if not queue:
                    break
                result.append(queue.popleft())
        active = [cid for cid in active if queues[cid]]
    return result
