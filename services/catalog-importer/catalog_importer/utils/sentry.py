"""Sentry/GlitchTip для импортёра (NEC-589).

Три процесса на одном образе — HTTP-API и два воркера — пишут в один проект,
а различает их тег `component`. Отдельный проект на воркер значил бы три
места, где искать ошибку одной выгрузки.

**Трасса проходит через Redis Stream.** api-server зовёт импортёр по HTTP, и
FastAPI-интеграция продолжает его трассу сама. Дальше ручка кладёт задачу в
стрим, и без помощи трасса на этом обрывается: воркер начинал бы свою, и
«пользователь загрузил файл» не связалось бы с «воркер применял его 40
секунд». Поэтому `trace_fields()` добавляет заголовки трассы полями
сообщения, а `task_transaction()` в воркере их продолжает.

Доли. Задачи импорта редкие (выгрузка, фид по расписанию) и дорогие —
пишутся все. Задачи картинок идут тысячами на одну выгрузку — 1%, иначе один
большой фид заполнил бы проект. HTTP — обычная доля из настроек, кроме health.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Iterator

import sentry_sdk
from sentry_sdk.integrations.asyncpg import AsyncPGIntegration
from sentry_sdk.integrations.logging import LoggingIntegration

from catalog_importer.utils.sentry_scrubber import build_event_scrubber

TRACE_FIELD = "sentry_trace"
BAGGAGE_FIELD = "sentry_baggage"

IMPORT_TASK_OP = "queue.task.import"
IMAGE_TASK_OP = "queue.task.image"


def _make_sampler(base_rate: float):
    def sampler(ctx: dict) -> float:
        tx = ctx.get("transaction_context") or {}
        op = tx.get("op")
        if op == IMPORT_TASK_OP:
            return 1.0
        if op == IMAGE_TASK_OP:
            return 0.01
        path = (ctx.get("asgi_scope") or {}).get("path") or ""
        if path in ("/health", "/api/health"):
            return 0.0
        if ctx.get("parent_sampled") is True:
            return 1.0
        return base_rate

    return sampler


def init_sentry(settings, *, component: str) -> bool:
    """Включить Sentry, если задан DSN. Возвращает, включён ли он."""
    if not settings.sentry_dsn:
        return False
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        release=settings.sentry_release or None,
        environment="production" if settings.is_prod else settings.env.strip().lower(),
        integrations=[
            AsyncPGIntegration(),
            LoggingIntegration(level=logging.WARNING, event_level=logging.ERROR),
        ],
        traces_sampler=_make_sampler(settings.sentry_traces_sample_rate),
        # Импортёр ходит в api-server (/internal) и наружу — за фидами и
        # картинками поставщиков. Трасса нужна только первому.
        trace_propagation_targets=[settings.api_server_url],
        send_default_pii=False,
        event_scrubber=build_event_scrubber(),
    )
    sentry_sdk.set_tag("component", component)
    return True


def trace_fields() -> dict[str, str]:
    """Заголовки текущей трассы полями для сообщения стрима.

    Пусто, если трассы нет (задачу поставил планировщик, Sentry выключен):
    тогда воркер начнёт свою, а не продолжит случайный идентификатор, которого
    нет ни у кого.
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


@contextlib.contextmanager
def task_transaction(fields: dict, *, op: str, name: str) -> Iterator[None]:
    """Транзакция на одну задачу из стрима, продолжающая трассу постановщика.

    Своя изолированная область на каждую задачу: воркер крутит их одну за
    другой в одном процессе, и теги прошлой задачи (job_id) не должны
    приклеиться к ошибке следующей.
    """
    headers = {}
    if fields.get(TRACE_FIELD):
        headers["sentry-trace"] = fields[TRACE_FIELD]
    if fields.get(BAGGAGE_FIELD):
        headers["baggage"] = fields[BAGGAGE_FIELD]
    with sentry_sdk.isolation_scope() as scope:
        if fields.get("job_id"):
            scope.set_tag("job_id", fields["job_id"])
        if fields.get("company_id"):
            scope.set_tag("company_id", fields["company_id"])
        transaction = sentry_sdk.continue_trace(headers, op=op, name=name)
        with sentry_sdk.start_transaction(transaction):
            yield
