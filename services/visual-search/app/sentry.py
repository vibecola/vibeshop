"""Sentry/GlitchTip для visual-search (NEC-589).

Два входа, и трасса нужна только одному. gRPC EmbedImage зовут api-server
(поиск по фото — человек ждёт ответа) и image-worker импортёра (эмбеддинг
каждой прикреплённой картинки — тысячи на выгрузку). GRPCIntegration берёт
`sentry-trace` из метаданных вызова и продолжает трассу вызывающего; своя доля
у сервиса крошечная, иначе поток импорта заполнил бы проект. Индексатор
(Redis Stream) трасс не пишет — только ошибки через логирование.

Пустой SENTRY_DSN — выключено (локальный запуск, дев-оверлей).
"""
import logging
import os

import sentry_sdk
from sentry_sdk.integrations.asyncpg import AsyncPGIntegration
from sentry_sdk.integrations.grpc import GRPCIntegration
from sentry_sdk.integrations.logging import LoggingIntegration


def _sampler(ctx: dict) -> float:
    # «Да» вызывающего дописываем: иначе в трассе поиска по фото на месте
    # модели пустота. Своих трасс — 1%.
    if ctx.get("parent_sampled") is True:
        return 1.0
    return 0.01


def init_sentry() -> bool:
    dsn = os.environ.get("SENTRY_DSN", "")
    if not dsn:
        return False
    sentry_sdk.init(
        dsn=dsn,
        release=os.environ.get("SENTRY_RELEASE") or None,
        environment=os.environ.get("SENTRY_ENVIRONMENT", "production"),
        # До grpc.aio.server(): интеграция перехватывает его конструктор.
        integrations=[
            GRPCIntegration(),
            AsyncPGIntegration(),
            LoggingIntegration(level=logging.WARNING, event_level=logging.ERROR),
        ],
        traces_sampler=_sampler,
        send_default_pii=False,
    )
    return True
