"""Models for collection-scoped Typesense synonyms."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class TypesenseSynonymValue(BaseModel):
    """The payload accepted by Typesense for a synonym set."""

    model_config = ConfigDict(extra="forbid")

    synonyms: list[str] = Field(min_length=1)
    root: str | None = None
    locale: str | None = None
    symbols_to_index: list[str] | None = None

    @field_validator("synonyms")
    @classmethod
    def validate_synonyms(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values]
        if any(not value for value in cleaned):
            raise ValueError("Синонимы не могут быть пустыми строками")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("Синонимы не должны повторяться")
        return cleaned

    @field_validator("root")
    @classmethod
    def validate_root(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Корневой термин не может быть пустым")
        return value

    @model_validator(mode="after")
    def validate_multi_way_synonym(self) -> TypesenseSynonymValue:
        if self.root is None and len(self.synonyms) < 2:
            raise ValueError(
                "Двунаправленный набор должен содержать минимум два синонима"
            )
        return self


class TypesenseSynonymUpsert(BaseModel):
    value: TypesenseSynonymValue


class TypesenseSynonymRow(BaseModel):
    collection: str | None = None
    name: str
    value: dict
    in_db: bool = True
    in_typesense: bool | None = None
    values_match: bool | None = None
    typesense_set: str | None = None
    linked_collections: list[str] = Field(default_factory=list)


class TypesenseSynonymListResponse(BaseModel):
    synonyms: list[TypesenseSynonymRow]


class TypesenseSynonymSyncRequest(BaseModel):
    source: Literal["db", "typesense"]
    delete_missing: bool = False


class TypesenseSynonymSyncResult(BaseModel):
    name: str
    action: Literal["upserted", "deleted", "skipped", "error"]
    error: str | None = None


class TypesenseSynonymSyncResponse(BaseModel):
    collection: str
    source: Literal["db", "typesense"]
    results: list[TypesenseSynonymSyncResult]
    total_upserted: int = 0
    total_deleted: int = 0
    total_errors: int = 0
