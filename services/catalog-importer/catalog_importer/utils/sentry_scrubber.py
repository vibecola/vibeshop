"""Что вырезать из события Sentry перед отправкой.

Копия `services/api-server/app/utils/sentry_scrubber.py` (NEC-589): импортёр
ходит в /internal api-server с тем же `X-Admin-Token`, и та же утечка через
локальные переменные httpx грозит ему ровно так же. Правка там — правка здесь.

Штатный `EventScrubber` ходит по ИМЕНАМ ключей и умеет чистить в том числе
локальные переменные кадров стека. Двух его умолчаний нам не хватило, и
событие 228 уехало в GlitchTip с боевым `X-Admin-Token` в открытом виде:
httpx держит заголовки запроса в локальной переменной `headers`, а
`recursive=False` не даёт скрабберу зайти внутрь вложенного словаря. Имени
нашего заголовка в `DEFAULT_DENYLIST` тоже нет — сравнение точное, по целому
ключу, поэтому подстрока `token` в `x-admin-token` не срабатывает.

Отсюда оба аргумента ниже: поодиночке ни один не закрывает утечку, и тест
`tests/test_sentry_scrubber.py` сторожит именно это.

Третья дыра — ASGI-заголовки. У starlette они лежат не словарём, а списком
пар `(b'имя', b'значение')` — в `scope`, `conn` и `request` почти каждого кадра
между middleware и ручкой. По именам ключей такой список не чистится вовсе:
событие API-24 (22.09.2026, `upsert-batch`) унесло `x-admin-token` в 39 местах,
хотя блок `request` события был чист. Поэтому `scrub_list` ниже узнаёт пару
«имя заголовка из списка — значение» и заменяет значение. Кадры к этому
моменту уже сериализованы, так что имя приходит строкой-репрезентацией
(`"b'x-admin-token'"`), и её приходится разворачивать. Тот же список
отсекает оттуда `cookie` и `authorization` — сессия сайта ехала рядом.

Чего этот список НЕ закрывает, чтобы не искать потом:

* `x-real-ip` — его имени в списке нет, и из `scope` он уедет по-прежнему;
* `APPMETRICA_TOKEN` — он ездит строкой запроса, а не заголовком.
"""
import re

from sentry_sdk.scrubber import DEFAULT_DENYLIST, EventScrubber
from sentry_sdk.utils import AnnotatedValue

# Заголовки межсервисной авторизации. Все три открывают доступ без сессии,
# поэтому в трассировке им делать нечего даже на читающей ручке.
MACHINE_TOKEN_HEADERS = [
    "x-admin-token",
    "x-service-token",
    "x-test-token",
]

# repr байтовой или обычной строки: b'x-admin-token', 'x-admin-token'.
_REPR_RE = re.compile(r"""^b?(['"])(.*)\1$""", re.DOTALL)


def _header_name(value: object) -> str | None:
    if isinstance(value, bytes):
        value = value.decode("latin-1")
    if not isinstance(value, str):
        return None
    match = _REPR_RE.match(value)
    return (match.group(2) if match else value).lower()


class _HeaderPairScrubber(EventScrubber):
    """Штатный скраббер плюс пары заголовков в ASGI-виде."""

    def _is_sensitive_pair(self, lst: list) -> bool:
        if len(lst) != 2:
            return False
        name = _header_name(lst[0])
        if name is None:
            return False
        # В DEFAULT_DENYLIST часть имён записана по-WSGI-шному, через
        # подчёркивание (x_forwarded_for, x_api_key), а в заголовке — дефис.
        return name in self.denylist or name.replace("-", "_") in self.denylist

    def scrub_list(self, lst: object) -> None:
        if isinstance(lst, list) and self._is_sensitive_pair(lst):
            lst[1] = AnnotatedValue.substituted_because_contains_sensitive_data()
            return
        super().scrub_list(lst)


def build_event_scrubber() -> EventScrubber:
    """Скраббер для `sentry_sdk.init`.

    `recursive=True` стоит денег только на событиях, то есть на ошибках:
    обход идёт по уже собранной полезной нагрузке, а не на каждом запросе.
    Без него `scrub_list` не вызывается вовсе — пары заголовков лежат внутри
    вложенных словарей.
    """
    return _HeaderPairScrubber(
        recursive=True,
        denylist=DEFAULT_DENYLIST + MACHINE_TOKEN_HEADERS,
    )
