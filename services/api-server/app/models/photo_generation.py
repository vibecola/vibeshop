from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.mixins import AbsoluteUrlsMixin
from app.models.rooms import RoomListResponse

PhotoGenerationMode = Literal["interior", "architecture"]
PhotoGenerationStatus = Literal["pending", "processing", "completed", "failed"]
PhotoGenerationType = Literal["redesign", "tryon", "text"]


class AdminPhotoGenerationItem(BaseModel):
    id: str
    generation_type: PhotoGenerationType
    status: PhotoGenerationStatus
    created_at: datetime
    thumbnail_url: str | None


class AdminPhotoGenerationPage(BaseModel):
    items: list[AdminPhotoGenerationItem]
    next_before_id: str | None


class AdminPhotoGenerationInput(BaseModel):
    role: Literal["source", "markup", "reference"]
    url: str


class AdminPhotoGenerationTryonProduct(BaseModel):
    product_id: int
    name: str | None
    image_url: str | None
    input_index: int | None


class AdminPhotoGenerationDetail(AdminPhotoGenerationItem):
    mode: PhotoGenerationMode | None
    prompt: str | None
    prompt_submitted: bool
    model: str | None
    inputs: list[AdminPhotoGenerationInput]
    inputs_complete: bool
    tryon_products: list[AdminPhotoGenerationTryonProduct]
    result_url: str | None
    result_deleted: bool
    error: str | None


class PhotoGenerationStyleResponse(BaseModel):
    id: int
    name: str
    slug: str
    sort_order: int
    image_url: str | None = None
    thumbnail_url: str | None = None

    model_config = ConfigDict(from_attributes=True)


class BuildingTypeResponse(BaseModel):
    id: int
    name: str
    slug: str
    sort_order: int
    image_url: str | None = None
    thumbnail_url: str | None = None

    model_config = ConfigDict(from_attributes=True)


class InteriorOptions(BaseModel):
    rooms: list[RoomListResponse]
    styles: list[PhotoGenerationStyleResponse]


class ArchitectureOptions(BaseModel):
    building_types: list[BuildingTypeResponse]
    facade_styles: list[PhotoGenerationStyleResponse]


class PhotoGenerationOptionsResponse(BaseModel):
    interior: InteriorOptions
    architecture: ArchitectureOptions


class BeforeAfterPhotoPublicResponse(BaseModel):
    before: str
    after: str

    @model_validator(mode="after")
    def make_urls_absolute(self) -> "BeforeAfterPhotoPublicResponse":
        # URL хранятся абсолютными — преобразование не требуется.
        return self


class BeforeAfterPhotoAdminResponse(BeforeAfterPhotoPublicResponse):
    id: int
    sort_order: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class PhotoGenerationPresetPublicResponse(BaseModel):
    id: int
    mode: PhotoGenerationMode
    room_id: int | None = None
    style_id: int
    building_type_id: int | None = None
    photo: str
    thumbnail: str | None = None

    @model_validator(mode="after")
    def make_urls_absolute(self) -> "PhotoGenerationPresetPublicResponse":
        # URL хранятся абсолютными — преобразование не требуется.
        return self


class PhotoGenerationPresetAdminResponse(PhotoGenerationPresetPublicResponse):
    sort_order: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class PhotoGenerationProjectPublicResponse(BaseModel):
    id: int
    photo: str

    @model_validator(mode="after")
    def make_urls_absolute(self) -> "PhotoGenerationProjectPublicResponse":
        # URL хранятся абсолютными — преобразование не требуется.
        return self


class PhotoGenerationProjectAdminResponse(PhotoGenerationProjectPublicResponse):
    sort_order: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class PhotoGenerationBeforeAfterPageResponse(BaseModel):
    photos: list[BeforeAfterPhotoPublicResponse]
    presets: list[PhotoGenerationPresetPublicResponse]
    projects: list[PhotoGenerationProjectPublicResponse]


class Box(BaseModel):
    """Нормализованная (0..1) прямоугольная область на фото."""
    x: float = Field(..., ge=0, le=1)
    y: float = Field(..., ge=0, le=1)
    w: float = Field(..., gt=0, le=1)
    h: float = Field(..., gt=0, le=1)

    @model_validator(mode="after")
    def validate_within_bounds(self) -> "Box":
        if self.x + self.w > 1 or self.y + self.h > 1:
            raise ValueError("box выходит за пределы фото (0..1)")
        return self


# Сколько входных изображений модель принимает за один запрос. Лишнее она не
# обрезает, а валит задачу целиком — уже после резерва баланса и похода к
# провайдеру, — поэтому считаем картинки до того, как заявка создана:
#   redesign/text — фото пользователя + по картинке на каждый РАЗНЫЙ товар;
#   tryon         — чистое фото + фото с рамками + по картинке на каждый РАЗНЫЙ
#                   товар (товар в нескольких рамках показываем модели один раз).
PHOTO_GENERATION_MAX_INPUT_IMAGES = 10
MAX_REDESIGN_PRODUCTS = PHOTO_GENERATION_MAX_INPUT_IMAGES - 1
MAX_TRYON_PRODUCTS = PHOTO_GENERATION_MAX_INPUT_IMAGES - 2


class Placement(BaseModel):
    """Привязка товара к области на фото для примерки."""
    product_id: int = Field(..., ge=1)
    box: Box


class PhotoGenerationRequestCreate(BaseModel):
    generation_type: Literal["redesign", "tryon", "text"] = "redesign"
    mode: PhotoGenerationMode | None = None
    room_id: int | None = Field(None, ge=1)
    building_type_id: int | None = Field(None, ge=1)
    style_id: int | None = Field(None, ge=1)
    product_ids: list[int] = Field(default_factory=list)
    placements: list[Placement] = Field(default_factory=list, max_length=10)
    folder_id: int | None = Field(None, ge=1)
    prompt: str | None = Field(None, max_length=2000)
    # Измеренные размеры комнаты в метрах (необязательны): дают модели
    # абсолютный масштаб. Длина и ширина имеют смысл только парой.
    room_length_m: float | None = Field(None, ge=0.5, le=50)
    room_width_m: float | None = Field(None, ge=0.5, le=50)
    room_height_m: float | None = Field(None, ge=1.5, le=10)
    idempotency_key: str = Field(..., min_length=8, max_length=160)

    @property
    def has_room_dimensions(self) -> bool:
        return (
            self.room_length_m is not None
            or self.room_width_m is not None
            or self.room_height_m is not None
        )

    @model_validator(mode="after")
    def validate_room_dimensions(self) -> "PhotoGenerationRequestCreate":
        if (self.room_length_m is None) != (self.room_width_m is None):
            raise ValueError("room_length_m and room_width_m must be sent together")
        if not self.has_room_dimensions:
            return self
        if self.generation_type == "text":
            raise ValueError("room dimensions are not allowed for text generation")
        if self.mode == "architecture":
            raise ValueError("room dimensions are not allowed for architecture mode")
        return self

    @model_validator(mode="after")
    def normalize_prompt(self) -> "PhotoGenerationRequestCreate":
        if self.prompt is not None:
            self.prompt = self.prompt.strip() or None
        return self

    @model_validator(mode="after")
    def validate_by_type(self) -> "PhotoGenerationRequestCreate":
        gt = self.generation_type
        if gt == "redesign":
            if self.mode is None:
                raise ValueError("mode is required for redesign")
            if self.style_id is None:
                raise ValueError("style_id is required for redesign")
            if self.mode == "interior":
                if self.room_id is None:
                    raise ValueError("room_id is required for interior mode")
                if self.building_type_id is not None:
                    raise ValueError("building_type_id must be null for interior mode")
            if self.mode == "architecture":
                if self.building_type_id is None:
                    raise ValueError("building_type_id is required for architecture mode")
                if self.room_id is not None:
                    raise ValueError("room_id must be null for architecture mode")
            if self.placements:
                raise ValueError("placements are not allowed for redesign")
            self._check_product_count(self.product_ids, MAX_REDESIGN_PRODUCTS)
        elif gt == "tryon":
            if not self.placements:
                raise ValueError("placements are required for tryon")
            for field in ("mode", "room_id", "building_type_id", "style_id"):
                if getattr(self, field) is not None:
                    raise ValueError(f"{field} must be null for tryon")
            if self.product_ids:
                raise ValueError("use placements, not product_ids, for tryon")
            if self.prompt is not None:
                raise ValueError("prompt is not allowed for tryon")
            self._check_product_count(
                [p.product_id for p in self.placements], MAX_TRYON_PRODUCTS
            )
        elif gt == "text":
            if self.prompt is None:
                raise ValueError("prompt is required for text generation")
            for field in ("mode", "room_id", "building_type_id", "style_id"):
                if getattr(self, field) is not None:
                    raise ValueError(f"{field} must be null for text generation")
            if self.placements:
                raise ValueError("placements are not allowed for text generation")
            self._check_product_count(self.product_ids, MAX_REDESIGN_PRODUCTS)
        return self

    @staticmethod
    def _check_product_count(product_ids: list[int], limit: int) -> None:
        if len(set(product_ids)) > limit:
            raise ValueError(
                f"too many products: at most {limit} different products per request"
            )


class PhotoGenerationAcceptedResponse(BaseModel):
    id: int
    status: PhotoGenerationStatus
    message: str


class GeneratedPhotoResponse(AbsoluteUrlsMixin, BaseModel):
    id: int
    generation_job_id: int
    folder_id: int | None = None
    image_url: str
    thumbnail_url: str | None = None
    source_url: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class GeneratedPhotoListResponse(BaseModel):
    items: list[GeneratedPhotoResponse]
    total: int
    page: int
    page_size: int


class PhotoGenerationJobResultResponse(AbsoluteUrlsMixin, BaseModel):
    image_url: str
    thumbnail_url: str | None = None


class PhotoGenerationJobStatusResponse(BaseModel):
    status: PhotoGenerationStatus
    result: PhotoGenerationJobResultResponse | None = None
    # Только у status=failed: false — провайдер отказал по существу (запрос
    # отвергнут, модерация, нет входных картинок), и новая заявка с тем же
    # содержимым упадёт так же. null — задача не провалена или провалена до
    # появления признака; клиент тогда вправе повторить.
    retryable: bool | None = None

    model_config = ConfigDict(from_attributes=True)


class PhotoGenerationPriceResponse(BaseModel):
    price: int


class PhotoGenerationPriceAdminResponse(BaseModel):
    price: int
    updated_by: int | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PhotoGenerationPriceUpdateRequest(BaseModel):
    price: int = Field(..., ge=0, le=1_000_000)


class PromptTemplateCreateRequest(BaseModel):
    scope: Literal["interior", "architecture"]
    room_id: int | None = Field(None, ge=1)
    building_type_id: int | None = Field(None, ge=1)
    style_id: int = Field(..., ge=1)
    prompt: str = Field(..., min_length=1, max_length=4000)
    is_active: bool = True

    @model_validator(mode="after")
    def validate_scope_payload(self) -> "PromptTemplateCreateRequest":
        if self.prompt.strip() == "":
            raise ValueError("prompt не может быть пустым")
        self.prompt = self.prompt.strip()
        if self.scope == "interior":
            if self.room_id is None:
                raise ValueError("room_id обязателен для interior")
            if self.building_type_id is not None:
                raise ValueError("building_type_id должен быть пустым для interior")
        else:  # architecture
            if self.building_type_id is None:
                raise ValueError("building_type_id обязателен для architecture")
            if self.room_id is not None:
                raise ValueError("room_id должен быть пустым для architecture")
        return self


class PromptTemplateUpdateRequest(BaseModel):
    prompt: str | None = Field(None, min_length=1, max_length=4000)
    is_active: bool | None = None

    @model_validator(mode="after")
    def normalize(self) -> "PromptTemplateUpdateRequest":
        if self.prompt is not None:
            self.prompt = self.prompt.strip()
            if not self.prompt:
                raise ValueError("prompt не может быть пустым")
        return self


class PromptTemplateAdminResponse(BaseModel):
    id: int
    scope: str
    room_id: int | None = None
    building_type_id: int | None = None
    style_id: int
    prompt: str
    is_active: bool
    updated_by: int | None = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PromptSettingResponse(BaseModel):
    key: str
    value: str
    updated_by: int | None = None
    updated_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class PromptSettingUpdateRequest(BaseModel):
    value: str = Field(..., min_length=1, max_length=4000)

    @model_validator(mode="after")
    def normalize(self) -> "PromptSettingUpdateRequest":
        self.value = self.value.strip()
        if not self.value:
            raise ValueError("value не может быть пустым")
        return self


class PromptPartResponse(BaseModel):
    """Описание стиля, комнаты или типа здания, из которых собирается промпт.

    prompt = None — описание не задано: сервис подставит название из справочника.
    """

    kind: Literal["style", "room", "building_type"]
    ref_id: int
    name: str
    scope: str | None = None
    prompt: str | None = None
    updated_by: int | None = None
    updated_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class PromptPartUpdateRequest(BaseModel):
    # Пустая строка снимает описание: генерация вернётся к названию из справочника.
    prompt: str = Field(..., max_length=4000)

    @model_validator(mode="after")
    def normalize(self) -> "PromptPartUpdateRequest":
        self.prompt = self.prompt.strip()
        return self


class PhotoGenerationSettingsUpdateRequest(BaseModel):
    generation_enabled: bool = Field(
        ..., description="false — создание новых генераций отключено"
    )


class PhotoGenerationSettingsResponse(BaseModel):
    generation_enabled: bool
    updated_by: int | None = None
    updated_at: datetime | None = None


class PhotoGenerationBalanceResponse(BaseModel):
    balance: int
    reserved_balance: int
    available_balance: int
    # Минимальная сумма пополнения в копейках — чтобы экран пополнения
    # валидировал ввод, не запрашивая настройки отдельно.
    topup_min_kopecks: int
    # Рубильники: false — соответствующий эндпоинт ответит 503.
    topup_enabled: bool
    generation_enabled: bool


class PhotoGenerationAdminSetBalanceRequest(BaseModel):
    account_id: int = Field(..., ge=1)
    balance: int = Field(..., ge=0)
    reason: str | None = Field(None, max_length=500)


class PhotoGenerationAdminSetBalanceResponse(BaseModel):
    account_id: int
    previous_balance: int
    balance: int
    reserved_balance: int
    available_balance: int
    delta: int
    transaction_id: int | None = None


class PhotoGenerationGptunnelBalanceResponse(BaseModel):
    """Баланс счёта провайдера GPTunnel (общий, не пользовательский)."""
    balance: float
    credit_limit: float | None = None


class GptunnelIncident(BaseModel):
    """Один сбой связи с провайдером: от первой неудачной проверки до первой удачной."""
    id: int
    started_at: datetime
    last_failed_at: datetime
    # None — сбой ещё идёт.
    ended_at: datetime | None = None
    failed_checks: int
    # Короткая причина по-русски и сырой текст последней неудачной проверки.
    reason: str
    error: str


class GptunnelHealthResponse(BaseModel):
    """Работает ли связь с GPTunnel по данным фоновой проверки."""
    # unknown — сторож ещё не заходил или выключен на этом стенде.
    status: Literal["ok", "down", "unknown"]
    checked_at: datetime | None = None
    reason: str | None = None
    error: str | None = None
    interval_seconds: int
    incidents: list[GptunnelIncident]


class PhotoGenerationAdminStatsResponse(BaseModel):
    """Сводные метрики раздела ИИ-генерации для админки."""
    generated_today: int


class PhotoGenerationTransactionResponse(BaseModel):
    id: int
    amount: int
    type: Literal["debit", "credit"]
    status: Literal["pending", "completed", "failed", "reversed"]
    description: str | None = None
    meta: dict[str, Any]
    created_at: datetime


class PhotoGenerationTransactionListResponse(BaseModel):
    items: list[PhotoGenerationTransactionResponse]
    total: int
    page: int
    page_size: int


class PhotoFolderCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class PhotoFolderUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class PhotoFolderResponse(BaseModel):
    id: int
    name: str
    sort_order: int
    photo_count: int = 0
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PhotoIdsPayload(BaseModel):
    ids: list[int] = Field(..., min_length=1)


class PhotoGenerationFolderPhotosPayload(BaseModel):
    photo_ids: list[int] = Field(..., min_length=1)


class PhotoGenerationAuthContext(BaseModel):
    oauth_account_id: int
    refresh_token_hash: str
