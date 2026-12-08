import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status

from app.config import settings
from app.database import get_db_pool
from app.exceptions import ValidationError
from app.models.room_mcp import (
    McpCatalogResponse,
    McpCategoryInspectResponse,
    McpCategoryProductsResponse,
    McpRoomCategoriesResponse,
    McpRoomCategoryChangeResponse,
    McpRoomCategoryPreviewRequest,
    McpRoomsResponse,
)
from app.models.rooms import RoomCategoryBatchRequest, RoomCategorySetRequest
from app.redis import SafeRedis, get_redis
from app.repositories.categories import CategoryRepository
from app.repositories.room_mcp import RoomMcpRepository
from app.repositories.rooms import RoomRepository
from app.services.room_mcp import RoomMcpService
from app.utils.token_compare import tokens_match

router = APIRouter(prefix="/internal/mcp", tags=["Internal MCP"])


def require_admin_token(x_admin_token: str = Header(default="")) -> None:
    if not tokens_match(x_admin_token, settings.ADMIN_TOKEN):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


def get_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
    redis: SafeRedis = Depends(get_redis),
) -> RoomMcpService:
    return RoomMcpService(
        RoomRepository(pool), CategoryRepository(pool), RoomMcpRepository(pool), redis
    )


@router.get("/catalog/categories", response_model=McpCatalogResponse)
async def get_catalog_categories(
    include_empty: bool = Query(True),
    _: None = Depends(require_admin_token),
    service: RoomMcpService = Depends(get_service),
) -> dict:
    return await service.get_catalog(include_empty)


@router.get("/catalog/categories/{category_id}/inspect", response_model=McpCategoryInspectResponse)
async def inspect_catalog_category(
    category_id: int,
    include_descendants: bool = Query(True),
    sample_limit: int = Query(10, ge=1, le=30),
    _: None = Depends(require_admin_token),
    service: RoomMcpService = Depends(get_service),
) -> dict:
    return await service.inspect_category(
        category_id, include_descendants=include_descendants, sample_limit=sample_limit
    )


@router.get(
    "/catalog/categories/{category_id}/products", response_model=McpCategoryProductsResponse
)
async def list_catalog_category_products(
    category_id: int,
    include_descendants: bool = Query(True),
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    search: str | None = Query(None, min_length=1, max_length=100),
    _: None = Depends(require_admin_token),
    service: RoomMcpService = Depends(get_service),
) -> dict:
    return await service.list_category_products(
        category_id,
        include_descendants=include_descendants,
        limit=limit,
        offset=offset,
        search=search,
    )


@router.get("/rooms", response_model=McpRoomsResponse)
async def list_rooms(
    _: None = Depends(require_admin_token),
    service: RoomMcpService = Depends(get_service),
) -> dict:
    return await service.list_rooms()


@router.get("/rooms/{room_id}/categories", response_model=McpRoomCategoriesResponse)
async def get_room_categories(
    room_id: int,
    _: None = Depends(require_admin_token),
    service: RoomMcpService = Depends(get_service),
) -> dict:
    return await service.get_room_categories(room_id)


@router.post("/rooms/{room_id}/categories/preview", response_model=McpRoomCategoryChangeResponse)
async def preview_room_categories(
    room_id: int,
    body: McpRoomCategoryPreviewRequest,
    _: None = Depends(require_admin_token),
    service: RoomMcpService = Depends(get_service),
) -> dict:
    try:
        return await service.preview_change(room_id, body.operation, body.category_ids)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/rooms/{room_id}/categories", response_model=McpRoomCategoryChangeResponse)
async def set_room_categories(
    room_id: int,
    body: RoomCategorySetRequest,
    _: None = Depends(require_admin_token),
    service: RoomMcpService = Depends(get_service),
) -> dict:
    try:
        return await service.apply_change(room_id, "set", body.category_ids)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/rooms/{room_id}/categories", response_model=McpRoomCategoryChangeResponse)
async def add_room_categories(
    room_id: int,
    body: RoomCategoryBatchRequest,
    _: None = Depends(require_admin_token),
    service: RoomMcpService = Depends(get_service),
) -> dict:
    try:
        return await service.apply_change(room_id, "add", body.category_ids)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/rooms/{room_id}/categories", response_model=McpRoomCategoryChangeResponse)
async def remove_room_categories(
    room_id: int,
    body: RoomCategoryBatchRequest,
    _: None = Depends(require_admin_token),
    service: RoomMcpService = Depends(get_service),
) -> dict:
    try:
        return await service.apply_change(room_id, "remove", body.category_ids)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
