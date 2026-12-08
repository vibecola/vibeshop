"""Какие запросы трассировать и кому передавать заголовки трассы (NEC-589).

**Решение браузера — нижняя граница, а не приговор.** Сайт начинает цепочку сам
и пишет её в 1% случаев; входящий `sentry-trace` с флагом `-0` по умолчанию
заставил бы api-server молчать в остальных 99%, и его собственные 10%
действовали бы только для мобильного приложения, которое заголовка не шлёт.
Поэтому «да» от родителя дописывается целиком (иначе в дереве фронта была бы
дыра на месте API), а «нет» не наследуется: у запроса своя доля. Дерево такой
трассы начинается с api-server, но `trace_id` у него тот же, что у страницы.

**Доля — по адресу, а не одна на всё.** Самый частый трафик — приём аналитики,
`/metrics` и health — рассказывает про время ответа ничего: там нет ни базы,
ни логики, зато он съел бы место, отведённое на то, что разбирать приходится.
Карточка товара, поиск и выдачи, наоборот, то, что открывают люди и боты, и
то, что уже падало по таймауту, — им доля выше.

**Заголовки уходят только своим.** httpx-интеграция по умолчанию кладёт
`sentry-trace` и `baggage` в любой исходящий запрос — то есть и в DaData, VK,
банки. Секретов там нет, но `baggage` несёт release и environment, а чужому
сервису наш номер трассы ни к чему.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import urlsplit

import sentry_sdk

# Префиксы, под которыми смонтирован build_v1 (api_versions.py): один и тот же
# роутер живёт и под /api/v1, и под /api. Правила ниже пишутся без них.
_VERSION_PREFIX = re.compile(r"^/api(?:/v\d+)?(?=/|$)")

# Не трассировать вовсе.
_SKIP = (
    re.compile(r"^/metrics$"),
    re.compile(r"^/health$"),
    re.compile(r"^/static/"),
    # Приём событий приложения: /track, /impressions, /article-reads,
    # /checkout, /video-views — один XADD в Redis, самый частый POST.
    re.compile(r"^/analytics/"),
    # Постбэк AppMetrica и вебхук App Store — чужие ретраи, не наша задержка.
    re.compile(r"^/am-callback$"),
    re.compile(r"^/appstoreconnect$"),
    # Транскодер продлевает аренду каждые 20 секунд и продолжает трассу
    # задачи: ролик на десять минут дал бы тридцать транзакций, говорящих
    # одно и то же. start/complete/fail остаются.
    re.compile(r"^/internal/video-posts/\d+/heartbeat$"),
)

# Доля выше: то, что смотрят посетители и что уже разбирали по таймаутам.
_HOT = (
    re.compile(r"^/products/[^/]+$"),  # карточка по id или коду; /products/feed тоже здесь
    re.compile(r"^/projects/feed$"),
    re.compile(r"^/search$"),
    re.compile(r"^/articles/[^/]+$"),
)


def normalize_path(path: str) -> str:
    """`/api/v1/products/5` и `/api/products/5` → `/products/5`."""
    return _VERSION_PREFIX.sub("", path, count=1) or "/"


def make_traces_sampler(base_rate: float, hot_rate: float):
    """Функция для `sentry_sdk.init(traces_sampler=...)`.

    Доли приходят из настроек, чтобы менять их без релиза; тесты зовут её
    напрямую со словарём, который строит ASGI-интеграция.
    """

    def traces_sampler(sampling_context: dict) -> float:
        scope = sampling_context.get("asgi_scope") or {}
        # WebSocket поддержки живёт часами: одна «транзакция» на всё соединение
        # ничего не измеряет, а висит в памяти SDK до закрытия.
        if scope.get("type") == "websocket":
            return 0.0

        path = scope.get("path")
        if path is not None:
            path = normalize_path(path)
            if any(rule.search(path) for rule in _SKIP):
                return 0.0

        # Родитель уже пишет трассу — дописываем её, иначе в дереве страницы
        # вместо API будет пустое место.
        if sampling_context.get("parent_sampled") is True:
            return 1.0

        if path is not None and any(rule.search(path) for rule in _HOT):
            return hot_rate
        return base_rate

    return traces_sampler


def propagation_targets(urls: Iterable[str | None]) -> list[str]:
    """Регулярки для `trace_propagation_targets`: только хосты своих сервисов.

    Берутся из тех же настроек, по которым api-server к ним ходит, чтобы список
    не жил отдельно от адресов: переименовали сервис в compose — поехало и сюда.
    Пустые значения (не настроенный сервис) пропускаются.
    """
    targets: list[str] = []
    for url in urls:
        if not url:
            continue
        netloc = urlsplit(url).netloc
        if not netloc:
            continue
        pattern = rf"^https?://{re.escape(netloc)}(?:/|$)"
        if pattern not in targets:
            targets.append(pattern)
    return targets


# Поля сообщения Redis Stream с заголовками трассы. Те же имена читают
# video-transcoder (internal/queue) и catalog-importer (utils/sentry.py).
TRACE_FIELD = "sentry_trace"
BAGGAGE_FIELD = "sentry_baggage"


def trace_fields() -> dict[str, str]:
    """Заголовки текущей трассы полями для сообщения стрима.

    Воркер по ту сторону очереди продолжит трассу того, кто поставил задачу:
    «автор нажал «опубликовать»» и «транскодер пережёвывал ролик пять минут»
    окажутся одной трассой, а не двумя. Пусто вне трассы (фоновый реапер
    переставляет задачу) — тогда воркер начнёт свою.
    """
    if sentry_sdk.get_current_span() is None:
        return {}
    fields: dict[str, str] = {}
    traceparent = sentry_sdk.get_traceparent()
    if traceparent:
        fields[TRACE_FIELD] = traceparent
    baggage = sentry_sdk.get_baggage()
    if baggage:
        fields[BAGGAGE_FIELD] = baggage
    return fields
