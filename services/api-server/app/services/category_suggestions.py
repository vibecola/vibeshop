"""Подсказка полки по названию товара.

Папку поставщика сопоставили с разделом («Декор»), а не с полкой: товары лежат в
узле, и компании нужно разложить их по листьям. Здесь чистая арифметика без
базы: знание о ветке строится из пар «лист, название товара», подсказка
считается по нему. Загрузка данных и кэш — `services/category_placement.py`.

Молчание дешевле уверенной ошибки: разложенное по неверной подсказке никто не
перепроверит. Поэтому подсказка есть, только когда лучший лист набрал
`MIN_SCORE` и в `MIN_MARGIN` раз обошёл второй. Значения выставлены замером
`scripts/measure_category_suggestions.py` на ветках «Декор», «Освещение», «Ремонт»
(2026-09-14) по сценарию «компания уже разложила часть своих товаров»: точность
97,2% / 96,6% / 99,2%, покрытие 91% / 52% / 40%. Когда своих разложенных нет, а
лист держит одна чужая компания, подсказка чаще молчит (перекрёстный замер:
точность 91%, покрытие 29%) — это блок «Без подсказки», а не ошибка.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

MIN_SCORE = 0.1
MIN_MARGIN = 1.5
# Имя листа весит как три товара: пустой лист узнаётся хотя бы по имени.
LEAF_NAME_WEIGHT = 3
# «фигур» и «фигурк» — одно слово, если общее начало не короче пяти букв.
PREFIX_MIN = 5

_WORD = re.compile(r"[а-я]+")
_STOP = frozenset({"для", "набор", "из", "под", "без", "при", "или", "над", "шт", "см", "мм"})
_ENDINGS = tuple(
    sorted(
        "а я ы и е у ю о ой ый ий ая ое ые ие ов ев ей ами ями ах ях ом ем ую юю ого его ому ему".split(),
        key=len,
        reverse=True,
    )
)


def _stem(word: str) -> str:
    for ending in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


def stem_words(text: str) -> dict[str, str]:
    """Основа → слово текста, от которого она взята (первое встреченное)."""
    out: dict[str, str] = {}
    for word in _WORD.findall(text.lower().replace("ё", "е")):
        if len(word) < 3 or word in _STOP:
            continue
        stem = _stem(word)
        if stem not in _STOP:
            out.setdefault(stem, word)
    return out


@dataclass(frozen=True)
class BranchKnowledge:
    """Что известно о листьях одной ветки.

    `size` — товаров в листе с весом имени, `df` — у скольких товаров листа есть
    основа, `leaves_with` — в скольких листьях основа встречается вообще.
    """

    size: dict[int, int]
    df: dict[int, dict[str, int]]
    leaves_with: dict[str, int]

    def to_json(self) -> dict:
        return {
            "size": {str(leaf): count for leaf, count in self.size.items()},
            "df": {str(leaf): counts for leaf, counts in self.df.items()},
            "leaves_with": self.leaves_with,
        }

    @classmethod
    def from_json(cls, data: dict) -> BranchKnowledge:
        return cls(
            size={int(leaf): int(count) for leaf, count in data["size"].items()},
            df={
                int(leaf): {stem: int(count) for stem, count in counts.items()}
                for leaf, counts in data["df"].items()
            },
            leaves_with={stem: int(count) for stem, count in data["leaves_with"].items()},
        )


def build_knowledge(leaves: dict[int, str], items: list[tuple[int, str]]) -> BranchKnowledge:
    """`leaves` — id листа → его имя; `items` — (id листа, название товара)."""
    df: dict[int, Counter] = {leaf: Counter() for leaf in leaves}
    size: Counter = Counter()
    for leaf, name in items:
        if leaf not in df:
            continue
        size[leaf] += 1
        for stem in stem_words(name):
            df[leaf][stem] += 1
    for leaf, name in leaves.items():
        size[leaf] += LEAF_NAME_WEIGHT
        for stem in stem_words(name):
            df[leaf][stem] += LEAF_NAME_WEIGHT
    leaves_with = Counter(stem for counts in df.values() for stem in counts)
    return BranchKnowledge(
        size=dict(size),
        df={leaf: dict(counts) for leaf, counts in df.items()},
        leaves_with=dict(leaves_with),
    )


@dataclass(frozen=True)
class Suggestion:
    category_id: int
    score: float
    matched: tuple[str, ...]


def _decide(scores: dict[int, float], matched: dict[int, list[str]]) -> Suggestion | None:
    if not scores:
        return None
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    leaf, score = ranked[0]
    if score < MIN_SCORE:
        return None
    if len(ranked) > 1 and score < MIN_MARGIN * ranked[1][1]:
        return None
    return Suggestion(category_id=leaf, score=round(score, 4), matched=tuple(matched[leaf]))


def suggest_all(knowledge: BranchKnowledge, names: list[str]) -> list[Suggestion | None]:
    vocab = knowledge.leaves_with
    by_prefix: dict[str, list[str]] = {}
    for stem in vocab:
        if len(stem) >= PREFIX_MIN:
            by_prefix.setdefault(stem[:PREFIX_MIN], []).append(stem)
    leaves_total = len(knowledge.df)

    results: list[Suggestion | None] = []
    for name in names:
        scores: dict[int, float] = {}
        matched: dict[int, list[str]] = {}
        for stem, word in stem_words(name).items():
            candidates = {stem} if stem in vocab else set()
            if len(stem) >= PREFIX_MIN:
                for other in by_prefix.get(stem[:PREFIX_MIN], ()):
                    if other.startswith(stem) or stem.startswith(other):
                        candidates.add(other)
            best: dict[int, float] = {}
            for other in candidates:
                specificity = math.log(1 + leaves_total / vocab[other])
                for leaf, counts in knowledge.df.items():
                    count = counts.get(other)
                    if count:
                        value = count / knowledge.size[leaf] * specificity
                        if value > best.get(leaf, 0.0):
                            best[leaf] = value
            for leaf, value in best.items():
                scores[leaf] = scores.get(leaf, 0.0) + value
                matched.setdefault(leaf, []).append(word)
        results.append(_decide(scores, matched))
    return results


def suggest(knowledge: BranchKnowledge, name: str) -> Suggestion | None:
    return suggest_all(knowledge, [name])[0]
