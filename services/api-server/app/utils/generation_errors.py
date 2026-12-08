"""Причина сбоя генерации одной строкой по-русски.

Один разбор на два места: карточку аккаунта в админке и push о сбое. Со своим
разбором у каждого одна и та же ошибка называлась бы по-разному, и push нельзя
было бы сверить с экраном.
"""
from __future__ import annotations

import re

_PROVIDER_CODE = re.compile(r"code=(\d+)")
_HTTP_STATUS = re.compile(r"вернул[оа]? (\d{3})")
_CYRILLIC = re.compile(r"[а-яё]", re.IGNORECASE)
_ERROR_MAX = 140


def short_error(raw: str | None) -> str | None:
    """Короткая причина сбоя; сырой текст остаётся в `error_message` джобы.

    В `error_message` лежит `str(exception)`: у GPTunnel это весь ответ с
    промптом внутри. Одной строкой он ничего не говорил.
    """
    if not raw:
        return None
    low = raw.lower()
    if "sensitive content" in low:
        return "Нейросеть отклонила фото или запрос: недопустимое содержимое"
    if "heavy load" in low:
        return "Нейросеть перегружена"
    if "internal server error" in low:
        return "Внутренняя ошибка нейросети"
    # Раньше общих «таймаут» и «сетевая ошибка»: отказ по ключу — отдельная
    # беда, которую чинят в кабинете GPTunnel, а не ждут. 6 ноября 2026 три
    # таких отказа стояли на экране безликой «Ошибкой генерации».
    status = _HTTP_STATUS.search(low)
    if "invalid token" in low or (status and status.group(1) in {"401", "403"}):
        return "Нейросеть отклонила ключ доступа"
    if "не завершилась за" in low or "срок ожидания" in low or "таймаут" in low or "вовремя" in low:
        return "Нейросеть не ответила вовремя"
    if "сетевая ошибка" in low or low.startswith("redirect response"):
        return "Сбой сети при обращении к нейросети"
    code = _PROVIDER_CODE.search(raw)
    if code and "{" in raw:
        return f"Нейросеть вернула ошибку (код {code.group(1)})"
    if status:
        return f"Нейросеть вернула ошибку (HTTP {status.group(1)})"
    first = raw.strip().splitlines()[0]
    if _CYRILLIC.search(first) and "{" not in first:
        return first if len(first) <= _ERROR_MAX else first[: _ERROR_MAX - 1] + "…"
    return "Ошибка генерации"
