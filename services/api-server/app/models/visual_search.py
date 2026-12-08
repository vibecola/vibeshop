"""Модели админских настроек фотопоиска."""

from datetime import datetime

from pydantic import BaseModel, Field


class VisualSearchThresholdUpdateRequest(BaseModel):
    similarity_threshold_percent: float = Field(
        ge=0,
        le=100,
        description="Минимальная cosine similarity фотографии в процентах",
    )


class VisualSearchThresholdResponse(BaseModel):
    similarity_threshold_percent: float
    updated_by: int | None = None
    updated_at: datetime | None = None
