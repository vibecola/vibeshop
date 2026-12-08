"""Разбор обращений из приложения: список и отметка «решено».

Отвечает поддержка почтой из своего ящика — отправки письма отсюда нет и не
задумано. Задача этих двух ручек — показать очередь и не дать разбирать одно
обращение дважды.

Статус называется `resolved`, а не `answered`, потому что почты нет у доброй
половины обращений: ответить на такое нельзя, а закрыть можно.

Авторизация — общая `require_admin`, а не `get_current_user`: она пускает и
админскую сессию, и `X-Service-Token`. Второе нужно не для красоты — так
админские ручки зовут скрипты и проверки, и с одной лишь кукой они молча
получали бы 401.
"""
from typing import Annotated

from fastapi import APIRouter, Query

from app.models.app_feedback import (
    FeedbackItem,
    FeedbackListResponse,
    FeedbackStatus,
    FeedbackStatusUpdate,
)
from app.routers.app_feedback import AppFeedbackServiceDep
from app.utils.admin_auth import AdminUserDep

router = APIRouter(prefix="/admin/app-feedback", tags=["Admin App Feedback"])


@router.get("", response_model=FeedbackListResponse)
async def list_feedback(
    service: AppFeedbackServiceDep,
    current_user: AdminUserDep,
    status: Annotated[
        FeedbackStatus | None,
        Query(description="Фильтр: new — новые, resolved — решённые; без параметра — все"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return await service.list_feedback(
        status=status, limit=limit, offset=offset, current_user=current_user
    )


@router.patch("/{feedback_id}", response_model=FeedbackItem)
async def update_status(
    feedback_id: int,
    body: FeedbackStatusUpdate,
    service: AppFeedbackServiceDep,
    current_user: AdminUserDep,
):
    """Отметить обращение решённым или вернуть в новые.

    Возврат в `new` — это отмена ошибочной отметки, поэтому он стирает
    `resolved_at`/`resolved_by`: «закрыто вчера админом N» на новом обращении
    врало бы в списке.
    """
    return await service.update_status(
        feedback_id, status=body.status, current_user=current_user
    )
