"""Разбор вебхука App Store Connect: чем закончилась одна доставка.

Модель ответа, а не входящего payload. Схему тела Apple рендерит
SPA-документацией, и фиксировать её Pydantic-моделью значило бы отвергать
доставку из-за поля, которое переименовали, — то есть терять релиз молча.
Тело разбирается как словарь (см. services/appstore_webhook.py), а типизировано
здесь ровно то, что ручка о доставке РЕШИЛА: по этому значению пишется лог и
строятся тесты.
"""
from enum import StrEnum

from pydantic import BaseModel


class AppStoreEventAction(StrEnum):
    """Что сделали с доставкой."""

    updated = "updated"
    """latest_version для iOS переписан на версию из события."""

    not_newer = "not_newer"
    """Версия не выше текущей: повтор доставки или событие о старом релизе."""

    not_released = "not_released"
    """Событие не про выпуск в магазин: ревью, билд, TestFlight, Ping."""

    bad_version = "bad_version"
    """versionString не приводится к X.Y.Z — записать нечего."""

    other_platform = "other_platform"
    """Выпуск состоялся, но не для iOS: вебхук привязан к приложению, а не к
    платформе, и назвать это not_released было бы неправдой."""

    conflict = "conflict"
    """Выпущенная версия ниже порогов warn/block, запись отвергнута моделью."""


class AppStoreEventResult(BaseModel):
    """Итог обработки одной доставки вебхука."""

    action: AppStoreEventAction
    version: str | None = None
    detail: str = ""
