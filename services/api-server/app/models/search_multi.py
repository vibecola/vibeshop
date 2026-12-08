"""DTO общего поиска через api-server (docs/mobile-search-api.md).

Тело повторяет `multi_search` Typesense — список веток, — чтобы приложение
слало почти то же, что слало в Typesense. Две разницы: товарная ветка
структурная (`ProductSearchRequest`, docs/mobile-products-search-api.md), а у
остальных параметры — по списку тех, что приложение реально шлёт: лишний ключ —
422, а не параметр Typesense, о котором сервер не подумал.

`filter_by` приходит строкой и пропускается как есть: сервер ищет эти ветки
scoped-ключом с вшитым `is_public:true` (services/search_multi/typesense.py).
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.feed_products import INT32_MAX
from app.models.product_search import MAX_PAGE, ProductSearchRequest

# Потолок per_page в Typesense.
MAX_PER_PAGE = 250
MAX_SEARCHES = 8

_PRESETS = {
    "companies": "mobile_search_companies",
    "specialists": "mobile_search_experts",
    "projects": "mobile_search_projects",
}

_Text = Annotated[str, Field(max_length=2000)]
_CityId = Annotated[int, Field(ge=1, le=INT32_MAX)]


class ProductsBranch(ProductSearchRequest):
    collection: Literal["products"]


class _TypesenseBranch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    collection: str
    preset: str | None = Field(None, max_length=100)
    q: str = Field("", max_length=512)
    filter_by: _Text | None = None
    page: int = Field(1, ge=1, le=MAX_PAGE)
    per_page: int = Field(20, ge=1, le=MAX_PER_PAGE)

    @model_validator(mode="after")
    def _preset_belongs_to_collection(self) -> _TypesenseBranch:
        if self.preset is not None and self.preset != _PRESETS[self.collection]:
            raise ValueError(f"preset: для {self.collection} допустим только {_PRESETS[self.collection]}")
        return self


class CompaniesBranch(_TypesenseBranch):
    collection: Literal["companies"]
    # Город — числом, как у товарной ветки: условие «этот город или вся Россия»
    # сервер собирает сам. Строкой приложение собирало `city_ids:=[N]` и теряло
    # компании, работающие по всей России (на проде 28 из 43).
    city_id: _CityId | None = None


class PassthroughBranch(_TypesenseBranch):
    collection: Literal["specialists", "projects"]
    sort_by: _Text | None = None
    facet_by: _Text | None = None
    max_facet_values: int | None = Field(None, ge=1, le=1000)
    include_fields: _Text | None = None


SearchBranch = Annotated[ProductsBranch | CompaniesBranch | PassthroughBranch, Field(discriminator="collection")]


class MultiSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    searches: list[SearchBranch] = Field(min_length=1, max_length=MAX_SEARCHES)
