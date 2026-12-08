"""Справочник жилых комплексов («паутина», этап 0).

ЖК — поле проекта и основа подборок «дизайн квартир в ЖК …». Справочник, а не
свободный текст: иначе «Левобережье» и «ЖК Левобережье» стали бы двумя
подборками. Ведёт админ.
"""

from datetime import datetime

from pydantic import BaseModel, Field


class ResidentialComplexResponse(BaseModel):
    id: int
    city_id: int
    name: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class ResidentialComplexCreate(BaseModel):
    city_id: int = Field(..., ge=1, description="Город (ID из /cities)")
    name: str = Field(..., min_length=1, max_length=150, description="Название без «ЖК»: «Левобережье»")


class ResidentialComplexUpdate(BaseModel):
    city_id: int | None = Field(None, ge=1, description="Город")
    name: str | None = Field(None, min_length=1, max_length=150, description="Название")
    is_active: bool | None = Field(None, description="false — скрыть из выбора; у проектов ЖК остаётся")
