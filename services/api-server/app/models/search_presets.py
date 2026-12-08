"""Pydantic-модели пресетов поиска Typesense.

Валидация здесь — не косметика: Typesense принимает битый пресет молча
(рассинхрон весов, несуществующее поле → 404 на каждом поиске), поэтому ловим
на входе. Схему коллекций берём из setup_collections.COLLECTIONS — единственный
источник правды о полях.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, model_validator

from app.typesense.setup_collections import COLLECTIONS

# Индекс: имя коллекции -> {имя поля -> field-dict}
_SCHEMA_FIELDS: dict[str, dict[str, dict]] = {
    c["name"]: {f["name"]: f for f in c["fields"]} for c in COLLECTIONS
}


class SearchPresetValue(BaseModel):
    """Тело поискового запроса Typesense (значение пресета).

    extra='allow' — Typesense знает больше параметров, чем мы валидируем; лишние
    пропускаем как есть. Валидируем только то, что ломается молча.
    """

    model_config = ConfigDict(extra="allow")

    collection: str
    query_by: str
    query_by_weights: str | None = None
    sort_by: str | None = None
    facet_by: str | None = None
    filter_by: str | None = None
    per_page: int | None = None

    @model_validator(mode="after")
    def _validate_against_schema(self) -> "SearchPresetValue":
        schema = _SCHEMA_FIELDS.get(self.collection)
        if schema is None:
            raise ValueError(
                f"Неизвестная коллекция '{self.collection}'. "
                f"Допустимые: {sorted(_SCHEMA_FIELDS)}"
            )

        qb = [f for f in self.query_by.split(",") if f]
        if self.query_by_weights is not None:
            qw = [w for w in self.query_by_weights.split(",") if w]
            if len(qb) != len(qw):
                raise ValueError(
                    f"query_by ({len(qb)} полей) и query_by_weights ({len(qw)} весов) "
                    "не совпадают по длине — Typesense примет молча, а веса поедут"
                )

        for field in qb:
            # attr_* материализуются из динамического attr_.* по документам
            if field.startswith("attr_"):
                if "attr_.*" not in schema:
                    raise ValueError(
                        f"query_by поле '{field}' требует attr_.* в схеме "
                        f"коллекции '{self.collection}'"
                    )
                continue
            if field not in schema:
                raise ValueError(
                    f"query_by поле '{field}' отсутствует в схеме коллекции "
                    f"'{self.collection}'"
                )

        for field in (self.facet_by or "").split(","):
            if field and schema.get(field, {}).get("facet") is not True:
                raise ValueError(
                    f"facet_by поле '{field}' не помечено facet в схеме коллекции "
                    f"'{self.collection}'"
                )
        return self


class SearchPresetUpsert(BaseModel):
    """Тело PUT /admin/typesense/presets/{name}."""

    value: SearchPresetValue


class SearchPresetRow(BaseModel):
    """Пресет как он лежит в БД (для GET-ответов)."""

    name: str
    value: dict[str, Any]
    in_db: bool = True
    in_typesense: bool | None = None
    values_match: bool | None = None


class SearchPresetListResponse(BaseModel):
    presets: list[SearchPresetRow]


class PresetSyncResult(BaseModel):
    """Постатейный результат resync/import."""

    name: str
    action: str  # "upserted" | "deleted" | "skipped" | "error"
    error: str | None = None


class PresetSyncResponse(BaseModel):
    results: list[PresetSyncResult]
    total_upserted: int = 0
    total_deleted: int = 0
    total_errors: int = 0
