"""Что ищут: категории каталога, которые называет запрос.

Аудит выдачи 2026-11-23 (прод, 26 частых запросов) нашёл две ошибки, которые
пресет сам не исправит, потому что не знает, какое слово запроса — сам товар:

- **Порядок слов.** «серый диван» давал 50 серых комодов, пледов и столиков
  при одном диване, а «диван серый» — диваны. Когда полных совпадений меньше
  `drop_tokens_threshold`, Typesense отбрасывает слова справа налево и первым
  терял существительное. `head_first` ставит слово, называющее категорию,
  первым — его Typesense отбросит последним.
- **Назначение против товара.** По «кухне» 14 из 20 были обои «для кухни»:
  слово в названии весит больше категории. `intent_categories` — категории,
  которые называет запрос; товар из них (или из их потомков) встаёт внутри
  своего уровня схожести раньше товара, где то же слово лишь упомянуто.

Слово запроса называет категорию, если в её названии есть слово с той же
основой или начинающееся с основы слова запроса (`stem` из refine.py):
«стул» — «Стулья», «кухни» — «Кухни», «ванной» — «Мебель для ванной комнаты».
Не по первым четырём буквам (`has_real_word`): так «металлический» называл
«Металлочерепицу», «деревянный» — «Деревянные дома», и уточнение «металлический
стул» становилось товаром (2026-11-23). Слова короче четырёх букв не считаются:
«для», «под», «из» стоят в половине названий категорий.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping

from app.services.product_search.matching import query_words
from app.services.product_search.refine import stem

# Короче — предлоги и союзы, а не товары.
_MIN_WORD = 4


def names_category(word: str, names: Iterable[str]) -> bool:
    """Слово называет категорию: «диван» — «Диваны», «кухни» — «Кухни»."""
    return len(word) >= _MIN_WORD and any(_names(word, name) for name in names)


# Основа короче — только точное совпадение основ: «сер» начинает «Сервизы»,
# «бел» — «Бельё». Длиннее основы — не больше окончания: «стул» — «Стулья».
_MIN_PREFIX_STEM = 4
_MAX_ENDING = 3


def _names(word: str, name: str) -> bool:
    word_stem = stem(word)
    return any(
        stem(token) == word_stem
        or (
            len(word_stem) >= _MIN_PREFIX_STEM
            and token.startswith(word_stem)
            and len(token) - len(word_stem) <= _MAX_ENDING
        )
        for token in query_words(name)
    )


def head_first(q: str, categories: Mapping[int, str]) -> str:
    """Слово, называющее категорию, — в начало запроса.

    Только если первое слово само категорию не называет: «плитка для ванной»
    и «обои для кухни» остаются как есть, «серый диван» становится «диван
    серый». Остальные слова сохраняют свой порядок.
    """
    tokens = q.split()
    if len(tokens) < 2 or not categories:
        return q
    names = categories.values()
    if names_category(tokens[0], names):
        return q
    for i, token in enumerate(tokens[1:], start=1):
        if names_category(token, names):
            return " ".join([token, *tokens[:i], *tokens[i + 1:]])
    return q


def intent_categories(words: Iterable[str], categories: Mapping[int, str]) -> frozenset[int]:
    """id категорий, которые называет хоть одно слово запроса.

    Товар попадает в намерение, если в его `category_ids` (сама категория и
    все предки) есть одна из них: «мебель» называет корень «Мебель», и диваны
    остаются в намерении, хотя их собственная категория — «Диваны».
    """
    words = [w for w in words if len(w) >= _MIN_WORD]
    if not words:
        return frozenset()
    return frozenset(
        category_id for category_id, name in categories.items() if any(_names(w, name) for w in words)
    )
