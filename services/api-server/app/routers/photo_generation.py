import json
from typing import Annotated

import asyncpg
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Path,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import ValidationError

from app.clients.gptunnel import GptunnelError
from app.database import get_db_pool
from app.exceptions import NotFoundError
from app.models.photo_generation import (
    AdminPhotoGenerationDetail,
    AdminPhotoGenerationPage,
    BeforeAfterPhotoAdminResponse,
    BuildingTypeResponse,
    GeneratedPhotoListResponse,
    GptunnelHealthResponse,
    PhotoFolderCreate,
    PhotoFolderResponse,
    PhotoFolderUpdate,
    PhotoGenerationAcceptedResponse,
    PhotoGenerationAdminSetBalanceRequest,
    PhotoGenerationAdminSetBalanceResponse,
    PhotoGenerationAdminStatsResponse,
    PhotoGenerationAuthContext,
    PhotoGenerationBalanceResponse,
    PhotoGenerationBeforeAfterPageResponse,
    PhotoGenerationFolderPhotosPayload,
    PhotoGenerationGptunnelBalanceResponse,
    PhotoGenerationJobStatusResponse,
    PhotoGenerationOptionsResponse,
    PhotoGenerationPresetAdminResponse,
    PhotoGenerationPriceAdminResponse,
    PhotoGenerationPriceResponse,
    PhotoGenerationPriceUpdateRequest,
    PhotoGenerationProjectAdminResponse,
    PhotoGenerationRequestCreate,
    PhotoGenerationSettingsResponse,
    PhotoGenerationSettingsUpdateRequest,
    PhotoGenerationStatus,
    PhotoGenerationStyleResponse,
    PhotoGenerationTransactionListResponse,
    PhotoGenerationType,
    PhotoIdsPayload,
    Placement,
    PromptPartResponse,
    PromptPartUpdateRequest,
    PromptSettingResponse,
    PromptSettingUpdateRequest,
    PromptTemplateAdminResponse,
    PromptTemplateCreateRequest,
    PromptTemplateUpdateRequest,
)
from app.redis import get_redis
from app.repositories.photo_generation import PhotoGenerationRepository
from app.services.photo_generation import (
    _ALLOWED_IMAGE_TYPES,
    _MAX_IMAGE_SIZE,
    PhotoGenerationService,
)
from app.utils import security
from app.utils.admin_auth import AdminUserDep
from app.utils.images import normalize_orientation, render_placement_markers

router = APIRouter(prefix="/photo-generation", tags=["Photo Generation"])
admin_history_router = APIRouter(prefix="/admin/photo-generation", tags=["Photo Generation"])
_MAX_JOB_ID = 2**63 - 1
_bearer = HTTPBearer(auto_error=False)
_MOBILE_SESSION_PREFIX = "session:mobile:"


def _parse_product_ids(raw: str | None) -> list[int]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid product_ids",
        )
    if not isinstance(value, list) or not all(isinstance(item, int) for item in value):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid product_ids",
        )
    return value


def _parse_placements(raw: str | None) -> list[dict]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid placements",
        )
    if not isinstance(value, list):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid placements",
        )
    return value


def get_photo_generation_repository(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> PhotoGenerationRepository:
    return PhotoGenerationRepository(pool)


def get_photo_generation_service(
    repo: PhotoGenerationRepository = Depends(get_photo_generation_repository),
) -> PhotoGenerationService:
    return PhotoGenerationService(repo)


async def get_photo_generation_auth_context(
    redis=Depends(get_redis),
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> PhotoGenerationAuthContext:
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    raw = await redis.get(f"{_MOBILE_SESSION_PREFIX}{credentials.credentials}")
    if raw is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    if isinstance(raw, bytes):
        raw = raw.decode()

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    if not isinstance(payload, dict):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    oauth_account_id = payload.get("oauth_account_id")
    refresh_token_hash = payload.get("refresh_token_hash")
    if not isinstance(oauth_account_id, int) or not isinstance(refresh_token_hash, str):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    if not refresh_token_hash:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    return PhotoGenerationAuthContext(
        oauth_account_id=oauth_account_id,
        refresh_token_hash=refresh_token_hash,
    )


PhotoGenerationServiceDep = Annotated[
    PhotoGenerationService,
    Depends(get_photo_generation_service),
]
PhotoGenerationAuthDep = Annotated[
    PhotoGenerationAuthContext,
    Depends(get_photo_generation_auth_context),
]


@router.get("/options", response_model=PhotoGenerationOptionsResponse)
async def get_photo_generation_options(
    service: PhotoGenerationServiceDep,
):
    return await service.get_options()


@router.get("/styles", response_model=list[PhotoGenerationStyleResponse])
async def list_photo_generation_styles(
    service: PhotoGenerationServiceDep,
):
    return await service.list_styles()


@router.get("/before-after", response_model=PhotoGenerationBeforeAfterPageResponse)
async def get_before_after_page(
    service: PhotoGenerationServiceDep,
):
    return await service.get_before_after_page()


@router.get("/admin/before-after/photos", response_model=list[BeforeAfterPhotoAdminResponse])
async def list_admin_before_after_photos(
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.list_admin_before_after_photos()


@router.post(
    "/admin/before-after/photos",
    response_model=BeforeAfterPhotoAdminResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_admin_before_after_photo(
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
    before_file: UploadFile = File(...),
    after_file: UploadFile = File(...),
    sort_order: int = Form(0),
    is_active: bool = Form(True),
):
    return await service.create_before_after_photo(
        before_file=before_file,
        after_file=after_file,
        sort_order=sort_order,
        is_active=is_active,
    )


@router.patch("/admin/before-after/photos/{photo_id}", response_model=BeforeAfterPhotoAdminResponse)
async def update_admin_before_after_photo(
    photo_id: int,
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
    before_file: UploadFile | None = File(None),
    after_file: UploadFile | None = File(None),
    sort_order: int | None = Form(None),
    is_active: bool | None = Form(None),
):
    return await service.update_before_after_photo(
        photo_id=photo_id,
        before_file=before_file,
        after_file=after_file,
        sort_order=sort_order,
        is_active=is_active,
    )


@router.delete("/admin/before-after/photos/{photo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_admin_before_after_photo(
    photo_id: int,
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    await service.delete_before_after_photo(photo_id)


@router.get("/admin/before-after/presets", response_model=list[PhotoGenerationPresetAdminResponse])
async def list_admin_before_after_presets(
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.list_admin_presets()


@router.post(
    "/admin/before-after/presets",
    response_model=PhotoGenerationPresetAdminResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_admin_before_after_preset(
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
    file: UploadFile = File(...),
    mode: str = Form(...),
    style_id: int = Form(...),
    room_id: int | None = Form(None),
    building_type_id: int | None = Form(None),
    sort_order: int = Form(0),
    is_active: bool = Form(True),
):
    return await service.create_preset(
        file=file,
        mode=mode,
        room_id=room_id,
        building_type_id=building_type_id,
        style_id=style_id,
        sort_order=sort_order,
        is_active=is_active,
    )


@router.patch(
    "/admin/before-after/presets/{preset_id}",
    response_model=PhotoGenerationPresetAdminResponse,
)
async def update_admin_before_after_preset(
    preset_id: int,
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
    file: UploadFile | None = File(None),
    mode: str | None = Form(None),
    style_id: int | None = Form(None),
    room_id: int | None = Form(None),
    building_type_id: int | None = Form(None),
    sort_order: int | None = Form(None),
    is_active: bool | None = Form(None),
):
    return await service.update_preset(
        preset_id=preset_id,
        file=file,
        mode=mode,
        room_id=room_id,
        building_type_id=building_type_id,
        style_id=style_id,
        sort_order=sort_order,
        is_active=is_active,
    )


@router.delete("/admin/before-after/presets/{preset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_admin_before_after_preset(
    preset_id: int,
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    await service.delete_preset(preset_id)


@router.get(
    "/admin/before-after/projects",
    response_model=list[PhotoGenerationProjectAdminResponse],
)
async def list_admin_before_after_projects(
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.list_admin_project_placeholders()


@router.post(
    "/admin/before-after/projects",
    response_model=PhotoGenerationProjectAdminResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_admin_before_after_project(
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
    file: UploadFile = File(...),
    sort_order: int = Form(0),
    is_active: bool = Form(True),
):
    return await service.create_project_placeholder(
        file=file,
        sort_order=sort_order,
        is_active=is_active,
    )


@router.delete("/admin/before-after/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_admin_before_after_project(
    project_id: int,
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    await service.delete_project_placeholder(project_id)


@router.post("/styles/{style_id}/image", response_model=PhotoGenerationStyleResponse)
async def upload_photo_generation_style_image(
    style_id: int,
    service: PhotoGenerationServiceDep,
    file: UploadFile = File(...),
    current_user: dict = Depends(security.get_current_user),
):
    security.check_admin(current_user, "upload photo generation style images")
    return await service.upload_style_image(style_id, file)


@router.post("/facade-styles/{style_id}/image", response_model=PhotoGenerationStyleResponse)
async def upload_photo_generation_facade_style_image(
    style_id: int,
    service: PhotoGenerationServiceDep,
    file: UploadFile = File(...),
    current_user: dict = Depends(security.get_current_user),
):
    security.check_admin(current_user, "upload photo generation facade style images")
    return await service.upload_facade_style_image(style_id, file)


@router.post("/building-types/{building_type_id}/image", response_model=BuildingTypeResponse)
async def upload_photo_generation_building_type_image(
    building_type_id: int,
    service: PhotoGenerationServiceDep,
    file: UploadFile = File(...),
    current_user: dict = Depends(security.get_current_user),
):
    security.check_admin(current_user, "upload photo generation building type images")
    return await service.upload_building_type_image(building_type_id, file)


@router.post(
    "/requests",
    response_model=PhotoGenerationAcceptedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_photo_generation_request(
    background_tasks: BackgroundTasks,
    service: PhotoGenerationServiceDep,
    auth: PhotoGenerationAuthDep,
    file: UploadFile | None = File(None),
    generation_type: str = Form("redesign"),
    mode: str | None = Form(None),
    style_id: int | None = Form(None),
    room_id: int | None = Form(None),
    building_type_id: int | None = Form(None),
    product_ids: str | None = Form(None),
    placements: str | None = Form(None),
    folder_id: int | None = Form(None),
    prompt: str | None = Form(None),
    room_length_m: float | None = Form(None),
    room_width_m: float | None = Form(None),
    room_height_m: float | None = Form(None),
    idempotency_key: str = Form(...),
):
    try:
        try:
            data = PhotoGenerationRequestCreate(
                generation_type=generation_type,
                mode=mode,
                room_id=room_id,
                building_type_id=building_type_id,
                style_id=style_id,
                product_ids=_parse_product_ids(product_ids),
                placements=_parse_placements(placements),
                folder_id=folder_id,
                prompt=prompt,
                room_length_m=room_length_m,
                room_width_m=room_width_m,
                room_height_m=room_height_m,
                idempotency_key=idempotency_key,
            )
        except ValidationError as e:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(e),
            )
        result = await service.create_request(
            oauth_account_id=auth.oauth_account_id,
            data=data,
            file=file,
        )
        background_tasks.add_task(
            service.run_generation,
            auth.oauth_account_id,
            result["id"],
        )
        return result
    except NotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post(
    "/requests/tryon-preview",
    responses={200: {"content": {"image/*": {}}}},
)
async def preview_tryon_markup(
    auth: PhotoGenerationAuthDep,
    file: UploadFile = File(...),
    placements: str = Form(...),
):
    """Дев-инструмент: принимает то же тело, что и tryon-запрос (фото + placements),
    и возвращает само фото с нарисованными рамками — ровно как его увидит нейросеть.

    Ничего не генерирует, баланс не трогает, задачу не создаёт (БД не нужна). Нужен,
    чтобы глазами проверить, как сервер размечает координаты (EXIF-нормализация +
    пронумерованные рамки) перед отправкой настоящего запроса.
    """
    # Та же проверка файла, что и в боевом пути (тип/размер).
    content_type = file.content_type or ""
    if content_type not in _ALLOWED_IMAGE_TYPES:
        raise HTTPException(
            status_code=400,
            detail="Invalid image type. Allowed: PNG, JPEG, WebP",
        )

    raw_placements = _parse_placements(placements)
    if not raw_placements:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="placements обязательны",
        )
    if len(raw_placements) > 10:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="placements: максимум 10 рамок",
        )
    try:
        parsed = [Placement(**p) for p in raw_placements]
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(e),
        )

    await file.seek(0)
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="File is empty")
    if len(raw_bytes) > _MAX_IMAGE_SIZE:
        raise HTTPException(status_code=400, detail="File size exceeds 10 MB")

    file_bytes = normalize_orientation(raw_bytes)
    marked = render_placement_markers(
        file_bytes,
        [(p.box.x, p.box.y, p.box.w, p.box.h) for p in parsed],
    )
    return Response(content=marked, media_type=file.content_type or "image/jpeg")


@router.get("/price", response_model=PhotoGenerationPriceResponse)
async def get_photo_generation_price(
    service: PhotoGenerationServiceDep,
):
    return await service.get_price()


@admin_history_router.get("/jobs", response_model=AdminPhotoGenerationPage)
async def admin_generation_history(
    response: Response,
    _: AdminUserDep,
    service: PhotoGenerationServiceDep,
    id: Annotated[int | None, Query(ge=1, le=_MAX_JOB_ID)] = None,
    before_id: Annotated[int | None, Query(ge=1, le=_MAX_JOB_ID)] = None,
    generation_type: PhotoGenerationType | None = None,
    status: PhotoGenerationStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return await service.list_admin_generation_jobs(
        job_id=id, before_id=before_id, generation_type=generation_type, status=status, limit=limit
    )


@admin_history_router.get("/jobs/{job_id}", response_model=AdminPhotoGenerationDetail)
async def admin_generation_history_detail(
    response: Response, _: AdminUserDep, service: PhotoGenerationServiceDep,
    job_id: Annotated[int, Path(ge=1, le=_MAX_JOB_ID)],
) -> dict:
    job = await service.get_admin_generation_job(job_id)
    if job is None:
        raise HTTPException(404, "Генерация не найдена", headers={"Cache-Control": "no-store"})
    response.headers["Cache-Control"] = "no-store"
    return job


@router.get("/admin/stats", response_model=PhotoGenerationAdminStatsResponse)
async def admin_get_photo_generation_stats(
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.admin_get_stats()


@router.get(
    "/admin/gptunnel-balance",
    response_model=PhotoGenerationGptunnelBalanceResponse,
)
async def admin_get_gptunnel_balance(
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    try:
        return await service.admin_get_gptunnel_balance()
    except GptunnelError as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(e),
        )


@router.get("/admin/gptunnel-health", response_model=GptunnelHealthResponse)
async def admin_get_gptunnel_health(
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    """Последняя фоновая проверка связи с провайдером и журнал недавних сбоев."""
    return await service.admin_get_gptunnel_health()


@router.get("/admin/price", response_model=PhotoGenerationPriceAdminResponse)
async def admin_get_photo_generation_price(
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.admin_get_price()


@router.put("/admin/price", response_model=PhotoGenerationPriceAdminResponse)
async def admin_set_photo_generation_price(
    data: PhotoGenerationPriceUpdateRequest,
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.admin_set_price(
        price=data.price,
        admin_user_id=current_user.get("id"),
    )


@router.get(
    "/admin/prompt-settings",
    response_model=list[PromptSettingResponse],
)
async def list_admin_prompt_settings(
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.list_prompt_settings()


@router.put(
    "/admin/prompt-settings/{key}",
    response_model=PromptSettingResponse,
)
async def update_admin_prompt_setting(
    key: str,
    data: PromptSettingUpdateRequest,
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    try:
        return await service.update_prompt_setting(
            key=key, value=data.value, admin_id=current_user.get("id")
        )
    except NotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.get(
    "/admin/prompt-parts",
    response_model=list[PromptPartResponse],
)
async def list_admin_prompt_parts(
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.list_prompt_parts()


@router.put(
    "/admin/prompt-parts/{kind}/{ref_id}",
    response_model=PromptPartResponse,
)
async def update_admin_prompt_part(
    kind: str,
    ref_id: int,
    data: PromptPartUpdateRequest,
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    try:
        return await service.update_prompt_part(
            kind=kind, ref_id=ref_id, prompt=data.prompt, admin_id=current_user.get("id")
        )
    except NotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.get(
    "/admin/prompt-templates",
    response_model=list[PromptTemplateAdminResponse],
)
async def list_admin_prompt_templates(
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.list_prompt_templates()


@router.post(
    "/admin/prompt-templates",
    response_model=PromptTemplateAdminResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_admin_prompt_template(
    data: PromptTemplateCreateRequest,
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.create_prompt_template(data=data, admin_id=current_user.get("id"))


@router.get(
    "/admin/prompt-templates/{template_id}",
    response_model=PromptTemplateAdminResponse,
)
async def get_admin_prompt_template(
    template_id: int,
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.get_prompt_template(template_id)


@router.patch(
    "/admin/prompt-templates/{template_id}",
    response_model=PromptTemplateAdminResponse,
)
async def update_admin_prompt_template(
    template_id: int,
    data: PromptTemplateUpdateRequest,
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.update_prompt_template(
        template_id=template_id, data=data, admin_id=current_user.get("id")
    )


@router.delete(
    "/admin/prompt-templates/{template_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_admin_prompt_template(
    template_id: int,
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    await service.delete_prompt_template(template_id)


@router.post(
    "/admin/balance",
    response_model=PhotoGenerationAdminSetBalanceResponse,
)
async def admin_set_photo_generation_balance(
    data: PhotoGenerationAdminSetBalanceRequest,
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.admin_set_balance(
        data=data,
        admin_user_id=current_user.get("id"),
    )


@router.get(
    "/admin/settings",
    response_model=PhotoGenerationSettingsResponse,
    summary="Получить настройки ИИ-генерации",
)
async def admin_get_photo_generation_settings(
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.get_generation_settings()


@router.put(
    "/admin/settings",
    response_model=PhotoGenerationSettingsResponse,
    summary="Включить/выключить ИИ-генерацию",
)
async def admin_update_photo_generation_settings(
    data: PhotoGenerationSettingsUpdateRequest,
    service: PhotoGenerationServiceDep,
    current_user: AdminUserDep,
):
    return await service.update_generation_settings(
        generation_enabled=data.generation_enabled,
        admin_id=current_user.get("id"),
    )


@router.get("/balance", response_model=PhotoGenerationBalanceResponse)
async def get_photo_generation_balance(
    service: PhotoGenerationServiceDep,
    auth: PhotoGenerationAuthDep,
):
    return await service.get_balance(account_id=auth.oauth_account_id)


@router.get("/transactions", response_model=PhotoGenerationTransactionListResponse)
async def list_photo_generation_transactions(
    service: PhotoGenerationServiceDep,
    auth: PhotoGenerationAuthDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return await service.list_transactions(
        account_id=auth.oauth_account_id,
        page=page,
        page_size=page_size,
    )


@router.get("/jobs/{job_id}", response_model=PhotoGenerationJobStatusResponse)
async def get_photo_generation_job_status(
    job_id: int,
    service: PhotoGenerationServiceDep,
    auth: PhotoGenerationAuthDep,
):
    try:
        return await service.get_job_status(
            account_id=auth.oauth_account_id,
            job_id=job_id,
        )
    except NotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.get("/photos", response_model=GeneratedPhotoListResponse)
async def list_generated_photos(
    service: PhotoGenerationServiceDep,
    auth: PhotoGenerationAuthDep,
    folder_id: int | None = Query(None, ge=1),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return await service.list_generated_photos(
        account_id=auth.oauth_account_id,
        folder_id=folder_id,
        page=page,
        page_size=page_size,
    )


@router.delete("/photos/{photo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_generated_photo(
    photo_id: int,
    service: PhotoGenerationServiceDep,
    auth: PhotoGenerationAuthDep,
):
    deleted = await service.delete_photos(account_id=auth.oauth_account_id, photo_ids=[photo_id])
    if deleted == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Photo not found")


@router.delete("/photos", status_code=status.HTTP_200_OK)
async def delete_generated_photos(
    data: PhotoIdsPayload,
    service: PhotoGenerationServiceDep,
    auth: PhotoGenerationAuthDep,
):
    deleted = await service.delete_photos(account_id=auth.oauth_account_id, photo_ids=data.ids)
    return {"deleted": deleted}


@router.post(
    "/folders",
    response_model=PhotoFolderResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_photo_folder(
    data: PhotoFolderCreate,
    service: PhotoGenerationServiceDep,
    auth: PhotoGenerationAuthDep,
):
    return await service.create_folder(account_id=auth.oauth_account_id, data=data)


@router.get("/folders", response_model=list[PhotoFolderResponse])
async def list_photo_folders(
    service: PhotoGenerationServiceDep,
    auth: PhotoGenerationAuthDep,
):
    return await service.list_folders(account_id=auth.oauth_account_id)


@router.patch("/folders/{folder_id}", response_model=PhotoFolderResponse)
async def update_photo_folder(
    folder_id: int,
    data: PhotoFolderUpdate,
    service: PhotoGenerationServiceDep,
    auth: PhotoGenerationAuthDep,
):
    try:
        return await service.update_folder(
            account_id=auth.oauth_account_id,
            folder_id=folder_id,
            data=data,
        )
    except NotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.delete("/folders/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_photo_folder(
    folder_id: int,
    service: PhotoGenerationServiceDep,
    auth: PhotoGenerationAuthDep,
):
    try:
        await service.delete_folder(account_id=auth.oauth_account_id, folder_id=folder_id)
    except NotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post("/folders/{folder_id}/photos")
async def add_photos_to_folder(
    folder_id: int,
    data: PhotoGenerationFolderPhotosPayload,
    service: PhotoGenerationServiceDep,
    auth: PhotoGenerationAuthDep,
):
    try:
        moved = await service.move_photos_to_folder(
            account_id=auth.oauth_account_id,
            folder_id=folder_id,
            photo_ids=data.photo_ids,
        )
        return {"moved": moved}
    except NotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.delete("/folders/{folder_id}/photos")
async def remove_photos_from_folder(
    folder_id: int,
    data: PhotoGenerationFolderPhotosPayload,
    service: PhotoGenerationServiceDep,
    auth: PhotoGenerationAuthDep,
):
    try:
        removed = await service.remove_photos_from_folder(
            account_id=auth.oauth_account_id,
            folder_id=folder_id,
            photo_ids=data.photo_ids,
        )
        return {"removed": removed}
    except NotFoundError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
