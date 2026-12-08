"""Модели управления версиями мобильного приложения."""

import re
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator, model_validator


class MobilePlatform(StrEnum):
    """Платформа мобильного клиента."""

    ios = "ios"
    android = "android"


class AppVersionStatus(StrEnum):
    """Состояние версии клиента относительно серверных порогов."""

    up_to_date = "up_to_date"
    update_available = "update_available"
    deprecated_soon = "deprecated_soon"
    update_required = "update_required"


class AppVersionResponse(BaseModel):
    """Ответ проверки версии приложения на старте."""

    status: AppVersionStatus = Field(
        ...,
        description=(
            "Состояние версии: up_to_date / update_available / deprecated_soon / update_required"
        ),
    )
    latest_version: str | None = Field(
        None,
        description="Последняя доступная версия платформы или null, если не задана",
    )
    release_notes: str | None = Field(
        None,
        description="Что нового в latest_version; null, если текст не задан",
    )


class AppVersionSettings(BaseModel):
    """Настройки обновления одной платформы."""

    platform: MobilePlatform
    latest_version: str | None = None
    release_notes: str | None = None
    warn_below_version: str | None = None
    block_below_version: str | None = None
    updated_by: int | None = None
    updated_at: datetime | None = None


class AppVersionSettingsListResponse(BaseModel):
    items: list[AppVersionSettings]


_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")


class AppVersionSettingsUpdate(BaseModel):
    """Частичное обновление; явный null очищает настройку."""

    latest_version: str | None = Field(
        None, description="Последняя опубликованная версия платформы"
    )
    release_notes: str | None = Field(
        None, max_length=5000, description="Что нового в последней версии"
    )
    warn_below_version: str | None = Field(
        None, description="Версии строго ниже получают deprecated_soon"
    )
    block_below_version: str | None = Field(
        None, description="Версии строго ниже получают update_required"
    )

    @field_validator(
        "latest_version",
        "warn_below_version",
        "block_below_version",
        mode="before",
    )
    @classmethod
    def validate_version(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not _VERSION_RE.fullmatch(value):
            raise ValueError("Версия должна иметь формат X.Y.Z, например 1.4.0")
        return value

    @field_validator("release_notes", mode="before")
    @classmethod
    def normalize_release_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @model_validator(mode="after")
    def at_least_one_field(self) -> "AppVersionSettingsUpdate":
        if not self.model_fields_set:
            raise ValueError("Нужно передать хотя бы одно поле")
        return self
