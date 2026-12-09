"""Парсер магазина Son and Sova (sonandsova.ru) — форк Tilda, доживающий свой век.

Формат ответа тот же самый `getproductslist`, отличается одно соглашение: у
товаров под заказ поле `price` пустое, а цена написана текстом в `descr`
(«от 120.000 ₽») — именно это число магазин показывает на витрине. Общий
парсер `tilda` такие товары отбрасывает с «цена пуста»; на живом каталоге это
144 товара из 223, то есть почти весь мебельный ассортимент.

**Правила переехали в `importers/source_rules.py` (NEC-547)**, и модуль стал
тем, чем всегда должен был быть: двумя значениями. Те же два значения теперь
записываются в `feed_sources.rules` и применяются к обычному `tilda` — без
слага в реестре и без выкладки::

    {"price_from_descr": {"pattern": "from_amount"},
     "edition_axes":     {"source":  "json_options"}}

Слаг остаётся здесь, пока источник компании 41 на него ссылается: убрать его из
реестра, не переведя источник на правила, значит уронить её синхронизацию.
Порядок снятия — в `CLAUDE.md`, раздел про правила источника.

Цена «от» приезжает как `is_custom=True`: этот флаг в системе уже значит «товар
на заказ», и оба фронта рисуют по нему префикс «от» перед ценой
(`products.js`, `ProductCard.tsx`), а редактор товара показывает его чекбоксом
«Товар на заказ». Отдельное поле заводить не потребовалось.
"""

from __future__ import annotations

from pathlib import Path

from catalog_importer.importers.source_rules import (
    axes_from_json_options,
    price_from_descr,
    tilda_rule_kwargs,
)
from catalog_importer.importers.tilda.parser import parse_tilda
from catalog_importer.importers.xlsx.product_row import ParseIssue, ProductRow

SONANDSOVA_SLUG = "sonandsova"

# Форк, записанный правилами. Ровно это уезжает в `feed_sources.rules` при
# переводе компании 41, и ровно на этом словаре стоит тест эквивалентности
# (`tests/test_source_rules.py`).
SONANDSOVA_RULES = {
    "price_from_descr": {"pattern": "from_amount"},
    "edition_axes": {"source": "json_options"},
}

# Ре-экспорт для тестов и импортов, оставшихся от времени, когда реализация
# лежала здесь.
__all__ = [
    "SONANDSOVA_RULES",
    "SONANDSOVA_SLUG",
    "axes_from_json_options",
    "parse_sonandsova",
    "price_from_descr",
]


def parse_sonandsova(path: str | Path) -> tuple[list[ProductRow], list[ParseIssue]]:
    return parse_tilda(path, **tilda_rule_kwargs(SONANDSOVA_RULES))
