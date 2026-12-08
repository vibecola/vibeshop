"""Models for durable Typesense stopword-set management."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

TypesenseStopwordLocale = Annotated[
    str,
    StringConstraints(pattern=r"^(?:[a-z]{2}|)$"),
]


class TypesenseStopwordUpsert(BaseModel):
    """Administrator-authored value stored in PostgreSQL and pushed to Typesense."""

    model_config = ConfigDict(extra="forbid")

    stopwords: list[str] = Field(min_length=1)
    locale: TypesenseStopwordLocale | None = None

    @field_validator("stopwords")
    @classmethod
    def validate_stopwords(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values]
        if any(not value for value in cleaned):
            raise ValueError("Стоп-слова не могут быть пустыми строками")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("Стоп-слова не должны повторяться")
        return cleaned


class TypesenseStopwordSet(BaseModel):
    id: str
    stopwords: list[str]
    locale: TypesenseStopwordLocale | None = None
    in_db: bool = True
    in_typesense: bool | None = None
    values_match: bool | None = None


class TypesenseStopwordListResponse(BaseModel):
    stopwords: list[TypesenseStopwordSet]


class TypesenseStopwordSyncRequest(BaseModel):
    source: Literal["db", "typesense"]
    delete_missing: bool = False


class TypesenseStopwordSyncResult(BaseModel):
    name: str
    action: Literal["upserted", "deleted", "skipped", "error"]
    error: str | None = None


class TypesenseStopwordSyncResponse(BaseModel):
    source: Literal["db", "typesense"]
    results: list[TypesenseStopwordSyncResult]
    total_upserted: int = 0
    total_deleted: int = 0
    total_errors: int = 0