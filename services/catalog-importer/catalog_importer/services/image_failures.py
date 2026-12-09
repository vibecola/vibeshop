"""Почему фото импорта не загрузились — словами, которые компания поймёт.

У упавшей задачи на фото в `image_tasks.error_text` лежит техническая строка
(«image download response must be an image»), а экран импорта показывал только
счётчик «Фото 0/3» под заголовком «Всё прошло гладко». Живой пример, с которого
это написано: компания вставила в «Фото 1–8» ссылки на Билайн Облако, каждая
открывала страницу облака, а не картинку, — и узнать это было негде.

Причина считается по **коду**, выведенному из текста ошибки, по той же логике,
что и `workers/pipeline/parse_reasons.py`: одна беда — одна строка с числом и
примерами ссылок, по которым компания найдёт их у себя в выгрузке.
"""

from __future__ import annotations

from collections import Counter

# Примеров ссылок на причину: их роль — показать, что искать, а не перечислить.
SAMPLES_PER_REASON = 3

# Порядок важен: проверяется сверху вниз, первое совпадение побеждает.
_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("not_an_image", ("must be an image",)),
    ("not_found", ("returned 404", "returned 410")),
    ("forbidden", ("returned 401", "returned 403")),
    ("too_large", ("exceeded size limit", "image too large")),
    (
        "bad_url",
        (
            "must use http",
            "must include a host",
            "blocked ip",
            "could not be resolved",
            "redirect limit",
            "redirect missing location",
        ),
    ),
    (
        "unavailable",
        (
            "returned 5",
            "download failed",
            "attempts limit exceeded",
            "timed out",
            "timeout",
        ),
    ),
    ("broken_image", ("cannot identify image", "decompression", "truncated", "image file")),
)

REASONS: dict[str, str] = {
    "not_an_image": (
        "по ссылке открывается страница, а не картинка — нужна прямая ссылка на файл"
        " (облачные хранилища отдают страницу просмотра)"
    ),
    "not_found": "по ссылке ничего нет — файл удалён или адрес с ошибкой",
    "forbidden": "сайт не отдал файл — доступ закрыт",
    "too_large": "файл слишком большой",
    "bad_url": "ссылка некорректна или сайт не найден",
    "unavailable": "сайт не ответил — попробуйте загрузить позже",
    "broken_image": "файл повреждён или это не изображение",
    "other": "не удалось скачать фото",
}


def classify(error_text: str | None) -> str:
    text = (error_text or "").lower()
    for code, needles in _RULES:
        if any(needle in text for needle in needles):
            return code
    return "other"


def summarize(groups: list[dict]) -> list[dict]:
    """Строки `{error_text, count, urls}` (сгруппированные по тексту ошибки
    в SQL) → `[{code, reason, count, samples}]`.

    По убыванию количества: чинить обычно надо самую массовую причину.
    """
    counter: Counter[str] = Counter()
    samples: dict[str, list[str]] = {}
    for group in groups:
        code = classify(group.get("error_text"))
        counter[code] += int(group.get("count") or 0)
        bucket = samples.setdefault(code, [])
        for url in group.get("urls") or []:
            if len(bucket) >= SAMPLES_PER_REASON:
                break
            if url and url not in bucket:
                bucket.append(url)
    return [
        {
            "code": code,
            "reason": REASONS[code],
            "count": count,
            "samples": samples.get(code, []),
        }
        for code, count in counter.most_common()
    ]
