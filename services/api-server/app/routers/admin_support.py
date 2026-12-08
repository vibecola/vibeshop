import asyncpg
from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

from app.database import get_db_pool
from app.models.support import (
    AdminInfo,
    AdminTicketDetailResponse,
    AdminTicketListItem,
    AdminUnreadResponse,
    AiRewriteRequest,
    AiRewriteResponse,
    AiSummaryResponse,
    MarkReadRequest,
    MarkReadResponse,
    MessageCreate,
    MessageResponse,
    NoteUpdate,
    RevisionResponse,
    TicketDetailResponse,
)
from app.repositories.support import SupportRepository
from app.routers.support import get_support_service
from app.services.support import SupportService
from app.services.support_ai import SupportAiService
from app.utils import security

router = APIRouter(prefix="/admin/support", tags=["Admin Support"])


class AssignRequest(BaseModel):
    admin_id: int


def get_support_ai_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> SupportAiService:
    # Шина живых событий тут не нужна: ИИ ничего не пишет в переписку и никого
    # не оповещает. Ответ уходит одному администратору, который нажал кнопку.
    return SupportAiService(SupportRepository(pool))


@router.get("/tickets", response_model=list[AdminTicketListItem])
async def list_tickets(
    ticket_filter: str = Query("new", alias="filter", pattern="^(new|mine|all)$"),
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.list_admin_tickets(ticket_filter=ticket_filter, current_user=current_user)


@router.get("/admins", response_model=list[AdminInfo])
async def list_admins(
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.list_admins(current_user=current_user)


@router.get("/tickets/{ticket_id}", response_model=AdminTicketDetailResponse)
async def get_ticket(
    ticket_id: int,
    mark_read: bool = Query(
        True,
        description=(
            "Отметить переписку прочитанной. Клиент с вебсокетом передаёт false "
            "и отмечает явно через POST /tickets/{id}/read."
        ),
    ),
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.get_admin_ticket(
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
    return await service.poll_admin_messages(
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
    last_read_id = await service.mark_admin_read(
        ticket_id=ticket_id,
        last_message_id=body.last_message_id,
        current_user=current_user,
    )
    return MarkReadResponse(last_read_id=last_read_id)


@router.post("/tickets/{ticket_id}/claim", response_model=TicketDetailResponse)
async def claim_ticket(
    ticket_id: int,
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.claim(ticket_id=ticket_id, current_user=current_user)


@router.post("/tickets/{ticket_id}/assign", response_model=TicketDetailResponse)
async def assign_ticket(
    ticket_id: int,
    body: AssignRequest,
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.assign(
        ticket_id=ticket_id, target_admin_id=body.admin_id, current_user=current_user
    )


@router.post("/tickets/{ticket_id}/messages", status_code=201, response_model=MessageResponse)
async def post_message(
    ticket_id: int,
    body: MessageCreate,
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.post_admin_message(
        ticket_id=ticket_id, body_model=body, current_user=current_user
    )


@router.put("/tickets/{ticket_id}/note", status_code=204)
async def update_note(
    ticket_id: int,
    body: NoteUpdate,
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    await service.update_note(ticket_id=ticket_id, body_model=body, current_user=current_user)
    return Response(status_code=204)


@router.get("/messages/{message_id}/revisions", response_model=list[RevisionResponse])
async def get_revisions(
    message_id: int,
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    return await service.get_revisions(message_id=message_id, current_user=current_user)


@router.post("/tickets/{ticket_id}/close", status_code=204)
async def close_ticket(
    ticket_id: int,
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    await service.admin_close_ticket(ticket_id=ticket_id, current_user=current_user)
    return Response(status_code=204)


@router.get("/unread-count", response_model=AdminUnreadResponse)
async def unread_count(
    service: SupportService = Depends(get_support_service),
    current_user: dict = Depends(security.get_current_user),
):
    totals = await service.admin_unread(current_user=current_user)
    return AdminUnreadResponse(**totals)


# --- Нейросеть-помощник. Ничто отсюда не попадает в переписку само: ответ
# видит только администратор, а человеку его отправляет человек. ---


@router.post("/tickets/{ticket_id}/ai-summary", response_model=AiSummaryResponse)
async def ai_summary(
    ticket_id: int,
    service: SupportAiService = Depends(get_support_ai_service),
    current_user: dict = Depends(security.get_current_user),
):
    """Пересказ переписки: в чём проблема и на чём стоит разговор."""
    summary = await service.summarize(ticket_id=ticket_id, current_user=current_user)
    return AiSummaryResponse(summary=summary)


@router.post("/ai/rewrite", response_model=AiRewriteResponse)
async def ai_rewrite(
    payload: AiRewriteRequest,
    service: SupportAiService = Depends(get_support_ai_service),
    current_user: dict = Depends(security.get_current_user),
):
    """Черновик администратора в официальном стиле. К обращению не привязано."""
    text = await service.rewrite(text=payload.text, current_user=current_user)
    return AiRewriteResponse(text=text)
