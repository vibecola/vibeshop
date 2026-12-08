"""Извлечение текста из блоков Editor.js.

Общий модуль для двух потребителей, которые обязаны считать одинаково:

  * `reading_minutes` (app/services/articles.py) — сколько статья читается;
  * глубина дочитывания (app/services/article_reads.py) — сколько её прочитали.

Разъехавшись, они дали бы дробь, у которой числитель и знаменатель посчитаны
разными правилами: «прочитано 120% статьи» ровно в тех статьях, где один из
двух считает блок, а другой нет.

Список ключей — не универсальный разбор Editor.js, а перечисление полей, в
которых текст лежит у НАШИХ блоков (включая кастомные: сметы, этапы, FAQ,
«правильно/неправильно»). Новый блок с текстом в новом поле нужно добавлять
сюда — иначе он молча станет невидимым для обеих метрик.
"""
import re

_TAG_RE = re.compile(r"<[^>]*>")

# Плоские строковые поля блока.
_TEXT_KEYS = ("text", "caption", "title", "note", "wrong", "right")
# Списки: items — списки, чек-листы, шаги, FAQ; rows — этапы и сметы.
_LIST_KEYS = ("items", "rows")
# Поля внутри элемента списка.
_ENTRY_KEYS = ("text", "q", "a", "name", "note")


def block_text(block: dict) -> str:
    """Весь текст одного блока, с вырезанной HTML-разметкой."""
    if not isinstance(block, dict):
        return ""
    data = block.get("data") or {}
    parts: list[str] = []

    for key in _TEXT_KEYS:
        value = data.get(key)
        if isinstance(value, str):
            parts.append(value)

    for key in _LIST_KEYS:
        entries = data.get(key)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, str):
                parts.append(entry)
            elif isinstance(entry, dict):
                for field in _ENTRY_KEYS:
                    if isinstance(entry.get(field), str):
                        parts.append(entry[field])

    # content — ячейки таблицы
    rows = data.get("content")
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, list):
                parts.extend(c for c in row if isinstance(c, str))

    return _TAG_RE.sub(" ", " ".join(parts))


def blocks_text(content: dict | None) -> str:
    """Весь текст статьи одной строкой."""
    if not content:
        return ""
    return " ".join(block_text(b) for b in content.get("blocks") or [])


def block_word_counts(content: dict | None) -> list[int]:
    """Слов в каждом блоке, по порядку блоков.

    Основа карты длины статьи: из неё считается доля прочитанного текста по
    номеру самого дальнего увиденного блока. Блоки без текста (картинка,
    разделитель, галерея) дают 0 — они не добавляют глубины, но и не отнимают:
    дойдя до картинки посреди статьи, читатель прочитал ровно то, что было до
    неё.
    """
    if not content:
        return []
    return [len(block_text(b).split()) for b in content.get("blocks") or []]
