from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, computed_field


# --- Product Schemas ---
# --- Product Group Schemas ---
class ProductGroupBase(BaseModel):
    category_id: int = Field(..., ge=1)
    is_active: bool = True

class ProductGroupCreate(ProductGroupBase):
    company_id: int | None = None # Optional in request, inferred from user token

class ProductGroupUpdate(BaseModel):
    category_id: int | None = Field(None, ge=1)
    is_active: bool | None = None


class VariationAttributeItem(BaseModel):
    """Ось вариации группы товаров."""
    attribute_id: int
    attribute_name: str


class VariationAttributeAdd(BaseModel):
    attribute_id: int


class VariationAttributesBulkSet(BaseModel):
    attribute_ids: list[int] = Field(..., min_length=0)


class ProductGroupResponse(ProductGroupBase):
    id: int
    category_id: int | None = None
    company_id: int
    created_at: datetime
    updated_at: datetime | None = None
    variation_attributes: list[VariationAttributeItem] = []
    # Кто поставил категорию: папка выгрузки или человек (миграция 170).
    category_source: Literal["import", "manual"] = "import"
    # Папка выгрузки нужна только чтобы ответить «следует ли товар за папкой».
    # Сам ключ — внутренняя деталь фида, наружу не отдаётся.
    source_category_norm: str | None = Field(default=None, exclude=True)

    @computed_field
    @property
    def from_import(self) -> bool:
        """У товара есть папка выгрузки, за которой может следовать категория.

        Не «у группы есть ключ импорта»: ключ получает и товар, заведённый в
        кабинете и загруженный файлом выгрузки, и товар с категорией номером
        `[#id]`. Папки у них нет, и карточка предлагала им «Брать из выгрузки»,
        а кнопка снимала категорию — брать её было неоткуда.
        """
        return self.source_category_norm is not None


