"""Настоящим ли словом нашёлся товар.

Typesense находит и отдаёт наравне с настоящими совпадениями три вида шума
(прод, 2026-09-21, «ванна» — 32 товара из 131):
- стеммер режет «ванна» до «ван», и ламинат «Ван Грей» совпадает словом
  целиком;
- префикс ищет по той же основе: «Ваниль», «Ванкувер»;
- латинский двойник того же начала: зеркало VANITY, керамогранит POLI по
  «полам».
У всех трёх слово в названии или категории начинается похоже на слово
запроса, но не как оно. Этим они и отличаются от синонима из словаря
(«стул» → «Кресла»): там слово чужое совсем.

Смотрим на поля документа, а не на подсветку Typesense: подсветка всех полей
поиска поднимала время Typesense с 27 до 300 мс на запрос, а поля name и
category_name в ответе почти бесплатны. На 1837 товарах 11 запросов прода
вердикт по полям совпал с вердиктом по подсветке всех четырёх полей поиска
(name, category_name, search_text, brand) без единого расхождения.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from transliterate import translit

_WORD = re.compile(r"\w+")
# Сколько первых букв (в латинице) делает слово «похожим на запрос». У мусора
# их три: «Ван»/«Ваниль»/VANITY — «van», POLI/POLA — «pol». Двух мало: по
# «стулу» в мусор уходили кресла STARMORE, ST283, «СТРУКТУРА» — они нашлись
# через синоним, а на «ст» начинается пол-каталога (прод, 2026-09-21).
_LOOKALIKE_LETTERS = 3


def query_words(q: str) -> list[str]:
    return _WORD.findall(q.casefold())


def has_real_word(texts: Iterable[str | None], words: list[str]) -> bool:
    """В каком-то из текстов есть слово, которое начинается как слово запроса.

    Сколько букв сравнивать: у слова запроса длиннее трёх букв — все, кроме
    последней, но не больше четырёх. Последняя буква короткого слова —
    окончание («окна»/«Окно», «полы»/«полов», «обои»/«обоев»), а четыре не
    дают «ванне» сойтись с «Ван» и «Ваниль». Слово до трёх букв — целиком:
    его ещё набирают, и «ван» честно находит «Ван Грей».
    """
    return any(_same_start(token, word) for token in _tokens(texts) for word in words)


def is_junk(texts: Iterable[str | None], words: list[str]) -> bool:
    """Нашёлся обрубком основы, префиксом по нему или латинским двойником.

    Настоящего слова нет, зато есть похожее — начинается в латинице с тех же
    букв, что слово запроса. Нет ни того ни другого — совпадение пришло через
    синоним или поле, которого здесь не видно (атрибуты, бренд): судить нечем,
    это не шум.
    """
    tokens = list(_tokens(texts))
    if any(_same_start(token, word) for token in tokens for word in words):
        return False
    starts = {_latin_start(word) for word in words}
    return any(_latin_start(token) in starts for token in tokens)


def _tokens(texts: Iterable[str | None]) -> Iterable[str]:
    for text in texts:
        if text:
            yield from _WORD.findall(text.casefold())


def _same_start(token: str, word: str) -> bool:
    n = len(word) if len(word) <= 3 else min(4, len(word) - 1)
    return n > 0 and token[:n] == word[:n]


def _latin_start(word: str) -> str:
    # Хватает первых букв: транслит целого слова здесь только тратил бы время.
    head = word[:_LOOKALIKE_LETTERS]
    try:
        head = translit(head, "ru", reversed=True)
    except Exception:  # noqa: BLE001 — не кириллица: берём как есть
        pass
    return head.casefold()[:_LOOKALIKE_LETTERS]
