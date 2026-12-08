from typing import Literal

from pydantic import BaseModel, Field


class McpCategoryItem(BaseModel):
    id: int
    name: str
    parent_id: int | None = None
    path: str
    is_leaf: bool
    direct_product_count: int = 0
    subtree_product_count: int = 0
    subcategories: list["McpCategoryItem"] = Field(default_factory=list)


class McpCatalogResponse(BaseModel):
    categories: list[McpCategoryItem]


class McpProductItem(BaseModel):
    id: int
    name: str
    brand: str | None = None
    description: str | None = None
    attributes: dict[str, str] = Field(default_factory=dict)
    image_url: str | None = None
    category_id: int
    category_path: str


class McpLinkedRoom(BaseModel):
    id: int
    name: str


class McpCategoryInspectResponse(BaseModel):
    category: McpCategoryItem
    attributes: list[str] = Field(default_factory=list)
    sample_products: list[McpProductItem] = Field(default_factory=list)
    linked_rooms: list[McpLinkedRoom] = Field(default_factory=list)


class McpCategoryProductsResponse(BaseModel):
    items: list[McpProductItem]
    total: int
    limit: int
    offset: int
    next_offset: int | None = None


class McpRoomCategory(BaseModel):
    id: int
    name: str
    path: str
    subtree_product_count: int = 0


class McpRoomItem(BaseModel):
    id: int
    name: str
    sort_order: int = 0
    image_url: str | None = None
    thumbnail_url: str | None = None
    categories: list[McpRoomCategory] = Field(default_factory=list)
    effective_product_count: int = 0


class McpRoomsResponse(BaseModel):
    rooms: list[McpRoomItem]


class McpRoomCategoriesResponse(BaseModel):
    room: McpRoomItem
    category_ids: list[int]


class McpRoomCategoryPreviewRequest(BaseModel):
    operation: Literal["set", "add", "remove"]
    category_ids: list[int] = Field(..., max_length=200)


class McpProductImpact(BaseModel):
    before: int
    after: int
    added: int
    removed: int


class McpRoomCategoryChangeResponse(BaseModel):
    ok: bool = True
    operation: Literal["set", "add", "remove"]
    room_id: int
    before: list[int]
    after: list[int]
    added: list[int]
    removed: list[int]
    already_present: list[int] = Field(default_factory=list)
    not_present: list[int] = Field(default_factory=list)
    product_impact: McpProductImpact
    warnings: list[str] = Field(default_factory=list)
    sync_scheduled: bool = False
