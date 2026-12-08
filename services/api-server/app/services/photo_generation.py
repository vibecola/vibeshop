import asyncio
import json
import re
import secrets
import time
from collections.abc import Awaitable, Callable
from datetime import datetime

from fastapi import HTTPException, UploadFile

from app.clients import ntfy
from app.clients.gptunnel import (
    GptunnelError,
    GptunnelPollTimeout,
    classify_media_result,
    create_media_task,
    download_media,
    get_media_result,
    wait_for_media,
)
from app.clients.gptunnel import get_balance as gptunnel_get_balance
from app.clients.s3 import delete_file, upload_image
from app.config import settings
from app.exceptions import NotFoundError
from app.models.activity import ActivityAction, ActivityEntity
from app.models.photo_generation import (
    ArchitectureOptions,
    BeforeAfterPhotoAdminResponse,
    GeneratedPhotoListResponse,
    GptunnelHealthResponse,
    InteriorOptions,
    PhotoFolderCreate,
    PhotoFolderUpdate,
    PhotoGenerationAdminSetBalanceRequest,
    PhotoGenerationAdminSetBalanceResponse,
    PhotoGenerationAdminStatsResponse,
    PhotoGenerationBalanceResponse,
    PhotoGenerationBeforeAfterPageResponse,
    PhotoGenerationGptunnelBalanceResponse,
    PhotoGenerationOptionsResponse,
    PhotoGenerationPresetAdminResponse,
    PhotoGenerationPriceAdminResponse,
    PhotoGenerationPriceResponse,
    PhotoGenerationProjectAdminResponse,
    PhotoGenerationRequestCreate,
    PhotoGenerationSettingsResponse,
    PhotoGenerationTransactionListResponse,
)
from app.repositories.gptunnel_incidents import GptunnelIncidentsRepository
from app.repositories.photo_generation import (
    BalanceBelowReservedError,
    InsufficientBalanceError,
    PhotoGenerationRepository,
)
from app.services import gptunnel_health
from app.services.activity import record_user_activity
from app.services.photo_prompt_products import (
    PROMPT_ATTRIBUTE_IDS,
    ProductPromptInfo,
    describe_product,
    format_room_dimensions,
)
from app.utils.generation_errors import short_error
from app.utils.images import normalize_orientation, render_placement_markers
from app.utils.logging import get_logger

logger = get_logger("services.photo_generation")

_ALLOWED_IMAGE_TYPES = {"image/png", "image/jpeg", "image/jpg", "image/webp"}
_MAX_IMAGE_SIZE = 10 * 1024 * 1024
_STYLE_BUCKET = "photo-generation/styles"
_FACADE_STYLE_BUCKET = "photo-generation/facade-styles"
_BUILDING_TYPE_BUCKET = "photo-generation/building-types"
_RESULT_BUCKET = "photo-generation/results"
# Превью результата показывается крупно в истории генераций. Сейчас совпадает с
# общим дефолтом `_THUMB_SIZE` (512) — раньше тот был 200 и для этого экрана мелок.
# Отличать этот размер от общего снова можно, но тогда `delete_file` перестанет
# подчищать такие превью: он знает только `_THUMB_SIZE` и историческое имя.
_RESULT_THUMB_SIZE = 512
_SOURCE_BUCKET = "photo-generation/sources"
_BEFORE_AFTER_BUCKET = "photo-generation/before-after"
_PRESET_BUCKET = "photo-generation/presets"
_TRYON_MARKUP_BUCKET = "photo-generation/tryon-markup"

# Опросы генераций, подхваченных после рестарта (см. reap_stuck_jobs).
_ADOPTED_TASKS: set[asyncio.Task] = set()

# Потолок паузы между попытками создать задачу: пауза растёт линейно, а окно
# повторов (GPTUNNEL_RETRY_BUDGET_SECONDS) длинное, и без потолка последние
# попытки разделяла бы почти минута.
_RETRY_MAX_DELAY_SECONDS = 15.0
# Сколько раз подряд верим отказу по ключу, прежде чем сдаться, включая первый.
_AUTH_ATTEMPTS = 3

# Push об одной и той же причине сбоя — не чаще раза в этот срок: когда
# провайдер лежит, падает каждая заявка, а новость одна. Причины считаются
# порознь, чтобы «перегружена» не заглушила пришедший следом отказ по ключу.
_FAILURE_ALERT_COOLDOWN_SECONDS = 1800
_FAILURE_ALERT_DETAIL_MAX = 400
_failure_alerted_at: dict[str, float] = {}


def _alert_failure(*, account_id: int, job_id: int, error_message: str) -> None:
    """Push о сбое генерации. Не чаще раза в срок на одну причину."""
    reason = short_error(error_message) or "Ошибка генерации"
    now = time.monotonic()
    last = _failure_alerted_at.get(reason)
    if last is not None and now - last < _FAILURE_ALERT_COOLDOWN_SECONDS:
        return
    _failure_alerted_at[reason] = now
    detail = error_message.strip()
    if len(detail) > _FAILURE_ALERT_DETAIL_MAX:
        detail = detail[: _FAILURE_ALERT_DETAIL_MAX - 1] + "…"
    ntfy.notify(
        "ИИ-генерация: сбой",
        f"{reason}.\nЗаявка {job_id}, аккаунт {account_id}. Резерв возвращён.\n{detail}",
        tags="rotating_light",
        priority="high",
    )

# Деградированные дефолты каркаса — на случай, если строка в
# ai.photo_prompt_settings отсутствует (миграция не накатана и т.п.).
# Боевые значения хранятся в БД и редактируются админами.
_PROMPT_SETTING_KEYS = (
    "base_interior",
    "base_architecture",
    "products_instruction",
    "base_tryon",
    "tryon_products_instruction",
    "surface_materials_instruction",
    "product_scale_instruction",
    "room_dimensions_instruction",
)
_PROMPT_PART_KINDS = ("style", "room", "building_type")
# Формулировки под Nano Banana (Gemini 2.5 Flash Image): см. сиды миграции 112.
_DEFAULT_PROMPT_SETTINGS = {
    "base_interior": (
        "Edit the first image, which is the user's real room, and use it as the "
        "base for the result. Do not create a new room from scratch — transform "
        "this exact photo. Preserve the room's architecture precisely: keep all "
        "wall positions, the exact location and size of every window and door "
        "opening, ceiling height, and the overall floor plan and layout "
        "unchanged. Do not add, remove, move or resize any windows, doors or "
        "openings. Keep the camera angle, framing and perspective identical to "
        "the original photo. Within those fixed walls, actively redesign the "
        "interior: replace the existing furniture, cabinetry, finishes and decor "
        "with new pieces that match the target style — this is a full restyle, "
        "not just tidying or decluttering. Return a single cohesive, "
        "photorealistic photograph based on the original room, with natural "
        "lighting, realistic shadows, materials and textures."
    ),
    "base_architecture": (
        "Edit the first image, which is the user's real building, and use it as "
        "the base for the result. Do not create a new building from scratch — "
        "transform this exact photo. Preserve the building's structure "
        "precisely: keep the footprint, number of floors, roofline, and the "
        "exact location and size of every window and door opening unchanged. Do "
        "not add, remove, move or resize any windows, doors or openings. Keep "
        "the camera angle, framing and perspective identical to the original "
        "photo. Only change the facade finish, materials, colors and "
        "landscaping. Return a single cohesive, photorealistic photograph based "
        "on the original building, with natural lighting and realistic materials."
    ),
    "products_instruction": (
        "The remaining images show specific catalog products. Place these exact "
        "items into the scene, preserving each product's design, shape, color, "
        "material and proportions so it stays clearly recognizable. Integrate "
        "them naturally with correct scale, perspective and lighting. Products "
        "to include: {products}."
    ),
    "base_tryon": (
        "The first image is the user's real room photo — use it as the clean base "
        "for the result and edit THIS image. The second image is the SAME room "
        "with numbered rectangular boxes drawn on it; it is only a positional "
        "reference that shows where each product goes. Never copy the boxes, "
        "numbers, lines or any markup into the result. Place the requested catalog "
        "products into the matching areas of the first (clean) image by box "
        "number. If an area already contains a similar item, replace it. Preserve "
        "the room's architecture, camera angle, perspective, scale and lighting; "
        "integrate each product photorealistically with correct proportions and "
        "natural shadows. Return a single clean photograph based on the first image."
    ),
    "tryon_products_instruction": (
        "The remaining images after the two room images are the products, starting "
        "with image 3; a product placed in several boxes is shown only once. "
        "Box-to-product mapping: {items}."
    ),
    # Три настройки ниже — те же тексты, что сиды миграции 189.
    "surface_materials_instruction": (
        "Products marked [SURFACE MATERIAL] are finishing materials, not objects: "
        "their image is only a sample of the texture, colour and pattern. Never "
        "place the sample, a roll, a box or a single tile into the scene as an "
        "item. Instead, re-cover the real surface with that material — the wall, "
        "floor, backsplash or facade plane that the product's box lies on, or the "
        "most suitable surface when no box is given — across the whole continuous "
        "plane up to its natural edges (corners, door and window frames, "
        "skirting). Follow the perspective of that plane, keep seams and the "
        "pattern repeat at true scale using the stated piece or roll size, and "
        "leave the furniture and objects standing in front of the surface "
        "untouched."
    ),
    "product_scale_instruction": (
        "Sizes listed next to products are their real physical dimensions. Render "
        "every product at exactly that size relative to the room. Judge scale "
        "from references visible in the photo: an interior door is about 200 cm "
        "tall and 80 cm wide, a kitchen worktop about 85-90 cm high, a chair seat "
        "about 45 cm, a wall socket about 30 cm above the floor, a ceiling about "
        "250-270 cm unless stated otherwise. When a marked box is larger or "
        "smaller than the product's true size, keep the true size and treat the "
        "box only as the position. Never stretch, squash or resize a product to "
        "fill the available space."
    ),
    "room_dimensions_instruction": (
        "Measured dimensions of this room: {dimensions}. Use them as the absolute "
        "scale reference: every piece of furniture and every product must be "
        "sized consistently with these measurements."
    ),
}
_PROJECT_PLACEHOLDER_BUCKET = "photo-generation/project-placeholders"


def _normalize_prompt_text(value: str) -> str:
    """Схлопывает любые пробельные последовательности (включая жёсткие \\r\\n с
    отступами, которые приносит вставка из админки/редактора) в один пробел.

    Тексты промптов — это одно-абзацная проза, поэтому внутренние переносы строк
    не несут смысла и только мусорят итоговый промпт. Плейсхолдеры вида
    {products} остаются нетронутыми. Возвращает обрезанную по краям строку.
    """
    return re.sub(r"\s+", " ", value).strip()


def tryon_product_image_numbers(product_ids_in_order: list[int]) -> dict[int, int]:
    """Номер входной картинки каждого товара примерки: 1 — фото, 2 — фото с
    рамками, дальше товары по одному в порядке первого появления в рамках."""
    numbers: dict[int, int] = {}
    for pid in product_ids_in_order:
        if pid not in numbers:
            numbers[pid] = len(numbers) + 3
    return numbers


class PhotoGenerationService:
    def __init__(self, repo: PhotoGenerationRepository) -> None:
        self.repo = repo

    async def get_options(self) -> PhotoGenerationOptionsResponse:
        rooms, interior_styles, building_types, facade_styles = await asyncio.gather(
            self.repo.list_active_rooms(),
            self.repo.list_active_styles_by_scope("interior"),
            self.repo.list_active_building_types(),
            self.repo.list_active_styles_by_scope("architecture"),
        )
        return PhotoGenerationOptionsResponse(
            interior=InteriorOptions(rooms=rooms, styles=interior_styles),
            architecture=ArchitectureOptions(
                building_types=building_types,
                facade_styles=facade_styles,
            ),
        )

    async def list_styles(self) -> list[dict]:
        return await self.repo.list_active_styles_by_scope("interior")

    async def get_before_after_page(self) -> PhotoGenerationBeforeAfterPageResponse:
        photos, presets, projects = await asyncio.gather(
            self.repo.list_public_before_after_photos(),
            self.repo.list_public_presets(),
            self.repo.list_public_project_placeholders(),
        )
        return PhotoGenerationBeforeAfterPageResponse(
            photos=photos,
            presets=presets,
            projects=projects,
        )

    async def list_admin_before_after_photos(self) -> list[BeforeAfterPhotoAdminResponse]:
        rows = await self.repo.list_admin_before_after_photos()
        return [BeforeAfterPhotoAdminResponse(**row) for row in rows]

    async def create_before_after_photo(
        self,
        *,
        before_file: UploadFile,
        after_file: UploadFile,
        sort_order: int,
        is_active: bool,
    ) -> BeforeAfterPhotoAdminResponse:
        before_image = None
        after_image = None
        try:
            before_image = await self._upload_media_file(
                file=before_file,
                bucket=_BEFORE_AFTER_BUCKET,
                filename_prefix=f"before_{secrets.token_urlsafe(8)}",
            )
            after_image = await self._upload_media_file(
                file=after_file,
                bucket=_BEFORE_AFTER_BUCKET,
                filename_prefix=f"after_{secrets.token_urlsafe(8)}",
            )
            row = await self.repo.create_before_after_photo(
                before_image_url=before_image["image_url"],
                before_thumbnail_url=before_image["thumbnail_url"],
                after_image_url=after_image["image_url"],
                after_thumbnail_url=after_image["thumbnail_url"],
                sort_order=sort_order,
                is_active=is_active,
            )
        except Exception:
            await self._delete_uploaded_media(before_image)
            await self._delete_uploaded_media(after_image)
            raise
        return BeforeAfterPhotoAdminResponse(**row)

    async def update_before_after_photo(
        self,
        *,
        photo_id: int,
        before_file: UploadFile | None,
        after_file: UploadFile | None,
        sort_order: int | None,
        is_active: bool | None,
    ) -> BeforeAfterPhotoAdminResponse:
        current = await self.repo.get_before_after_photo(photo_id)
        if current is None:
            raise HTTPException(status_code=404, detail="Before/after photo not found")

        before_image = None
        after_image = None
        before_url = current["before_image_url"]
        before_thumb = current["before_thumbnail_url"]
        after_url = current["after_image_url"]
        after_thumb = current["after_thumbnail_url"]
        try:
            if before_file is not None:
                before_image = await self._upload_media_file(
                    file=before_file,
                    bucket=_BEFORE_AFTER_BUCKET,
                    filename_prefix=f"before_{photo_id}",
                )
                before_url = before_image["image_url"]
                before_thumb = before_image["thumbnail_url"]
            if after_file is not None:
                after_image = await self._upload_media_file(
                    file=after_file,
                    bucket=_BEFORE_AFTER_BUCKET,
                    filename_prefix=f"after_{photo_id}",
                )
                after_url = after_image["image_url"]
                after_thumb = after_image["thumbnail_url"]

            row = await self.repo.update_before_after_photo(
                photo_id=photo_id,
                before_image_url=before_url,
                before_thumbnail_url=before_thumb,
                after_image_url=after_url,
                after_thumbnail_url=after_thumb,
                sort_order=current["sort_order"] if sort_order is None else sort_order,
                is_active=current["is_active"] if is_active is None else is_active,
            )
        except Exception:
            await self._delete_uploaded_media(before_image)
            await self._delete_uploaded_media(after_image)
            raise
        if row is None:
            await self._delete_uploaded_media(before_image)
            await self._delete_uploaded_media(after_image)
            raise HTTPException(status_code=404, detail="Before/after photo not found")

        if before_image is not None:
            await self._delete_urls(current["before_image_url"], current["before_thumbnail_url"])
        if after_image is not None:
            await self._delete_urls(current["after_image_url"], current["after_thumbnail_url"])
        return BeforeAfterPhotoAdminResponse(**row)

    async def delete_before_after_photo(self, photo_id: int) -> None:
        deleted = await self.repo.soft_delete_before_after_photo(photo_id)
        if deleted is None:
            raise HTTPException(status_code=404, detail="Before/after photo not found")
        await self._delete_urls(deleted["before_image_url"], deleted["before_thumbnail_url"])
        await self._delete_urls(deleted["after_image_url"], deleted["after_thumbnail_url"])

    async def list_admin_presets(self) -> list[PhotoGenerationPresetAdminResponse]:
        rows = await self.repo.list_admin_presets()
        return [PhotoGenerationPresetAdminResponse(**row) for row in rows]

    async def create_preset(
        self,
        *,
        file: UploadFile,
        mode: str,
        room_id: int | None,
        building_type_id: int | None,
        style_id: int,
        sort_order: int,
        is_active: bool,
    ) -> PhotoGenerationPresetAdminResponse:
        await self._validate_preset_references(
            mode=mode,
            room_id=room_id,
            building_type_id=building_type_id,
            style_id=style_id,
        )
        uploaded = None
        try:
            uploaded = await self._upload_media_file(
                file=file,
                bucket=_PRESET_BUCKET,
                filename_prefix=f"preset_{secrets.token_urlsafe(8)}",
            )
            row = await self.repo.create_preset(
                mode=mode,
                room_id=room_id,
                building_type_id=building_type_id,
                style_id=style_id,
                image_url=uploaded["image_url"],
                thumbnail_url=uploaded["thumbnail_url"],
                sort_order=sort_order,
                is_active=is_active,
            )
        except Exception:
            await self._delete_uploaded_media(uploaded)
            raise
        return PhotoGenerationPresetAdminResponse(**row)

    async def update_preset(
        self,
        *,
        preset_id: int,
        file: UploadFile | None,
        mode: str | None,
        room_id: int | None,
        building_type_id: int | None,
        style_id: int | None,
        sort_order: int | None,
        is_active: bool | None,
    ) -> PhotoGenerationPresetAdminResponse:
        current = await self.repo.get_preset(preset_id)
        if current is None:
            raise HTTPException(status_code=404, detail="Preset not found")

        final_mode = mode or current["mode"]
        final_style_id = current["style_id"] if style_id is None else style_id
        if final_mode == "interior":
            final_room_id = room_id if room_id is not None else current["room_id"]
            final_building_type_id = None
        else:
            final_room_id = None
            final_building_type_id = (
                building_type_id if building_type_id is not None else current["building_type_id"]
            )
        await self._validate_preset_references(
            mode=final_mode,
            room_id=final_room_id,
            building_type_id=final_building_type_id,
            style_id=final_style_id,
        )

        uploaded = None
        image_url = current["image_url"]
        thumbnail_url = current["thumbnail_url"]
        try:
            if file is not None:
                uploaded = await self._upload_media_file(
                    file=file,
                    bucket=_PRESET_BUCKET,
                    filename_prefix=f"preset_{preset_id}",
                )
                image_url = uploaded["image_url"]
                thumbnail_url = uploaded["thumbnail_url"]
            row = await self.repo.update_preset(
                preset_id=preset_id,
                mode=final_mode,
                room_id=final_room_id,
                building_type_id=final_building_type_id,
                style_id=final_style_id,
                image_url=image_url,
                thumbnail_url=thumbnail_url,
                sort_order=current["sort_order"] if sort_order is None else sort_order,
                is_active=current["is_active"] if is_active is None else is_active,
            )
        except Exception:
            await self._delete_uploaded_media(uploaded)
            raise
        if row is None:
            await self._delete_uploaded_media(uploaded)
            raise HTTPException(status_code=404, detail="Preset not found")

        if uploaded is not None:
            await self._delete_urls(current["image_url"], current["thumbnail_url"])
        return PhotoGenerationPresetAdminResponse(**row)

    async def delete_preset(self, preset_id: int) -> None:
        deleted = await self.repo.soft_delete_preset(preset_id)
        if deleted is None:
            raise HTTPException(status_code=404, detail="Preset not found")
        await self._delete_urls(deleted["image_url"], deleted["thumbnail_url"])

    async def list_admin_project_placeholders(self) -> list[PhotoGenerationProjectAdminResponse]:
        rows = await self.repo.list_admin_project_placeholders()
        return [PhotoGenerationProjectAdminResponse(**row) for row in rows]

    async def create_project_placeholder(
        self,
        *,
        file: UploadFile,
        sort_order: int,
        is_active: bool,
    ) -> PhotoGenerationProjectAdminResponse:
        uploaded = None
        try:
            uploaded = await self._upload_media_file(
                file=file,
                bucket=_PROJECT_PLACEHOLDER_BUCKET,
                filename_prefix=f"project_{secrets.token_urlsafe(8)}",
            )
            row = await self.repo.create_project_placeholder(
                image_url=uploaded["image_url"],
                thumbnail_url=uploaded["thumbnail_url"],
                sort_order=sort_order,
                is_active=is_active,
            )
        except Exception:
            await self._delete_uploaded_media(uploaded)
            raise
        return PhotoGenerationProjectAdminResponse(**row)

    async def delete_project_placeholder(self, project_id: int) -> None:
        deleted = await self.repo.soft_delete_project_placeholder(project_id)
        if deleted is None:
            raise HTTPException(status_code=404, detail="Project placeholder not found")
        await self._delete_urls(deleted["image_url"], deleted["thumbnail_url"])

    async def upload_style_image(self, style_id: int, file: UploadFile) -> dict:
        return await self._upload_option_image(
            item_id=style_id,
            file=file,
            get_item=self._get_interior_style,
            set_image_url=self.repo.set_style_image_url,
            bucket=_STYLE_BUCKET,
            filename_prefix="style",
            not_found_detail="Style not found",
        )

    async def upload_facade_style_image(self, style_id: int, file: UploadFile) -> dict:
        return await self._upload_option_image(
            item_id=style_id,
            file=file,
            get_item=self._get_facade_style,
            set_image_url=self.repo.set_style_image_url,
            bucket=_FACADE_STYLE_BUCKET,
            filename_prefix="facade_style",
            not_found_detail="Facade style not found",
        )

    async def upload_building_type_image(self, building_type_id: int, file: UploadFile) -> dict:
        return await self._upload_option_image(
            item_id=building_type_id,
            file=file,
            get_item=self.repo.get_building_type,
            set_image_url=self.repo.set_building_type_image_url,
            bucket=_BUILDING_TYPE_BUCKET,
            filename_prefix="building_type",
            not_found_detail="Building type not found",
        )

    async def _get_interior_style(self, style_id: int) -> dict | None:
        return await self.repo.get_style_by_scope(style_id, "interior")

    async def _get_facade_style(self, style_id: int) -> dict | None:
        return await self.repo.get_style_by_scope(style_id, "architecture")

    async def _upload_option_image(
        self,
        *,
        item_id: int,
        file: UploadFile,
        get_item: Callable[[int], Awaitable[dict | None]],
        set_image_url: Callable[[int, str | None, str | None], Awaitable[dict | None]],
        bucket: str,
        filename_prefix: str,
        not_found_detail: str,
    ) -> dict:
        content_type = file.content_type or ""
        if content_type not in _ALLOWED_IMAGE_TYPES:
            raise HTTPException(
                status_code=400,
                detail="Invalid image type. Allowed: PNG, JPEG, WebP",
            )

        item = await get_item(item_id)
        if item is None:
            raise HTTPException(status_code=404, detail=not_found_detail)

        file_bytes = await file.read()
        if not file_bytes:
            raise HTTPException(status_code=400, detail="File is empty")
        if len(file_bytes) > _MAX_IMAGE_SIZE:
            raise HTTPException(status_code=400, detail="File size exceeds 10 MB")

        if file.filename and "." in file.filename:
            ext = file.filename.rsplit(".", 1)[-1].lower()
        else:
            ext = "jpg"
        result = await upload_image(
            file_bytes=file_bytes,
            filename=f"{filename_prefix}_{item_id}.{ext}",
            bucket=bucket,
            content_type=content_type,
            generate_thumbnail=True,
        )

        image_url = result["public_url"]
        thumbnail_url = result["variants"].get("thumbnail", result["public_url"])
        try:
            updated = await set_image_url(item_id, image_url, thumbnail_url)
        except Exception:
            if image_url:
                await delete_file(image_url)
            if thumbnail_url and thumbnail_url != image_url:
                await delete_file(thumbnail_url)
            raise

        if updated is None:
            if image_url:
                await delete_file(image_url)
            if thumbnail_url and thumbnail_url != image_url:
                await delete_file(thumbnail_url)
            raise HTTPException(status_code=404, detail=not_found_detail)

        old_url = item.get("image_url") or ""
        if old_url:
            await delete_file(old_url)
        old_thumb = item.get("thumbnail_url") or ""
        if old_thumb and old_thumb != old_url:
            await delete_file(old_thumb)

        return updated

    async def _upload_media_file(
        self,
        *,
        file: UploadFile,
        bucket: str,
        filename_prefix: str,
    ) -> dict[str, str | None]:
        content_type = file.content_type or ""
        if content_type not in _ALLOWED_IMAGE_TYPES:
            raise HTTPException(
                status_code=400,
                detail="Invalid image type. Allowed: PNG, JPEG, WebP",
            )

        file_bytes = await file.read()
        if not file_bytes:
            raise HTTPException(status_code=400, detail="File is empty")
        if len(file_bytes) > _MAX_IMAGE_SIZE:
            raise HTTPException(status_code=400, detail="File size exceeds 10 MB")

        ext = "jpg"
        if file.filename and "." in file.filename:
            ext = file.filename.rsplit(".", 1)[-1].lower()
        result = await upload_image(
            file_bytes=file_bytes,
            filename=f"{filename_prefix}.{ext}",
            bucket=bucket,
            content_type=content_type,
            generate_thumbnail=True,
        )
        image_url = result["public_url"]
        thumbnail_url = result["variants"].get("thumbnail", result["public_url"])
        return {"image_url": image_url, "thumbnail_url": thumbnail_url}

    async def _delete_uploaded_media(self, uploaded: dict[str, str | None] | None) -> None:
        if uploaded is None:
            return
        await self._delete_urls(uploaded.get("image_url"), uploaded.get("thumbnail_url"))

    async def _delete_urls(self, image_url: str | None, thumbnail_url: str | None) -> None:
        if image_url:
            await delete_file(image_url)
        if thumbnail_url and thumbnail_url != image_url:
            await delete_file(thumbnail_url)

    async def _validate_preset_references(
        self,
        *,
        mode: str,
        room_id: int | None,
        building_type_id: int | None,
        style_id: int,
    ) -> None:
        if mode not in {"interior", "architecture"}:
            raise HTTPException(status_code=422, detail="Invalid mode")
        scope = "interior" if mode == "interior" else "architecture"
        style = await self.repo.get_style_by_scope(style_id, scope)
        if style is None:
            raise HTTPException(status_code=404, detail="Style not found")

        if mode == "interior":
            if room_id is None or building_type_id is not None:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        "room_id is required and building_type_id must be null "
                        "for interior mode"
                    ),
                )
            room = await self.repo.get_room(room_id)
            if room is None:
                raise HTTPException(status_code=404, detail="Room not found")
        else:
            if building_type_id is None or room_id is not None:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        "building_type_id is required and room_id must be null "
                        "for architecture mode"
                    ),
                )
            building_type = await self.repo.get_building_type(building_type_id)
            if building_type is None:
                raise HTTPException(status_code=404, detail="Building type not found")

    async def create_request(
        self,
        *,
        oauth_account_id: int,
        data: PhotoGenerationRequestCreate,
        file: UploadFile | None,
    ) -> dict:
        # Рубильник проверяем до валидации и до списания: выключенная генерация
        # не должна ни резервировать баланс, ни грузить файл в MediaBucket.
        if not await self.is_generation_enabled():
            raise HTTPException(
                status_code=503,
                detail="Генерация временно недоступна",
            )

        # redesign/tryon работают по фото; text — опционально (фото может не быть).
        if data.generation_type in ("redesign", "tryon"):
            if file is None:
                raise HTTPException(status_code=400, detail="Фото обязательно")
            await self._validate_generation_input_file(file)
        elif file is not None:
            await self._validate_generation_input_file(file)

        if data.generation_type == "redesign":
            scope = "interior" if data.mode == "interior" else "architecture"
            style = await self.repo.get_active_style(data.style_id, scope)
            if style is None:
                raise NotFoundError("Стиль не найден")

            if data.room_id is not None:
                if await self.repo.get_room(data.room_id) is None:
                    raise NotFoundError("Комната не найдена")

            if data.building_type_id is not None:
                if await self.repo.get_active_building_type(data.building_type_id) is None:
                    raise NotFoundError("Тип здания не найден")

        if data.folder_id is not None:
            folder_exists = await self.repo.folder_exists(
                account_id=oauth_account_id,
                folder_id=data.folder_id,
            )
            if not folder_exists:
                raise NotFoundError("Папка не найдена")

        if data.generation_type == "tryon":
            product_ids = list(dict.fromkeys(p.product_id for p in data.placements))
        else:
            product_ids = list(dict.fromkeys(data.product_ids))

        if product_ids:
            existing_product_ids = await self.repo.get_existing_product_ids(product_ids)
            missing_product_ids = [
                pid for pid in product_ids if pid not in existing_product_ids
            ]
            if missing_product_ids:
                raise NotFoundError(f"Товары не найдены: {missing_product_ids}")

        # Примерка отправляет модели по одному фото товара на каждую рамку. Товар
        # без изображения молча выпал бы из набора и сбил выравнивание остальных,
        # поэтому отклоняем запрос ДО загрузки исходника и резервирования баланса.
        if data.generation_type == "tryon":
            counts = await self.repo.get_product_image_counts(product_ids)
            no_image = [pid for pid in product_ids if counts.get(pid, 0) == 0]
            if no_image:
                raise NotFoundError(f"У товаров нет изображения: {no_image}")

        cost_amount = await self._current_generation_price()

        # Промпт собираем только для redesign (по шаблону room/building × style).
        # text использует пользовательский prompt как есть; tryon — сборщик вне scope.
        room_dimensions = format_room_dimensions(
            length_m=data.room_length_m,
            width_m=data.room_width_m,
            height_m=data.room_height_m,
        )
        if data.generation_type == "redesign":
            resolved_prompt = await self.build_redesign_prompt(
                mode=data.mode,
                room_id=data.room_id,
                building_type_id=data.building_type_id,
                style_id=data.style_id,
                product_ids=product_ids,
                room_dimensions=room_dimensions,
            )
        elif data.generation_type == "text":
            resolved_prompt = data.prompt
        else:  # tryon
            resolved_prompt = await self.build_tryon_prompt(
                product_ids_in_order=[p.product_id for p in data.placements],
                room_dimensions=room_dimensions,
            )

        # Все типы идут в реальную генерацию: redesign/tryon — по фото,
        # text — чистый text-to-image без входных изображений.
        provider = "gptunnel"
        source_image_url = None
        markup_image_url = None

        # Оригинал заливаем всегда, когда есть фото: он и вход для провайдера, и
        # исходник в истории пользователя. EXIF запекаем в пиксели, иначе фото
        # может «лечь набок».
        if file is not None:
            await file.seek(0)
            file_bytes = normalize_orientation(await file.read())
            ext = "jpg"
            if file.filename and "." in file.filename:
                ext = file.filename.rsplit(".", 1)[-1].lower()
            upload_result = await upload_image(
                file_bytes=file_bytes,
                filename=f"source_{secrets.token_urlsafe(8)}.{ext}",
                bucket=_SOURCE_BUCKET,
                content_type=file.content_type or "image/jpeg",
                generate_thumbnail=False,
            )
            source_image_url = upload_result["public_url"]

            if data.generation_type == "tryon":
                markup_bytes = render_placement_markers(
                    file_bytes,
                    [(p.box.x, p.box.y, p.box.w, p.box.h) for p in data.placements],
                )
                markup_result = await upload_image(
                    file_bytes=markup_bytes,
                    filename=f"markup_{secrets.token_urlsafe(8)}.{ext}",
                    bucket=_TRYON_MARKUP_BUCKET,
                    content_type=file.content_type or "image/jpeg",
                    generate_thumbnail=False,
                )
                markup_image_url = markup_result["public_url"]

        idempotency_key = data.idempotency_key
        try:
            job = await self.repo.create_generation_job_with_reservation(
                account_id=oauth_account_id,
                data=data,
                product_ids=product_ids,
                cost_amount=cost_amount,
                idempotency_key=idempotency_key,
                resolved_prompt=resolved_prompt,
                provider=provider,
                source_image_url=source_image_url,
                markup_image_url=markup_image_url,
            )
        except InsufficientBalanceError:
            raise HTTPException(
                status_code=402,
                detail="Недостаточно средств на балансе",
            )

        return {
            "id": job["id"],
            "status": job["status"],
            "message": "Фото будет сгенерировано",
        }

    async def _validate_generation_input_file(self, file: UploadFile) -> None:
        content_type = file.content_type or ""
        if content_type not in _ALLOWED_IMAGE_TYPES:
            raise HTTPException(
                status_code=400,
                detail="Invalid image type. Allowed: PNG, JPEG, WebP",
            )

        file_bytes = await file.read()
        if not file_bytes:
            raise HTTPException(status_code=400, detail="File is empty")
        if len(file_bytes) > _MAX_IMAGE_SIZE:
            raise HTTPException(status_code=400, detail="File size exceeds 10 MB")

    async def run_generation(self, account_id: int, job_id: int) -> None:
        """Единая точка фоновой генерации: маркирует job processing и отдаёт её
        реальному провайдеру."""
        job = await self.repo.mark_job_processing(account_id=account_id, job_id=job_id)
        if job is None:
            return
        await self._run_ai_generation(account_id, job_id, job)

    @staticmethod
    def _job_source_rel(job: dict) -> str | None:
        """Достаёт относительный URL исходного фото из meta job'а (str или dict)."""
        meta = job.get("meta") or {}
        if isinstance(meta, str):
            meta = json.loads(meta) if meta else {}
        return meta.get("source_image_url")

    async def _finalize_ai_success(
        self,
        *,
        account_id: int,
        job_id: int,
        image_bytes: bytes,
        content_type: str,
        source_rel: str | None,
    ) -> None:
        """Заливает готовое изображение и переводит job в 'completed'.

        Общий хвост для онлайн-генерации и восстановления reaper'ом. При ошибке
        чистит за собой залитые файлы и пробрасывает исключение наверх.
        """
        image_url = None
        thumbnail_url = None
        try:
            ext = {
                "image/png": "png",
                "image/jpeg": "jpg",
                "image/jpg": "jpg",
                "image/webp": "webp",
            }.get(content_type, "jpg")
            upload_result = await upload_image(
                file_bytes=image_bytes,
                filename=f"generated_{job_id}.{ext}",
                bucket=_RESULT_BUCKET,
                content_type=content_type,
                generate_thumbnail=True,
                thumbnail_size=_RESULT_THUMB_SIZE,
            )
            image_url = upload_result["public_url"]
            thumbnail_url = upload_result["variants"].get("thumbnail", upload_result["public_url"])
            await self.repo.complete_job_with_photo(
                account_id=account_id,
                job_id=job_id,
                image_url=image_url,
                thumbnail_url=thumbnail_url,
                source_url=source_rel,
            )
        except Exception:
            if image_url:
                await delete_file(image_url)
            if thumbnail_url and thumbnail_url != image_url:
                await delete_file(thumbnail_url)
            raise

    async def _run_ai_generation(self, account_id: int, job_id: int, job: dict) -> None:
        """Реальная генерация через GPTunnel. На любой ошибке — возврат резерва
        (баланс не списываем), без подмены платной заглушкой."""
        source_rel: str | None = None
        try:
            meta = job.get("meta") or {}
            if isinstance(meta, str):
                meta = json.loads(meta) if meta else {}
            generation_type = meta.get("generation_type")
            source_rel = meta.get("source_image_url")  # clean оригинал → в source_url
            prompt = job.get("resolved_prompt")
            if not prompt:
                raise GptunnelError("Пустой промпт генерации")

            input_images = [("source", source_rel)]
            if generation_type == "tryon":
                markup_rel = meta.get("markup_image_url")
                if not source_rel or not markup_rel:
                    raise GptunnelError("Нет изображений для примерки")
                product_rel = await self.repo.get_job_tryon_product_image_urls(job_id)
                # Чистый оригинал — база для редактирования; размеченное фото —
                # только подсказка позиций (модель не переносит рамки в результат).
                input_images.append(("markup", markup_rel))
            elif generation_type == "text":
                # text-to-image: фото необязательно. Если пользователь всё же
                # приложил исходник — отдаём его как референс.
                product_rel = await self.repo.get_job_product_image_urls(job_id)
            else:
                if not source_rel:
                    raise GptunnelError("Нет исходного изображения для генерации")
                product_rel = await self.repo.get_job_product_image_urls(job_id)
            input_images.extend(("reference", url) for url in product_rel)
            provider_images = [{"role": role, "url": url} for role, url in input_images if url]
            model = settings.PHOTO_GENERATION_AI_MODEL
            await self.repo.record_job_provider_input(
                account_id=account_id,
                job_id=job_id,
                provider_input={"model": model, "images": provider_images},
            )
        except Exception as e:
            # GptunnelError здесь — наша проверка входа (нет фото, пустой
            # промпт): та же заявка снова упадёт так же. Прочее (БД) — сбой.
            await self._fail_job(
                account_id=account_id,
                job_id=job_id,
                error_message=str(e),
                retryable=not isinstance(e, GptunnelError),
            )
            return

        await self._wait_and_finalize(
            account_id=account_id,
            job_id=job_id,
            source_rel=source_rel,
            wait=lambda: self._create_and_wait_with_retry(
                account_id=account_id,
                job_id=job_id,
                model=model,
                prompt=prompt,
                images=[image["url"] for image in provider_images],
            ),
        )

    async def _wait_and_finalize(
        self,
        *,
        account_id: int,
        job_id: int,
        source_rel: str | None,
        wait: Callable[[], Awaitable[str]],
    ) -> None:
        """Ждёт результат задачи GPTunnel и сохраняет фото.

        Общий хвост живой генерации и подхваченной после рестарта: таймаут
        быстрого опроса переводит в медленный, любая другая ошибка возвращает
        резерв.
        """
        try:
            url = await wait()
            image_bytes, content_type = await download_media(url)

            await self._finalize_ai_success(
                account_id=account_id,
                job_id=job_id,
                image_bytes=image_bytes,
                content_type=content_type,
                source_rel=source_rel,
            )
        except GptunnelPollTimeout as e:
            if e.task_id is not None:
                await self._poll_slow_after_timeout(
                    account_id=account_id,
                    job_id=job_id,
                    task_id=e.task_id,
                    source_rel=source_rel,
                )
                return

            # Мы устали ждать — но задача у провайдера жива, её id сохранён, и
            # результат хранится 48ч. Оставляем job в 'processing': её доберёт
            # reaper по provider_request_id. Провалить её здесь означало бы
            # выбросить уже готовую (или почти готовую) картинку — из 'failed'
            # никто не возвращается, reaper смотрит только 'processing'.
            logger.warning(
                "GPTunnel таймаут ожидания | job=%s — оставляем processing "
                "для reaper: %s",
                job_id,
                e,
            )
        except Exception as e:
            await self._fail_job(
                account_id=account_id,
                job_id=job_id,
                error_message=str(e),
                retryable=not getattr(e, "definite", False),
            )

    async def _poll_slow_after_timeout(
        self,
        *,
        account_id: int,
        job_id: int,
        task_id: str,
        source_rel: str | None,
    ) -> None:
        """Продолжает опрашивать созданную задачу раз в две минуты."""
        interval = max(1.0, settings.GPTUNNEL_SLOW_POLL_INTERVAL_SECONDS)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + settings.PHOTO_GENERATION_RESULT_TTL_HOURS * 3600

        while loop.time() < deadline:
            await self.repo.touch_job_provider_poll(
                account_id=account_id,
                job_id=job_id,
            )
            await asyncio.sleep(interval)
            try:
                data = await get_media_result(task_id)
                outcome, url = classify_media_result(data)
            except GptunnelError as e:
                if not e.transient:
                    await self._fail_job(
                        account_id=account_id,
                        job_id=job_id,
                        error_message=str(e),
                    )
                    return
                logger.warning(
                    "GPTunnel slow poll blip | job=%s task=%s err=%s",
                    job_id,
                    task_id,
                    e,
                )
                continue

            if outcome == "done":
                try:
                    image_bytes, content_type = await download_media(url)
                    await self._finalize_ai_success(
                        account_id=account_id,
                        job_id=job_id,
                        image_bytes=image_bytes,
                        content_type=content_type,
                        source_rel=source_rel,
                    )
                    return
                except Exception as e:
                    logger.warning(
                        "GPTunnel slow poll finalize failed | job=%s task=%s err=%s",
                        job_id,
                        task_id,
                        e,
                    )
                    continue

            if outcome == "failed":
                message = data.get("message") or "GPTunnel сообщил об ошибке генерации"
                await self._fail_job(
                    account_id=account_id,
                    job_id=job_id,
                    error_message=str(message),
                )
                return

        await self._fail_job(
            account_id=account_id,
            job_id=job_id,
            error_message="Истёк срок ожидания результата GPTunnel",
        )

    async def _fail_job(
        self,
        *,
        account_id: int,
        job_id: int,
        error_message: str,
        retryable: bool = True,
    ) -> None:
        """Проваливает job, возвращает резерв и сообщает о сбое push'ем.

        Единственный вход в `fail_job_and_release` из сервиса: причин сбоя семь,
        и push, расставленный по ним порознь, однажды забыли бы в восьмой.

        ``retryable=False`` уходит клиенту в `GET /jobs/{id}`: приложение
        перезаказывает упавшую задачу до пяти раз, и отказ по существу без
        этого признака заставлял человека ждать пять кругов ради той же ошибки.
        """
        failed = await self.repo.fail_job_and_release(
            account_id=account_id,
            job_id=job_id,
            error_message=error_message,
            retryable=retryable,
        )
        # False — job уже не в работе (её довёл или провалил другой проход):
        # сбоя, о котором стоило бы сообщать, не случилось.
        if failed is not False:
            _alert_failure(account_id=account_id, job_id=job_id, error_message=error_message)

    async def _create_and_wait_with_retry(
        self,
        *,
        account_id: int,
        job_id: int,
        prompt: str,
        images: list[str],
        model: str | None = None,
    ) -> str:
        """Создаёт задачу генерации и ждёт результат, повторяя временные сбои.

        Перегрузка GPTunnel (code=6 «Service on heavy load») отклоняет задачу
        целиком: поллинг тут бесполезен, помогает только новая задача. Поэтому
        повторяем весь цикл create+wait, а не отдельный HTTP-запрос.

        Повторяем ТОЛЬКО ошибки с ``transient=True`` — клиент помечает так лишь
        те случаи, где задача заведомо не создана (иначе повтор оплатился бы
        дважды). Отказ по существу — плохой промпт, модерация — пробрасываем
        сразу, без бессмысленных попыток.

        Повторяем не N раз, а пока не выйдет GPTUNNEL_RETRY_BUDGET_SECONDS: три
        попытки за 12 секунд сдавались посреди сбоев, которые сами проходили
        за полторы-пять минут (5 и 6 ноября 2026: человек получал ошибку и
        через минуту генерировал успешно). Повтор здесь бесплатен, а цена
        ожидания — «генерируется» до пяти минут дольше.

        Отказ по ключу (``auth``) — отдельный счёт, _AUTH_ATTEMPTS раз: у
        провайдера он бывает ложным и проходит сам, а настоящий отзыв ключа
        ждать пять минут незачем.
        """
        if model is None:
            model = settings.PHOTO_GENERATION_AI_MODEL
        loop = asyncio.get_running_loop()
        deadline = loop.time() + settings.GPTUNNEL_RETRY_BUDGET_SECONDS
        attempt = 0
        auth_failures = 0
        while True:
            attempt += 1
            try:
                # Создаём задачу и СРАЗУ сохраняем её id. Если api-server упадёт
                # во время поллинга, reaper дозаберёт результат по
                # provider_request_id (GPTunnel хранит его 48ч), а не потеряет
                # генерацию. При повторе id перезаписывается на актуальный —
                # иначе reaper пошёл бы за отклонённой задачей.
                task_id = await create_media_task(
                    model=model,
                    prompt=prompt,
                    images=images,
                )
                await self.repo.set_job_provider_request_id(
                    account_id=account_id,
                    job_id=job_id,
                    provider_request_id=task_id,
                )
                return await wait_for_media(task_id)
            except GptunnelError as e:
                if e.auth:
                    auth_failures += 1
                    retry = auth_failures < _AUTH_ATTEMPTS
                else:
                    retry = e.transient
                if not retry or loop.time() >= deadline:
                    raise
                delay = min(
                    settings.GPTUNNEL_RETRY_BACKOFF_SECONDS * attempt,
                    _RETRY_MAX_DELAY_SECONDS,
                )
                logger.warning(
                    "GPTunnel временный сбой | job=%s попытка=%s пауза=%.1fs err=%s",
                    job_id,
                    attempt,
                    delay,
                    e,
                )
                await asyncio.sleep(delay)

    # --- reaper: восстановление зависших генераций ---

    async def reap_stuck_jobs(self, *, orphaned_before: datetime | None = None) -> dict:
        """Разбирает job'ы, зависшие в 'processing' после рестарта api-server.

        BackgroundTasks не переживают рестарт, поэтому без reaper'а job'а
        навсегда остаётся 'processing', а резерв баланса заблокирован. Для
        каждой такой job пытаемся дозабрать результат у GPTunnel по сохранённому
        provider_request_id (живёт 48ч) и довести до 'completed'. Если забрать
        нельзя (нет task_id / истёк срок / провайдер сообщил об ошибке) —
        возвращаем резерв. «Ещё не готово» — оставляем на следующий тик.

        ``orphaned_before`` — время старта процесса, первый проход после
        запуска. api-server работает одним процессом, поэтому всё, что начато
        раньше, бросил предыдущий: ждать порог зависания незачем, и задача
        деплоя иначе висела бы у человека 15–20 минут. Такие job'ы не ждут
        следующего тика, а подхватываются фоновым опросом (``adopted``). С
        несколькими воркерами это правило неверно: новый процесс забрал бы
        задачи живого соседа.

        Возвращает сводку {recovered, failed, skipped, adopted} со списками id job.
        """
        if orphaned_before is None:
            candidates = await self.repo.list_stuck_processing_jobs(
                stale_after_seconds=settings.PHOTO_GENERATION_STUCK_JOB_SECONDS,
                limit=20,
            )
        else:
            candidates = await self.repo.list_orphaned_processing_jobs(
                started_before=orphaned_before,
                limit=50,
            )
        recovered: list[int] = []
        failed: list[int] = []
        skipped: list[int] = []
        adopted: list[int] = []
        for job in candidates:
            job_id = job["id"]
            if orphaned_before is not None and self._unrecoverable_reason(job) is None:
                self._adopt_orphan(job)
                adopted.append(job_id)
                continue
            try:
                outcome = await self._recover_stuck_job(job)
            except Exception:
                # Сетевая ошибка GPTunnel/заливки — не трогаем job, повторим
                # на следующем тике (резерв пока остаётся, но не теряется).
                skipped.append(job_id)
                continue
            {"recovered": recovered, "failed": failed, "skipped": skipped}[outcome].append(job_id)
        return {
            "recovered": recovered,
            "failed": failed,
            "skipped": skipped,
            "adopted": adopted,
        }

    @staticmethod
    def _unrecoverable_reason(job: dict) -> str | None:
        """Почему результат job'а уже не дозабрать, или None, если можно."""
        ttl_seconds = settings.PHOTO_GENERATION_RESULT_TTL_HOURS * 3600
        if job.get("age_seconds", 0) >= ttl_seconds:
            return "Результат генерации недоступен (истёк срок хранения)"
        if job.get("provider") != "gptunnel" or not job.get("provider_request_id"):
            return "Генерация прервана и не подлежит восстановлению"
        return None

    def _adopt_orphan(self, job: dict) -> None:
        task = asyncio.create_task(self._resume_orphan(job))
        # create_task держит задачу слабой ссылкой: без своей её соберёт GC.
        _ADOPTED_TASKS.add(task)
        task.add_done_callback(_ADOPTED_TASKS.discard)

    async def _resume_orphan(self, job: dict) -> None:
        """Доводит брошенную рестартом job тем же путём, что и живую."""
        account_id = job["account_id"]
        job_id = job["id"]
        task_id = job["provider_request_id"]
        try:
            # Отметка опроса сразу: обычный проход reaper'а считает job живой,
            # пока отметка свежее порога, и не полезет за ней параллельно.
            await self.repo.touch_job_provider_poll(account_id=account_id, job_id=job_id)
            await self._wait_and_finalize(
                account_id=account_id,
                job_id=job_id,
                source_rel=self._job_source_rel(job),
                wait=lambda: wait_for_media(task_id),
            )
        except Exception:
            # Отметка не встала или упал возврат резерва: job осталась в
            # 'processing', её доберёт обычный проход по порогу.
            logger.exception("Photo-gen: подхват job=%s после рестарта не удался", job_id)

    async def _recover_stuck_job(self, job: dict) -> str:
        """Обрабатывает одну зависшую job. Возвращает 'recovered'|'failed'|'skipped'.

        Бросает исключение при сетевых проблемах — вызывающий трактует это как
        'skipped' (повтор позже).
        """
        account_id = job["account_id"]
        job_id = job["id"]
        task_id = job.get("provider_request_id")

        reason = self._unrecoverable_reason(job)
        if reason is not None:
            # Нечего/неоткуда дозабирать (нет task_id, не gptunnel, или истёк
            # срок хранения результата) — возвращаем резерв.
            await self._fail_job(
                account_id=account_id, job_id=job_id, error_message=reason
            )
            return "failed"

        outcome, url = classify_media_result(await get_media_result(task_id))
        if outcome == "done":
            image_bytes, content_type = await download_media(url)
            await self._finalize_ai_success(
                account_id=account_id,
                job_id=job_id,
                image_bytes=image_bytes,
                content_type=content_type,
                source_rel=self._job_source_rel(job),
            )
            return "recovered"
        if outcome == "failed":
            await self._fail_job(
                account_id=account_id,
                job_id=job_id,
                error_message="GPTunnel сообщил об ошибке генерации",
            )
            return "failed"
        # pending — ещё считается, дадим шанс на следующем тике.
        return "skipped"

    async def list_admin_generation_jobs(
        self, *, job_id: int | None, before_id: int | None,
        generation_type: str | None, status: str | None, limit: int,
    ) -> dict:
        rows = await self.repo.list_admin_generation_jobs(
            job_id=job_id, before_id=before_id, generation_type=generation_type,
            status=status, limit=limit + 1,
        )
        return {
            "items": [{**row, "id": str(row["id"])} for row in rows[:limit]],
            "next_before_id": str(rows[limit - 1]["id"]) if len(rows) > limit else None,
        }

    async def get_admin_generation_job(self, job_id: int) -> dict | None:
        job = await self.repo.get_admin_generation_job(job_id)
        if job is None:
            return None
        meta = job.pop("meta") or {}
        if isinstance(meta, str):
            meta = json.loads(meta)
        snapshot = meta.get("provider_input")
        inputs = snapshot["images"] if snapshot is not None else [
            {"role": role, "url": meta[key]}
            for role, key in (("source", "source_image_url"), ("markup", "markup_image_url"))
            if meta.get(key)
        ]
        deleted = job["result_deleted"]
        tryon_products = []
        if job["generation_type"] == "tryon" and not deleted and meta.get("placements"):
            tryon_products = await self._admin_tryon_products(meta["placements"], inputs)
        return {
            **job, "id": str(job["id"]), "prompt": job["resolved_prompt"],
            "prompt_submitted": bool(job["provider_request_id"]),
            "model": snapshot["model"] if snapshot is not None else None,
            "inputs": [] if deleted else inputs, "inputs_complete": snapshot is not None,
            "tryon_products": tryon_products,
            "result_url": None if deleted else job["result_url"],
            "thumbnail_url": None if deleted else job["thumbnail_url"],
            "error": short_error((job.get("error_message") or "").strip()),
        }

    async def _admin_tryon_products(self, placements: list[dict], inputs: list[dict]) -> list[dict]:
        product_ids = [placement["product_id"] for placement in placements]
        unique_ids = list(dict.fromkeys(product_ids))
        catalog = await self.repo.get_tryon_catalog_products(unique_ids)
        references = [index for index, image in enumerate(inputs) if image["role"] == "reference"]
        # The provider gets one reference per product in order of first appearance.
        # A missing photo shifts the positions, so only pair a full set.
        reference_indices = (
            dict(zip(unique_ids, references, strict=True))
            if len(references) == len(unique_ids)
            else {}
        )
        products = []
        for product_id in product_ids:
            product = catalog.get(product_id, {})
            input_index = reference_indices.get(product_id)
            products.append(
                {
                    "product_id": product_id,
                    "name": product.get("name"),
                    "image_url": (
                        inputs[input_index]["url"]
                        if input_index is not None
                        else product.get("image_url")
                    ),
                    "input_index": input_index,
                }
            )
        return products

    async def get_job_status(self, *, account_id: int, job_id: int) -> dict:
        job = await self.repo.get_job_status(account_id=account_id, job_id=job_id)
        if job is None:
            raise NotFoundError("Задача генерации не найдена")
        return job

    async def _current_generation_price(self) -> int:
        price = await self.repo.get_generation_price()
        if price is None:
            return settings.PHOTO_GENERATION_COST
        return price

    async def get_price(self) -> PhotoGenerationPriceResponse:
        return PhotoGenerationPriceResponse(price=await self._current_generation_price())

    async def admin_get_gptunnel_balance(self) -> PhotoGenerationGptunnelBalanceResponse:
        """Баланс счёта GPTunnel. Бросает GptunnelError при проблемах с провайдером."""
        data = await gptunnel_get_balance()
        credit_limit = data.get("creditLimit")
        return PhotoGenerationGptunnelBalanceResponse(
            balance=float(data.get("balance", 0) or 0),
            credit_limit=float(credit_limit) if credit_limit is not None else None,
        )

    async def admin_get_gptunnel_health(self) -> GptunnelHealthResponse:
        """Состояние связи с провайдером: последняя проверка и недавние сбои."""
        data = await gptunnel_health.snapshot(GptunnelIncidentsRepository(self.repo.pool))
        return GptunnelHealthResponse(**data)

    async def admin_get_stats(self) -> PhotoGenerationAdminStatsResponse:
        generated_today = await self.repo.count_generated_photos_today()
        return PhotoGenerationAdminStatsResponse(generated_today=generated_today)

    async def admin_get_price(self) -> PhotoGenerationPriceAdminResponse:
        row = await self.repo.get_pricing()
        if row is None:
            # Лениво создаём строку-синглтон со стартовой ценой из конфига.
            row = await self.repo.set_generation_price(
                price=settings.PHOTO_GENERATION_COST,
                admin_user_id=None,
            )
        return PhotoGenerationPriceAdminResponse(**row)

    async def admin_set_price(
        self,
        *,
        price: int,
        admin_user_id: int | None,
    ) -> PhotoGenerationPriceAdminResponse:
        row = await self.repo.set_generation_price(
            price=price,
            admin_user_id=admin_user_id,
        )
        return PhotoGenerationPriceAdminResponse(**row)

    # --- prompt templates ---

    async def _prompt_setting(self, key: str) -> str:
        """Каркасная настройка из БД с деградированным дефолтом."""
        value = await self.repo.get_prompt_setting(key)
        if value is None:
            return _DEFAULT_PROMPT_SETTINGS.get(key, "")
        return value

    async def build_redesign_prompt(
        self,
        *,
        mode: str,
        room_id: int | None,
        building_type_id: int | None,
        style_id: int,
        product_ids: list[int],
        room_dimensions: str | None = None,
    ) -> str:
        scope = "interior" if mode == "interior" else "architecture"

        # 1) Глобальный каркас (редактируется админами): кто мы, что первое фото —
        #    исходник, что сохраняем геометрию и т.д.
        base = await self._prompt_setting(f"base_{scope}")

        # 2) Per-pair описание (комната/тип × стиль): палитра, материалы, мебель.
        #    Необязательное уточнение: если оно есть, заменяет собой части.
        template = await self.repo.get_prompt_template(
            scope=scope,
            room_id=room_id,
            building_type_id=building_type_id,
            style_id=style_id,
        )
        if template is not None:
            parts = [base, template]
        else:
            # Парного шаблона нет — собираем описание из частей: комната (или
            # тип здания) и стиль по отдельности. Незаполненная часть
            # заменяется названием из справочника: генерация не должна
            # отказывать из-за того, что в админке не написан текст.
            context = await self.repo.get_redesign_prompt_context(
                scope=scope,
                room_id=room_id,
                building_type_id=building_type_id,
                style_id=style_id,
            )
            target_label = "Room type" if scope == "interior" else "Building type"
            target_part = context.get("target_prompt") or (
                f"{target_label}: {context['target_name']}."
                if context.get("target_name")
                else ""
            )
            style_part = context.get("style_prompt") or (
                f"Target style: {context['style_name']}."
                if context.get("style_name")
                else ""
            )
            parts = [base, target_part, style_part]

        if scope == "interior" and room_dimensions:
            parts.append(
                (await self._prompt_setting("room_dimensions_instruction")).replace(
                    "{dimensions}", room_dimensions
                )
            )

        # 3) Инструкция про товары и порядок входных изображений. Добавляем только
        #    если товары реально есть — иначе слот {products} удаляется ниже.
        if product_ids:
            # Жёстко: не собираем частичный промпт. Если товар не нашёлся
            # (не существует / удалён), пользователь получит ошибку, а не
            # «молча» урезанную генерацию без запрошенного предмета.
            infos = await self._product_prompt_infos(product_ids)
            parts.append(await self._prompt_setting("products_instruction"))

            # Картинки товаров уходят в модель по возрастанию product_id и
            # только у товаров с фото (get_job_product_image_urls), первая
            # картинка — комната. Нумеруем описания так же, иначе модель не
            # знает, какое фото к какому названию относится.
            image_counts = await self.repo.get_product_image_counts(product_ids)
            lines = []
            image_no = 1
            for pid in sorted(set(product_ids)):
                if image_counts.get(pid, 0) > 0:
                    image_no += 1
                    lines.append(f"image {image_no} — {infos[pid].description}")
                else:
                    lines.append(f"no reference image — {infos[pid].description}")
            products_text = "; ".join(lines)
            parts.extend(await self._product_extra_instructions(infos.values()))
        else:
            products_text = ""

        composed = "\n\n".join(part for part in parts if part and part.strip())

        # Единый проход подстановки слота по всему собранному промпту.
        if products_text:
            composed = composed.replace("{products}", products_text)
        else:
            # Удаляем строки со слотом, чтобы не осталось висячего текста.
            composed = "\n".join(
                ln for ln in composed.splitlines() if "{products}" not in ln
            )

        # Чистим хвостовые пробелы и пустые строки.
        return "\n".join(
            line.rstrip() for line in composed.splitlines() if line.strip()
        ).strip()

    async def _product_prompt_infos(
        self, product_ids: list[int]
    ) -> dict[int, ProductPromptInfo]:
        """Описания товаров для промпта: категория, размеры, цвет, материал.

        Отсутствующий товар → NotFoundError, чтобы не списать баланс за
        генерацию без запрошенного предмета.
        """
        unique_ids = list(dict.fromkeys(product_ids))
        facts = await self.repo.get_product_prompt_facts(
            unique_ids, list(PROMPT_ATTRIBUTE_IDS)
        )
        missing = [pid for pid in unique_ids if pid not in facts]
        if missing:
            raise NotFoundError(f"Товары не найдены: {missing}")
        surface_ids = settings.photo_generation_surface_category_ids
        return {pid: describe_product(facts[pid], surface_ids) for pid in unique_ids}

    async def _product_extra_instructions(self, infos) -> list[str]:
        """Правила, которые нужны только при определённых товарах в запросе."""
        infos = list(infos)
        extra = []
        if any(info.is_surface for info in infos):
            extra.append(await self._prompt_setting("surface_materials_instruction"))
        if any(info.has_size for info in infos):
            extra.append(await self._prompt_setting("product_scale_instruction"))
        return extra

    async def build_tryon_prompt(
        self,
        *,
        product_ids_in_order: list[int],
        room_dimensions: str | None = None,
    ) -> str:
        """Собирает промпт примерки: каркас + «рамка N → товар» по порядку.

        product_ids_in_order — id товаров в порядке placements (i-й = рамка i+1),
        дубликаты допустимы: картинка у такого товара одна. Отсутствующий товар → NotFoundError (как в redesign,
        чтобы не списать баланс за частичную генерацию).
        """
        base = await self._prompt_setting("base_tryon")
        instruction = await self._prompt_setting("tryon_products_instruction")

        infos = await self._product_prompt_infos(product_ids_in_order)

        # Картинки товаров идут после двух снимков комнаты, по одной на товар в
        # порядке первого появления (get_job_tryon_product_image_urls), поэтому
        # повтор товара в другой рамке ссылается на ту же картинку.
        image_numbers = tryon_product_image_numbers(product_ids_in_order)
        items = "; ".join(
            f"box {idx}: image {image_numbers[pid]} — {infos[pid].description}"
            for idx, pid in enumerate(product_ids_in_order, start=1)
        )
        instruction = instruction.replace("{items}", items)
        parts = [base, instruction]
        parts.extend(await self._product_extra_instructions(infos.values()))
        if room_dimensions:
            parts.append(
                (await self._prompt_setting("room_dimensions_instruction")).replace(
                    "{dimensions}", room_dimensions
                )
            )
        parts = [p for p in parts if p and p.strip()]
        composed = "\n\n".join(parts)
        return "\n".join(
            line.rstrip() for line in composed.splitlines() if line.strip()
        ).strip()

    async def list_prompt_settings(self) -> list[dict]:
        """Каркасные настройки из БД, дополненные дефолтами для отсутствующих ключей."""
        stored = {row["key"]: row for row in await self.repo.list_prompt_settings()}
        result = []
        for key in _PROMPT_SETTING_KEYS:
            if key in stored:
                result.append(stored[key])
            else:
                result.append(
                    {
                        "key": key,
                        "value": _DEFAULT_PROMPT_SETTINGS[key],
                        "updated_by": None,
                        "updated_at": None,
                    }
                )
        return result

    async def update_prompt_setting(self, *, key: str, value: str, admin_id: int) -> dict:
        if key not in _PROMPT_SETTING_KEYS:
            raise NotFoundError("Неизвестный ключ настройки промпта")
        return await self.repo.upsert_prompt_setting(
            key=key, value=_normalize_prompt_text(value), updated_by=admin_id
        )

    async def list_prompt_parts(self) -> list[dict]:
        return await self.repo.list_prompt_parts()

    async def update_prompt_part(
        self, *, kind: str, ref_id: int, prompt: str, admin_id: int | None
    ) -> dict:
        if kind not in _PROMPT_PART_KINDS:
            raise NotFoundError("Неизвестный вид описания")
        target = await self.repo.prompt_part_target_name(kind=kind, ref_id=ref_id)
        if target is None:
            raise NotFoundError("Стиль, комната или тип здания не найдены")

        text = _normalize_prompt_text(prompt)
        if not text:
            # Пустое описание = «описания нет»: промпт вернётся к названию.
            await self.repo.delete_prompt_part(kind=kind, ref_id=ref_id)
            return {"kind": kind, "ref_id": ref_id, "prompt": None, **target}
        row = await self.repo.upsert_prompt_part(
            kind=kind, ref_id=ref_id, prompt=text, updated_by=admin_id
        )
        return {**row, **target}

    async def list_prompt_templates(self) -> list[dict]:
        return await self.repo.list_prompt_templates()

    async def get_prompt_template(self, template_id: int) -> dict:
        tpl = await self.repo.get_prompt_template_by_id(template_id)
        if tpl is None:
            raise NotFoundError("Шаблон промпта не найден")
        return tpl

    async def create_prompt_template(self, *, data, admin_id: int) -> dict:
        data.prompt = _normalize_prompt_text(data.prompt)
        return await self.repo.create_prompt_template(data=data, updated_by=admin_id)

    async def update_prompt_template(self, *, template_id: int, data, admin_id: int) -> dict:
        updated = await self.repo.update_prompt_template(
            template_id=template_id,
            prompt=_normalize_prompt_text(data.prompt) if data.prompt is not None else None,
            is_active=data.is_active,
            updated_by=admin_id,
        )
        if updated is None:
            raise NotFoundError("Шаблон промпта не найден")
        return updated

    async def delete_prompt_template(self, template_id: int) -> None:
        if not await self.repo.delete_prompt_template(template_id):
            raise NotFoundError("Шаблон промпта не найден")

    async def is_generation_enabled(self) -> bool:
        """Рубильник генерации; отсутствие строки настроек = включена.

        Выключать генерацию должно явное действие админа, а не ненакатанная
        миграция 135.
        """
        row = await self.repo.get_generation_settings()
        if row is None:
            return True
        return bool(row["generation_enabled"])

    async def get_generation_settings(self) -> PhotoGenerationSettingsResponse:
        row = await self.repo.get_generation_settings()
        if row is None:
            return PhotoGenerationSettingsResponse(generation_enabled=True)
        return PhotoGenerationSettingsResponse(**row)

    async def update_generation_settings(
        self, *, generation_enabled: bool, admin_id: int | None
    ) -> PhotoGenerationSettingsResponse:
        row = await self.repo.update_generation_settings(
            generation_enabled=generation_enabled,
            updated_by=admin_id,
        )
        await record_user_activity(
            self.repo.pool,
            actor_user_id=admin_id,
            action=ActivityAction.SETTINGS_CHANGED,
            entity_type=ActivityEntity.SETTINGS,
            metadata={"scope": "photo_generation", "generation_enabled": generation_enabled},
        )
        return PhotoGenerationSettingsResponse(**row)

    async def get_balance(self, *, account_id: int) -> PhotoGenerationBalanceResponse:
        balance = await self.repo.get_balance(account_id=account_id)
        if balance is None:
            raise NotFoundError("Аккаунт не найден")
        # Настроек может не быть (миграции 134/135 не применены) — дефолты
        # те же, на которые откатываются сами проверки: порог из конфига,
        # рубильники включены.
        balance = {
            **balance,
            "topup_min_kopecks": (
                balance.get("topup_min_kopecks")
                if balance.get("topup_min_kopecks") is not None
                else settings.PAYMENT_TOPUP_MIN_KOPECKS
            ),
            "topup_enabled": (
                balance["topup_enabled"]
                if balance.get("topup_enabled") is not None
                else True
            ),
            "generation_enabled": (
                balance["generation_enabled"]
                if balance.get("generation_enabled") is not None
                else True
            ),
        }
        return PhotoGenerationBalanceResponse(**balance)

    async def list_transactions(
        self,
        *,
        account_id: int,
        page: int,
        page_size: int,
    ) -> PhotoGenerationTransactionListResponse:
        items, total = await self.repo.list_transactions(
            account_id=account_id,
            page=page,
            page_size=page_size,
        )
        return PhotoGenerationTransactionListResponse(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
        )

    async def admin_set_balance(
        self,
        *,
        data: PhotoGenerationAdminSetBalanceRequest,
        admin_user_id: int | None,
    ) -> PhotoGenerationAdminSetBalanceResponse:
        idempotency_key = (
            f"admin-balance-set:{data.account_id}:{secrets.token_urlsafe(24)}"
        )
        try:
            result = await self.repo.set_balance(
                account_id=data.account_id,
                target_balance=data.balance,
                admin_user_id=admin_user_id,
                reason=data.reason,
                idempotency_key=idempotency_key,
            )
        except BalanceBelowReservedError:
            raise HTTPException(
                status_code=409,
                detail="Нельзя установить баланс ниже зарезервированной суммы",
            )
        return PhotoGenerationAdminSetBalanceResponse(**result)

    async def list_generated_photos(
        self,
        *,
        account_id: int,
        folder_id: int | None,
        page: int,
        page_size: int,
    ) -> GeneratedPhotoListResponse:
        items, total = await self.repo.list_generated_photos(
            account_id=account_id,
            folder_id=folder_id,
            page=page,
            page_size=page_size,
        )
        return GeneratedPhotoListResponse(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
        )

    async def delete_photos(self, *, account_id: int, photo_ids: list[int]) -> int:
        return await self.repo.soft_delete_photos(account_id=account_id, photo_ids=photo_ids)

    async def create_folder(self, *, account_id: int, data: PhotoFolderCreate) -> dict:
        return await self.repo.create_folder(account_id=account_id, name=data.name)

    async def list_folders(self, *, account_id: int) -> list[dict]:
        return await self.repo.list_folders(account_id=account_id)

    async def update_folder(
        self,
        *,
        account_id: int,
        folder_id: int,
        data: PhotoFolderUpdate,
    ) -> dict:
        folder = await self.repo.update_folder(
            account_id=account_id,
            folder_id=folder_id,
            name=data.name,
        )
        if folder is None:
            raise NotFoundError("Папка не найдена")
        return folder

    async def delete_folder(self, *, account_id: int, folder_id: int) -> None:
        deleted = await self.repo.delete_folder(account_id=account_id, folder_id=folder_id)
        if not deleted:
            raise NotFoundError("Папка не найдена")

    async def move_photos_to_folder(
        self,
        *,
        account_id: int,
        folder_id: int,
        photo_ids: list[int],
    ) -> int:
        folder_exists = await self.repo.folder_exists(account_id=account_id, folder_id=folder_id)
        if not folder_exists:
            raise NotFoundError("Папка не найдена")
        return await self.repo.move_photos_to_folder(
            account_id=account_id,
            folder_id=folder_id,
            photo_ids=photo_ids,
        )

    async def remove_photos_from_folder(
        self,
        *,
        account_id: int,
        folder_id: int,
        photo_ids: list[int],
    ) -> int:
        folder_exists = await self.repo.folder_exists(account_id=account_id, folder_id=folder_id)
        if not folder_exists:
            raise NotFoundError("Папка не найдена")
        return await self.repo.remove_photos_from_folder(
            account_id=account_id,
            folder_id=folder_id,
            photo_ids=photo_ids,
        )
