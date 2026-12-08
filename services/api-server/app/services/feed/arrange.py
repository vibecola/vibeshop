"""Раскладка ленты из баллов. Всё детерминировано от сида.

1. Кандидаты делятся на «тёплых» (показов за окно не меньше порога) и
   «холодных».
2. И тёплые, и холодные идут по одному и тому же баллу и перемешиваются
   окнами по `window`: внутри окна порядок случайный, между окнами порядок
   баллов сохраняется. У разных людей объект двигается в пределах окна, а не
   на сотни мест. Раньше холодных сортировали только по заполненности — на
   свежем деплое, где заполненность у всех нулевая, порядок оказывался
   случайным, а после первого пересчёта — единым для всех: у холодного
   объекта слагаемое реакции ровно 0.5 (сглаженный CTR равен среднему при
   нуле показов), сортировка по одной заполненности выбрасывала свежесть и
   сид, то есть персонализации в холодной фазе не было вовсе.
3. Слияние: каждая `explore_every`-я позиция берётся из холодного пула, пока он
   не кончился; когда кончились тёплые — хвост из оставшихся холодных.
   Исследование делается слотами, а не бонусом к баллу: бонус исчезает, и
   объект проваливается, слот просто перестаёт выдаваться.
4. Не больше `max_same_author_run` подряд одного `author_key`: жадный выбор
   лучшего по баллу кандидата, чей остаток ещё раскладывается. Обмен с
   ближайшим чужим справа капа не держит — серию в хвосте разбивать нечем, и
   на переборе выполнимых входов это ломалось в 7% случаев. Кап — best effort:
   когда доля одного автора слишком велика, серия остаётся.

С `random_order=True` шаги 1–3 заменяются одним перемешиванием всего набора
от сида, шаг 4 остаётся. Источник включает это для табов, где объектов мало
и порядок по баллу у всех выходит одинаковым.

`random.Random(seed)` со строкой сидируется детерминированно (SHA-512 байтов
строки), в отличие от hash(): порядок воспроизводим между процессами.
"""
from __future__ import annotations

import random
from collections import Counter
from collections.abc import Mapping, Sequence

from app.services.feed.ranking import RankableCandidate


def _windowed_shuffle(ids: list[int], window: int, rng: random.Random) -> list[int]:
    if window <= 1:
        return list(ids)
    out: list[int] = []
    for start in range(0, len(ids), window):
        chunk = ids[start:start + window]
        rng.shuffle(chunk)
        out.extend(chunk)
    return out


def _merge(warm: list[int], cold: list[int], every: int) -> list[int]:
    result: list[int] = []
    w = c = 0
    while w < len(warm) or c < len(cold):
        take_cold = c < len(cold) and (every > 0 and (len(result) + 1) % every == 0 or w >= len(warm))
        if take_cold:
            result.append(cold[c])
            c += 1
        else:
            result.append(warm[w])
            w += 1
    return result


def _arrangeable(counts: Mapping[str, int], total: int, max_run: int, forbidden: str | None) -> bool:
    """Раскладывается ли остаток без серий длиннее max_run.

    Автору с count работами нужно не меньше ceil(count/max_run) блоков, а между
    блоками обязателен чужой объект: значит count <= max_run * (чужих + 1).
    Если автор запрещён прямо сейчас (его серия уже упёрлась в кап), чужой нужен
    и перед его первым блоком — отсюда множитель без +1.
    """
    for author, count in counts.items():
        if count <= 0:
            continue
        room = total - count
        limit = max_run * room if author == forbidden else max_run * (room + 1)
        if count > limit:
            return False
    return True


def _limit_author_runs(ids: Sequence[int], author_of: Mapping[int, str], max_run: int) -> list[int]:
    """Не больше max_run подряд объектов одного автора.

    Жадно берём первого подходящего кандидата в уже сложенном порядке (ids),
    чей автор сейчас разрешён И чей остаток ещё раскладывается (_arrangeable) —
    не «лучшего по баллу»: после слияния тёплых и холодных слотами порядок ids
    уже не является порядком баллов. Проверка остатка обязательна:
    без неё разделитель расходуется раньше, чем нужен, и хвост одного автора
    уже нечем разбить — на переборе всех входов до девяти объектов это давало
    серии из трёх и четырёх там, где корректная раскладка существовала.

    Порядок по баллу страдает ровно там, где иначе сломался бы кап: на входе,
    который капу уже удовлетворяет, функция возвращает его без изменений.

    Когда кап недостижим (у одного автора слишком большая доля — скажем, все
    работы в узком табе его), серия остаётся: это best effort, а не инвариант.
    """
    if max_run <= 0 or len(ids) <= max_run:
        return list(ids)
    remaining = list(ids)
    left = Counter(author_of[i] for i in remaining)
    out: list[int] = []
    last_author: str | None = None
    run = 0
    while remaining:
        blocked = last_author if run >= max_run else None
        pick = None
        for index, item in enumerate(remaining):
            author = author_of[item]
            if author == blocked:
                continue
            new_run = run + 1 if author == last_author else 1
            left[author] -= 1
            ok = _arrangeable(left, len(remaining) - 1, max_run,
                              author if new_run >= max_run else None)
            left[author] += 1
            if ok:
                pick = index
                break
        if pick is None:
            # Кап недостижим ни одним ходом — берём лучшего разрешённого, иначе лучшего вообще.
            pick = next((i for i, item in enumerate(remaining) if author_of[item] != blocked), 0)
        item = remaining.pop(pick)
        author = author_of[item]
        left[author] -= 1
        run = run + 1 if author == last_author else 1
        last_author = author
        out.append(item)
    return out


def arrange(
    candidates: Sequence[RankableCandidate],
    scores: Mapping[int, float],
    seed: str,
    *,
    explore_min_impressions: int,
    explore_every: int,
    window: int,
    max_same_author_run: int,
    random_order: bool = False,
) -> list[int]:
    if not candidates:
        return []
    rng = random.Random(seed)
    author_of = {c.id: c.author_key for c in candidates}
    if random_order:
        # Полностью случайный порядок сессии: баллы, окна и холодные слоты не
        # участвуют. На табе из пары десятков объектов окна по баллу давали
        # один и тот же порядок при каждом открытии. Сид тот же feed_id, так
        # что пересборка потерянного снимка по-прежнему совпадает побайтово;
        # вход сортируется по id, чтобы порядок не зависел от порядка строк БД.
        ids = sorted(c.id for c in candidates)
        rng.shuffle(ids)
        return _limit_author_runs(ids, author_of, max_same_author_run)
    # Случайный ключ на кандидата — один вызов rng на объект, порядок вызовов
    # фиксирован сортировкой по id, иначе результат зависел бы от порядка входа.
    tiebreak = {c.id: rng.random() for c in sorted(candidates, key=lambda c: c.id)}

    warm = [c for c in candidates if c.impressions_30d >= explore_min_impressions]
    cold = [c for c in candidates if c.impressions_30d < explore_min_impressions]

    warm_ids = [c.id for c in sorted(warm, key=lambda c: (-scores.get(c.id, 0.0), c.id))]
    warm_ids = _windowed_shuffle(warm_ids, window, rng)
    # Холодных сортируем по тому же баллу, что и тёплых, и так же перемешиваем.
    # Сортировка по одной заполненности выбрасывала свежесть и сид: на свежем
    # деплое, где заполненность у всех нулевая, порядок оказывался случайным, а
    # после первого пересчёта — единым для всех, то есть персонализации в
    # холодной фазе не было вовсе. У холодного объекта слагаемое реакции ровно
    # 0.5 (сглаженный CTR равен среднему при нуле показов), поэтому балл
    # сводится к заполненности, свежести и ручному бонусу.
    cold_ids = [c.id for c in sorted(cold, key=lambda c: (-scores.get(c.id, 0.0), tiebreak[c.id]))]
    cold_ids = _windowed_shuffle(cold_ids, window, rng)

    merged = _merge(warm_ids, cold_ids, explore_every)
    return _limit_author_runs(merged, author_of, max_same_author_run)
