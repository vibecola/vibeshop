import time

import asyncpg
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile

from app.clients.s3 import upload_image_stream
from app.database import get_db_pool
from app.models.support import (
    MarkReadRequest,
    MarkReadResponse,
    MessageCreate,
    MessageEdit,
    MessageResponse,
    TicketCreate,
    TicketDetailResponse,
    TicketListItem,
    UnreadCountResponse,
)
from app.repositories.support import SupportRepository
from app.services.support import SupportService
from app.utils import security

router = APIRouter(prefix="/support", tags=["Support"])

_ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
_MAX_SIZE = 20 * 1024 * 1024  # 20 МБ
_BUCKET = "support"


def get_support_service(
    request: Request,
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> SupportService:
    # Шина живых событий, если она поднята. Её отсутствие (нет Redis, тесты)
    # означает лишь, что клиенты не получат push и останутся на опросе.
    events = getattr(request.app.state, "support_events", None)
    return SupportService(SupportRepository(pool), events=events)


@router.post("/tickets", status_code=201, response_model=TicketDetailResponse)
async def create_ticket(
    body: TicketCreate,
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.create_ticket(body_model=body, current_user=current_user)


@router.get("/tickets", response_model=list[TicketListItem])
async def list_tickets(
    status: str = Query("active", pattern="^(active|closed)$"),
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.list_user_tickets(status_filter=status, current_user=current_user)


@router.get("/tickets/{ticket_id}", response_model=TicketDetailResponse)
async def get_ticket(
    ticket_id: int,
    mark_read: bool = Query(
        True,
        description=(
            "Отметить переписку прочитанной. Клиент с вебсокетом передаёт false "
            "и отмечает явно через POST /tickets/{id}/read: догоняющий запрос "
            "после разрыва связи не должен гасить бейдж в фоновой вкладке."
        ),
    ),
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.get_user_ticket(
        ticket_id=ticket_id, current_user=current_user, mark_read=mark_read
    )


@router.get("/tickets/{ticket_id}/messages", response_model=list[MessageResponse])
async def poll_messages(
    ticket_id: int,
    since: int = 0,
    mark_read: bool = Query(True, description="См. GET /tickets/{ticket_id}"),
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.poll_user_messages(
        ticket_id=ticket_id,
        since_id=since,
        current_user=current_user,
        mark_read=mark_read,
    )


@router.post("/tickets/{ticket_id}/read", response_model=MarkReadResponse)
async def mark_read(
    ticket_id: int,
    body: MarkReadRequest,
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    last_read_id = await service.mark_user_read(
        ticket_id=ticket_id,
        last_message_id=body.last_message_id,
        current_user=current_user,
    )
    return MarkReadResponse(last_read_id=last_read_id)


@router.post("/tickets/{ticket_id}/messages", status_code=201, response_model=MessageResponse)
async def post_message(
    ticket_id: int,
    body: MessageCreate,
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.post_user_message(
        ticket_id=ticket_id, body_model=body, current_user=current_user
    )


@router.patch("/messages/{message_id}", response_model=MessageResponse)
async def edit_message(
    message_id: int,
    body: MessageEdit,
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.edit_message(
        message_id=message_id, body_model=body, current_user=current_user
    )


@router.delete("/messages/{message_id}", status_code=204)
async def delete_message(
    message_id: int,
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    await service.delete_message(message_id=message_id, current_user=current_user)
    return Response(status_code=204)


@router.post("/tickets/{ticket_id}/close", status_code=204)
async def close_ticket(
    ticket_id: int,
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    await service.close_ticket(ticket_id=ticket_id, current_user=current_user)
    return Response(status_code=204)


@router.get("/unread-count", response_model=UnreadCountResponse)
async def unread_count(
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    count = await service.user_unread(current_user=current_user)
    return UnreadCountResponse(count=count)


@router.post("/images")
async def upload_support_image(
    file: UploadFile = File(..., description="Изображение для тех. поддержки (JPEG/PNG/WebP/GIF, до 20 МБ)"),
    current_user: dict = Depends(security.get_current_user),
):
    content_type = file.content_type or "image/jpeg"
    if content_type not in _ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Недопустимый тип файла: {content_type}. Разрешены: JPEG, PNG, WebP, GIF",
        )

    ext = (file.filename or "image.jpg").rsplit(".", 1)[-1].lower()
    filename = f"support_{current_user['id']}_{int(time.time())}.{ext}"

    # Потоком, а не `await file.read()`: прежний вариант поднимал в память весь
    # присланный файл и только потом сверял его с лимитом, то есть на 20 МБ
    # лимит срабатывал уже после того, как 20 МБ были прочитаны. Здесь чтение
    # обрывается на превышении, и об этом уходит ntfy-оповещение — так же, как
    # на остальных загрузках api-server.
    result = await upload_image_stream(
        file=file,
        filename=filename,
        bucket=_BUCKET,
        content_type=content_type,
        max_size=_MAX_SIZE,
        generate_thumbnail=True,
    )

    return {
        "url": result["public_url"],
        "thumbnail_url": result["variants"].get("thumbnail", result["public_url"]),
    }
