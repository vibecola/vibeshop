"""Модели админ-ручек слоя фильтров (NEC-634)."""
from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.procurement import MAX_DB_ID

LengthUnit = Literal["мм", "см", "м"]
Reason = Literal["name_unknown", "value_unknown", "unit_unknown", "not_number", "compound_no_rule"]

_Id = Field(..., gt=0, le=MAX_DB_ID)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LayerSettings(_Strict):
    enabled: bool


class RecomputeIn(_Strict):
    company_id: int | None = Field(None, gt=0, le=MAX_DB_ID)


class CompanyUnitIn(_Strict):
    company_id: int = _Id
    attribute_id: int = _Id
    unit: LengthUnit


class CompoundRuleIn(_Strict):
    source_attribute_id: int = _Id
    company_id: int | None = Field(None, gt=0, le=MAX_DB_ID)
    axes: list[int] = Field(..., min_length=1, max_length=4)
    unit: LengthUnit | None = None
    largest_first: bool = False

    @field_validator("axes")
    @classmethod
    def _axes(cls, v: list[int]) -> list[int]:
        if any(a <= 0 or a > MAX_DB_ID for a in v) or len(set(v)) != len(v):
            raise ValueError("Оси — разные id характеристик")
        return v


class NameRuleIn(_Strict):
    """Имя поставщика → наша характеристика (map) или «не наше» (keep). Только словарь."""

    raw_name: str = Field(..., min_length=1, max_length=255)
    action: Literal["map", "keep"]
    attribute_id: int | None = Field(None, gt=0, le=MAX_DB_ID)
    factor: Decimal = Field(Decimal(1), gt=0, le=Decimal(1_000_000))
    source_unit: LengthUnit | None = None

    @field_validator("raw_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Имя пустое")
        return v

    @model_validator(mode="after")
    def _target(self) -> NameRuleIn:
        if (self.action == "map") != (self.attribute_id is not None):
            raise ValueError("У map нужна характеристика, у keep — нет")
        return self


class ValueRuleIn(_Strict):
    """Написание значения нашей характеристики → канон (map), «не значение» или «отложено». Только словарь."""

    attribute_id: int = _Id
    raw_value: str = Field(..., min_length=1, max_length=255)
    action: Literal["map", "not_value", "skip"]
    canonical_value_ids: list[int] = Field(default_factory=list, max_length=20)

    @field_validator("raw_value")
    @classmethod
    def _value(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Значение пустое")
        return v

    @model_validator(mode="after")
    def _canon(self) -> ValueRuleIn:
        if (self.action == "map") != bool(self.canonical_value_ids):
            raise ValueError("У map нужен канон, у остальных — нет")
        return self


class QueueRow(BaseModel):
    company_id: int
    company_name: str | None
    source_attribute_id: int
    source_name: str | None
    target_attribute_id: int | None
    target_name: str | None
    raw_value: str
    reason: Reason
    deferred: bool
    products: int
    example_product_ids: list[int]


class CoverageAttribute(BaseModel):
    attribute_id: int
    name: str
    with_value: int
    # Причина → товаров в очереди у компаний, торгующих в этом разделе (счёт по
    # всей компании: очередь хранит число, а не список товаров).
    queue: dict[str, int]


class CoverageSection(BaseModel):
    category_id: int
    category_name: str
    products: int
    attributes: list[CoverageAttribute]
