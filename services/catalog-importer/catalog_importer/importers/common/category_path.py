from __future__ import annotations

from collections.abc import Iterable
from typing import Any

# Канонический разделитель сегментов пути категории (в raw и norm вариантах).
PATH_SEP = " > "


def build_raw_path(segments: Iterable[str]) -> str:
    """Собрать отображаемый путь категории из сегментов.

    Каждый сегмент триммится, пустые отбрасываются, остальные соединяются `PATH_SEP`.
    Используется парсерами для формирования display-пути.
    """
    parts = [segment.strip() for segment in segments]
    return PATH_SEP.join(part for part in parts if part)


def normalize_path(raw: str) -> str:
    """Нормализовать путь категории в канонический ключ.

    Путь режется по `PATH_SEP`; каждый сегмент приводится к нижнему регистру,
    триммится, внутренние последовательности пробелов схлопываются в один пробел;
    пустые сегменты отбрасываются; результат снова соединяется `PATH_SEP`.

    `/` внутри имени сегмента (например "Краски/Лаки") сохраняется как есть —
    это не разделитель, режем только по `PATH_SEP`.

    Пример: "Мебель  >  Угловые Диваны " → "мебель > угловые диваны".
    """
    segments = []
    for segment in raw.split(PATH_SEP):
        collapsed = " ".join(segment.split())
        if collapsed:
            segments.append(collapsed.lower())
    return PATH_SEP.join(segments)


def slash_to_segments(s: str) -> list[str]:
    """Разбить строковый путь с разделителем `/` на сегменты.

    Для xlsx/legacy/lighttech, где путь категории — строка вида "a/b/c".
    Сегменты триммятся, пустые отбрасываются.
    """
    return [part.strip() for part in s.split("/") if part.strip()]


def slash_path_to_raw(value: Any) -> str | None:
    """Перевести "/"-путь категории (xlsx/legacy/lighttech) в канонический raw-путь.

    `None` → `None`; прочие значения приводятся к `str` (openpyxl отдаёт
    числовые ячейки как int/float, поэтому coercion обязателен), затем режутся.
    Пустая строка/строка только из разделителей → `None`.
    Одиночный сегмент без "/" round-trip'ится сам в себя ("Мебель" → "Мебель",
    `2024` → "2024").
    """
    if value is None:
        return None
    raw = build_raw_path(slash_to_segments(str(value)))
    return raw or None
