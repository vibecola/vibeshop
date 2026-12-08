
from datetime import datetime

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.mixins import AbsoluteUrlsMixin


# --- Category Schemas ---
class CategoryBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    parent_id: int | None = None
    sort_order: int = 0
    icon: str | None = Field(
        None,
        max_length=100,
        description="Название иконки Material Symbols (например, 'home', 'category')",
    )

    @field_validator("parent_id", mode="before")
    @classmethod
    def normalize_parent_id(cls, v):
        return None if v == 0 else v

class CategoryCreate(CategoryBase):
    pass

class CategoryUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    parent_id: int | None = None
    sort_order: int | None = None
    icon: str | None = Field(None, max_length=100)

    @field_validator("parent_id", mode="before")
    @classmethod
    def normalize_parent_id(cls, v):
        return None if v == 0 else v

class CatalogImageFile(BaseModel):
    """Картинка категории или снимок комнаты, загруженные до сохранения формы.

    Отдаётся ручкой загрузки без записи в БД и присылается обратно ручкой
    привязки: так файл уезжает в бакет сразу при выборе, а карточка меняется
    только по «Сохранить» — в том числе у новой, у которой id ещё нет.
    """
    image_url: str = Field(..., max_length=1000)
    thumbnail_url: str = Field(..., max_length=1000)


class CategoryAttributeUpdate(BaseModel):
    sort_order: int = Field(..., description="Порядок сортировки")

class CategoryReorderItem(BaseModel):
    id: int
    sort_order: int

class CategoryTreeItem(AbsoluteUrlsMixin, BaseModel):
    id: int
    name: str
    parent_id: int | None = None
    sort_order: int = 0
    image_url: str | None = None
    thumbnail_url: str | None = None
    icon: str | None = None
    is_verified: bool = True
    product_count: int = 0
    # Живые товары узла: как product_count, но без учёта публикации. Именно они
    # держат категорию при удалении. Ноль по умолчанию нужен ответам из
    # прогретого до этого поля кеша каталога.
    live_product_count: int = 0
    subcategories: list['CategoryTreeItem'] | None = []

class CategoryResponse(CategoryBase):
    id: int
    subcategories: list['CategoryResponse'] | None = None


# --- Category Suggestion Schemas ---

class CategorySuggestItem(BaseModel):
    """Один элемент в запросе предложения категории."""
    name: str = Field(..., min_length=1, max_length=255)
    parent_id: int | None = Field(None, description="ID существующей родительской категории")
    parent_index: int | None = Field(None, description="Индекс родителя в этом же массиве (для пакетного создания)")

    @field_validator("name", mode="before")
    @classmethod
    def normalize_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            return v
        if v.isupper():
            return v.capitalize()
        return v[0].upper() + v[1:]

    @model_validator(mode="after")
    def check_parent_refs(self):
        if self.parent_id is not None and self.parent_index is not None:
            raise ValueError("Нельзя указать одновременно parent_id и parent_index")
        return self


class CategorySuggestRequest(BaseModel):
    """Запрос на предложение одной или нескольких категорий."""
    categories: list[CategorySuggestItem] = Field(..., min_length=1, max_length=10)


class CategorySuggestionResponse(BaseModel):
    """Ответ с предложенной категорией (для списка неверифицированных)."""
    id: int
    name: str
    slug: str
    parent_id: int | None = None
    is_verified: bool = False
    suggested_by_company_id: int | None = None
    company_name: str | None = None
    created_at: datetime | None = None


class CategoryApproveRequest(BaseModel):
    """Запрос на одобрение категории с опциональным переносом в другое место каталога."""
    parent_id: int | None = Field(
        None,
        description="Новый родитель категории. Если не указан — оставить parent_id без изменений",
    )

    @field_validator("parent_id", mode="before")
    @classmethod
    def normalize_parent_id(cls, v):
        return None if v == 0 else v


class CategoryRejectRequest(BaseModel):
    """Запрос на отклонение категории с перенаправлением товаров."""
    redirect_to_category_id: int = Field(..., description="ID категории, куда перенести товары")


class CategoryRejectAndCreateRequest(BaseModel):
    """Запрос на отклонение категории с созданием новой и перенаправлением товаров."""
    name: str = Field(..., min_length=1, max_length=255, description="Название новой категории")
    parent_id: int | None = Field(None, description="ID родительской категории для новой")
    sort_order: int = Field(0, description="Порядок сортировки новой категории")

    @field_validator("parent_id", mode="before")
    @classmethod
    def normalize_parent_id(cls, v):
        return None if v == 0 else v


# --- Category Merge / Audit Schemas ---

class CategoryMergeRequest(BaseModel):
    """Запрос на объединение категории в целевую (товары переезжают в target)."""
    target_id: int = Field(..., gt=0, description="ID категории, в которую объединяем")


class CategoryMergeRevertRequest(BaseModel):
    """Откат объединения. Если задан target_id — товары уходят туда, иначе возвращаются в источник."""
    target_id: int | None = Field(
        None,
        gt=0,
        description="Опц. третья категория для перенаправления вместо возврата в источник",
    )


class CategoryMergeResponse(BaseModel):
    id: int
    # Источника активного объединения в дереве нет — id и имя хранит запись.
    source_id: int
    target_id: int
    source_name: str | None = None
    target_name: str | None = None
    performed_by: str
    performed_at: datetime
    status: str  # active | reverted
    products_moved: int = 0


class CategoryAuditEntry(BaseModel):
    """Одна запись ленты аудита каталога (для фронтенда)."""
    id: int
    action: str
    category_id: int | None = None
    category_name: str | None = None
    actor: str
    details: dict | None = None
    created_at: datetime | None = None
