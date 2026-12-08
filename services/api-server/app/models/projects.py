from datetime import datetime
from enum import Enum, StrEnum  # ProjectType использует str, Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.models.mixins import AbsoluteUrlsMixin

# Фотографий в одном проекте. Одно место для трёх проверок: тело запроса на
# привязку, лимит в репозитории и текст ошибки в сервисе.
MAX_PROJECT_IMAGES = 20
# Файлов планировок в одном проекте — то же число, что у фото, и та же причина
# держать его в одном месте: тело привязки, лимит в репозитории, текст ошибки.
MAX_PROJECT_PLANS = 20

# --- Enums ---

class ProjectType(str, Enum):
    DESIGN_PROJECT = "design_project"
    ARCHITECTURAL_SOLUTION = "architectural_solution"
    LANDSCAPE_PROJECT = "landscape_project"


# --- Nested response schemas ---

class ProjectObjectType(StrEnum):
    """Тип объекта проекта — раздел подборок."""
    APARTMENT = "apartment"
    HOUSE = "house"
    COMMERCIAL = "commercial"
    OTHER = "other"


class ProjectRealization(StrEnum):
    """Реализован ли проект или существует только на бумаге."""
    REALIZED = "realized"
    CONCEPT = "concept"


class ProjectObjectFields(BaseModel):
    """Сведения об объекте: город, ЖК, площадь, комнаты, тип, статус.

    Все необязательны. В правке явно присланный null стирает значение, а
    неприсланное поле не трогается — поэтому сервис читает `model_fields_set`.
    Город объекта — не город автора. ЖК берётся из справочника
    `/residential-complexes`; если город не прислан, он берётся у ЖК.
    """
    object_city_id: int | None = Field(None, ge=1, description="Город объекта (ID из /cities)")
    residential_complex_id: int | None = Field(
        None, ge=1, description="Жилой комплекс (ID из /residential-complexes)"
    )
    area_m2: float | None = Field(None, gt=0, le=100000, description="Площадь объекта, м²")
    rooms_count: int | None = Field(None, ge=0, le=50, description="Число комнат, 0 — студия")
    object_type: ProjectObjectType | None = Field(None, description="apartment | house | commercial | other")
    realization: ProjectRealization | None = Field(None, description="realized | concept")


class ProjectPlaceRef(BaseModel):
    """Город или ЖК объекта в карточке проекта."""
    id: int
    name: str


class ProjectImageItem(AbsoluteUrlsMixin, BaseModel):
    """Изображение проекта"""
    id: int
    image_url: str
    thumbnail_url: str
    sort_order: int


class ProjectSpecialistCard(AbsoluteUrlsMixin, BaseModel):
    """Краткая карточка специалиста, вложенная в проект"""
    id: int
    full_name: str
    role: str
    avatar: str | None = None
    avatar_thumbnail: str | None = None
    is_verified: bool
    experience_years: int = 0
    specializations: list[str] = Field(default_factory=list)


class ProjectAttributeItem(BaseModel):
    """Значение атрибута конкретного проекта"""
    type_id: int
    type_name: str
    value: str


class ProjectProductItem(AbsoluteUrlsMixin, BaseModel):
    """Краткая карточка товара, используемого в проекте"""
    id: int
    name: str
    sku: str | None = None
    price: float | None = None
    old_price: float | None = None
    discount_percent: int | None = None
    # Скидка компании (NEC-612): price уже снижена, поля ниже — для плашки.
    price_before_company_discount: float | None = None
    company_discount_percent: int | None = None
    company_discount_ends_at: datetime | None = None
    unit: str
    thumbnail_url: str | None = None
    # Владелец товара: по нему админский редактор ведёт на карточку товара в
    # разделе компании, а не в каталог специалиста.
    company_id: int | None = None


# --- List response ---

class ProjectListItem(AbsoluteUrlsMixin, BaseModel):
    """Элемент списка проектов (для GET /projects/)"""
    id: int
    name: str
    type: ProjectType
    is_active: bool
    is_published: bool
    is_idea: bool
    specialist_id: int | None = None
    author_name: str | None = None
    created_by_admin: bool = False
    created_at: datetime
    thumbnail_url: str | None = None
    specialist_name: str | None = None


class ProjectListResponse(BaseModel):
    """Ответ с пагинацией для списка проектов"""
    items: list[ProjectListItem]
    total: int
    page: int
    page_size: int


# --- Detail response ---

class ProjectDetailResponse(BaseModel):
    """Полная карточка проекта (для GET /projects/{id})"""
    id: int
    share_url: str | None = None
    name: str
    description: str | None = None
    type: ProjectType
    is_active: bool
    is_published: bool
    is_idea: bool
    specialist_id: int | None = None
    author_name: str | None = None
    created_by_admin: bool = False
    specialist: ProjectSpecialistCard | None = None
    created_at: datetime
    updated_at: datetime
    attributes: list[ProjectAttributeItem] = Field(default_factory=list)
    technologies: list[str] = Field(default_factory=list)
    products: list[ProjectProductItem] = Field(default_factory=list)
    images: list[ProjectImageItem] = Field(default_factory=list)
    # Объект («паутина», этап 0): для подборок по городу и ЖК.
    object_city: ProjectPlaceRef | None = None
    residential_complex: ProjectPlaceRef | None = None
    area_m2: float | None = None
    rooms_count: int | None = None
    object_type: ProjectObjectType | None = None
    realization: ProjectRealization | None = None


# --- Request schemas: Project write ---

class ProjectCreate(ProjectObjectFields):
    """Тело запроса для создания проекта специалистом.
    Новый проект всегда создаётся как черновик (is_published=False).
    is_active управляется только админом.
    """
    name: str = Field(..., min_length=1, max_length=255, description="Название проекта")
    description: str | None = Field(None, description="Описание проекта")
    type: ProjectType = Field(..., description="Тип: design_project | architectural_solution | landscape_project")
    is_idea: bool = Field(False, description="Является ли проект идеей")
    technologies: list[str] = Field(default_factory=list, description="Технологии и материалы")


class ProjectAdminCreate(ProjectObjectFields):
    """Тело запроса для создания проекта администратором."""
    name: str = Field(..., min_length=1, max_length=255, description="Название проекта")
    description: str | None = Field(None, description="Описание проекта")
    type: ProjectType = Field(..., description="Тип: design_project | architectural_solution | landscape_project")
    is_active: bool = Field(True, description="Активен ли проект (только админ)")
    is_published: bool = Field(False, description="Опубликован ли проект")
    specialist_id: int | None = Field(None, ge=1, description="ID специалиста-владельца")
    author_name: str | None = Field(None, min_length=1, max_length=200)
    is_idea: bool = Field(True, description="Системный признак сборочного интерьера")
    technologies: list[str] = Field(default_factory=list, description="Технологии и материалы")
    product_ids: list[int] = Field(default_factory=list, description="Товары сборочного интерьера")

    @model_validator(mode="after")
    def _require_author_for_editorial(self) -> "ProjectAdminCreate":
        if self.specialist_id is None and not (self.author_name or "").strip():
            raise ValueError("Укажите имя автора интерьера")
        return self


class ProjectUpdate(ProjectObjectFields):
    """Тело запроса для частичного обновления проекта специалистом.
    Специалист может менять название, описание, тип и публикацию.
    is_active недоступен — только через админа.
    """
    name: str | None = Field(None, min_length=1, max_length=255, description="Название проекта")
    description: str | None = Field(None, description="Описание проекта")
    type: ProjectType | None = Field(None, description="Тип: design_project | architectural_solution | landscape_project")
    is_published: bool | None = Field(None, description="Опубликовать / снять с публикации")
    technologies: list[str] | None = Field(None, description="Технологии и материалы")


class ProjectAdminUpdate(ProjectObjectFields):
    """Тело запроса для частичного обновления проекта администратором."""
    name: str | None = Field(None, min_length=1, max_length=255, description="Название проекта")
    description: str | None = Field(None, description="Описание проекта")
    type: ProjectType | None = Field(None, description="Тип: design_project | architectural_solution | landscape_project")
    is_active: bool | None = Field(None, description="Активен ли проект (только админ)")
    is_published: bool | None = Field(None, description="Опубликован ли проект")
    is_idea: bool | None = Field(None, description="Является ли проект идеей")
    specialist_id: int | None = Field(None, ge=1, description="ID специалиста-владельца")
    author_name: str | None = Field(None, min_length=1, max_length=200)
    technologies: list[str] | None = Field(None, description="Технологии и материалы")


# --- Request schemas: Products ---

class ProjectProductsAdd(BaseModel):
    """Тело запроса для добавления товаров в проект"""
    product_ids: list[int] = Field(..., min_length=1, description="Список ID товаров для добавления")


class ProjectProductsSet(BaseModel):
    """Тело запроса для полной замены списка товаров в проекте"""
    product_ids: list[int] = Field(default_factory=list, description="Полный список ID товаров для проекта")


class ProjectProductsAddResponse(BaseModel):
    """Ответ при добавлении товаров в проект"""
    ok: bool
    added: int


# --- Request schemas: Attributes ---

class ProjectAttributeSetItem(BaseModel):
    """Один атрибут для установки в проект"""
    type_id: int = Field(..., ge=1, description="ID типа атрибута")
    value: str = Field(..., min_length=1, description="Значение атрибута")


class ProjectAttributesSet(BaseModel):
    """Тело запроса для полной замены атрибутов проекта"""
    attributes: list[ProjectAttributeSetItem] = Field(
        ..., description="Новый полный набор атрибутов"
    )


# --- Request schemas: Images ---

class ProjectImageReorderItem(BaseModel):
    """Один элемент списка переупорядочивания изображений"""
    id: int = Field(..., gt=0)
    sort_order: int = Field(..., ge=0)


class ProjectImagesReorder(BaseModel):
    """Тело запроса для переупорядочивания изображений проекта"""
    images: list[ProjectImageReorderItem] = Field(..., min_length=1)


class ProjectImageFile(BaseModel):
    """Загруженное фото, ещё не привязанное к проекту: адреса оригинала и превью."""
    image_url: str
    thumbnail_url: str


class ProjectImagesAttach(BaseModel):
    """Тело запроса для привязки заранее загруженных фото к проекту (в этом порядке)."""
    images: list[ProjectImageFile] = Field(..., min_length=1, max_length=MAX_PROJECT_IMAGES)


class ProjectImageRotate(BaseModel):
    """Тело запроса для поворота изображения вправо (по часовой)."""
    degrees: Literal[90, 180, 270] = Field(
        ..., description="Угол поворота по часовой стрелке: 90, 180 или 270"
    )


# --- Attribute types schemas ---

class AttributeTypeResponse(BaseModel):
    """Тип атрибута проекта"""
    id: int
    name: str
    sort_order: int


class AttributeTypeCreate(BaseModel):
    """Тело запроса для создания типа атрибута"""
    name: str = Field(..., min_length=1, max_length=255, description="Название типа атрибута")
    sort_order: int = Field(0, ge=0, description="Порядок сортировки")


class AttributeTypeUpdate(BaseModel):
    """Тело запроса для частичного обновления типа атрибута"""
    name: str | None = Field(None, min_length=1, max_length=255, description="Название типа атрибута")
    sort_order: int | None = Field(None, ge=0, description="Порядок сортировки")


# --- Plan schemas ---

class ProjectPlanItem(AbsoluteUrlsMixin, BaseModel):
    """Планировка/чертёж проекта"""
    id: int
    file_url: str
    thumbnail_url: str | None = None
    file_name: str
    content_type: str
    sort_order: int


PlanContentType = Literal["image/jpeg", "image/png", "image/webp", "application/pdf"]


class ProjectPlanFile(BaseModel):
    """Загруженная планировка, ещё не привязанная к проекту.

    У изображения есть превью, у PDF — нет (`thumbnail_url: null`).
    """
    file_url: str
    thumbnail_url: str | None = None
    file_name: str = Field(..., min_length=1, max_length=255)
    content_type: PlanContentType


class ProjectPlansAttach(BaseModel):
    """Тело запроса для привязки заранее загруженных планировок (в этом порядке)."""
    plans: list[ProjectPlanFile] = Field(..., min_length=1, max_length=MAX_PROJECT_PLANS)


class ProjectPlansReorder(BaseModel):
    """Тело запроса для переупорядочивания планировок"""
    plans: list[ProjectImageReorderItem] = Field(..., min_length=1)

