
from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.models.categories import CategoryResponse
from app.models.mixins import AbsoluteUrlsMixin


class RoomProductSortMixin(BaseModel):
    """Готовое `sort_by` для Typesense-выдачи товаров комнаты (NEC-486).

    Порядок внутри комнаты задаётся полем room_rank_<room_id>, которое зависит от
    приоритета категорий именно в этой комнате. Клиент не собирает имя поля сам:
    формула сортировки может поменяться без релиза приложения.
    """

    id: int

    @computed_field
    @property
    def product_sort_by(self) -> str:
        return f"room_rank_{self.id}:asc, feed_rank:asc"


class RoomBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    sort_order: int = 0

class RoomCreate(RoomBase):
    pass

class RoomUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    sort_order: int | None = None

class RoomReorderItem(BaseModel):
    id: int
    sort_order: int

class RoomListResponse(AbsoluteUrlsMixin, RoomProductSortMixin, RoomBase):
    image_url: str | None = None
    thumbnail_url: str | None = None
    model_config = ConfigDict(from_attributes=True)

class RoomResponse(AbsoluteUrlsMixin, RoomProductSortMixin, RoomBase):
    image_url: str | None = None
    thumbnail_url: str | None = None
    categories: list[CategoryResponse] = []

    model_config = ConfigDict(from_attributes=True)


class RoomCategoryBatchRequest(BaseModel):
    category_ids: list[int] = Field(..., min_length=1, max_length=200)


class RoomCategorySetRequest(BaseModel):
    category_ids: list[int] = Field(..., max_length=200)


class RoomCategoryIdsResponse(BaseModel):
    category_ids: list[int]


class RoomCategoryReorderItem(BaseModel):
    """Приоритет одной категории внутри комнаты: меньше sort_order — выше в выдаче."""

    category_id: int
    sort_order: int
