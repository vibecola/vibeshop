import asyncio

from fastapi import HTTPException

from app.models.support import (
    AdminInfo,
    AdminTicketDetailResponse,
    AdminTicketListItem,
    MediaResponse,
    MessageCreate,
    MessageEdit,
    MessageResponse,
    NoteUpdate,
    RevisionResponse,
    TicketCreate,
    TicketDetailResponse,
    TicketListItem,
)
from app.repositories.support import SupportRepository
from app.services import mail
from app.utils.logging import get_logger

logger = get_logger("services.support")

_DELETED_BODY = "Сообщение удалено"

# Держим ссылку на fire-and-forget таски — asyncio хранит только слабую
# ссылку, без неё таск может быть собран сборщиком мусора до завершения.
_pending_notifications: set[asyncio.Task] = set()


# Нейтральный «получатель» для сериализации события: is_mine зависит от того,
# кто смотрит, и подставляется при выдаче в хабе.
_NOBODY: dict = {"id": None}


# Удалённый ответ поддержки пользователь не видит вовсе — ни текста, ни плашки
# на его месте. Плашка «Сообщение удалено» сама по себе является сообщением: она
# говорит «вам что-то написали и передумали», и человек остаётся с вопросом, на
# который поддержка отвечать не собиралась (оператор чаще всего удаляет свою же
# опечатку или ответ, отправленный не в тот тикет). Собственное удалённое
# сообщение пользователь по-прежнему видит плашкой: он сам его убрал.
#
# Скрытие живёт здесь, а не в SQL: строка нужна и админке (там плашка остаётся —
# это её след разговора), и подсчёту прочтения, который двигает позицию по
# сырому списку, иначе удалённое сообщение навсегда осталось бы «непрочитанным».
def _visible_to_user(messages: list[dict]) -> list[dict]:
    return [
        m
        for m in messages
        if m.get("deleted_at") is None or m.get("author_role") != "admin"
    ]


class SupportService:
    def __init__(self, repo: SupportRepository, events=None):
        self.repo = repo
        # None означает «шина не поднята» (тесты, Redis недоступен). Чат в этом
        # случае деградирует до опроса, а не ломается.
        self.events = events

    # --- Внутренние хелперы ---

    def _event_message(self, message: dict) -> dict:
        return self._map_message(message, _NOBODY).model_dump(mode="json")

    @staticmethod
    def _require_admin(current_user: dict) -> None:
        if current_user["user_type"] != "admin":
            raise HTTPException(status_code=403, detail="Доступ только для администраторов")

    def _map_message(self, message: dict, current_user: dict) -> MessageResponse:
        # author_id может быть None (ON DELETE SET NULL) — приводим к 0 для валидации модели.
        raw_author_id = message.get("author_id")
        author_id = 0 if raw_author_id is None else raw_author_id
        is_deleted = message.get("deleted_at") is not None
        # Сравниваем до подстановки нуля: у машинного вызова по service-токену
        # id тоже 0, и сообщения удалённых авторов стали бы для него «своими».
        is_mine = raw_author_id is not None and raw_author_id == current_user["id"]

        if is_deleted:
            body = _DELETED_BODY
            media: list[MediaResponse] = []
        else:
            body = message["body"]
            media = [
                MediaResponse(
                    url=item["url"],
                    thumbnail_url=item.get("thumbnail_url"),
                )
                for item in message.get("media") or []
            ]

        return MessageResponse(
            id=message["id"],
            author_role=message["author_role"],
            author_id=author_id,
            body=body,
            is_mine=is_mine,
            is_edited=message.get("edited_at") is not None,
            is_deleted=is_deleted,
            created_at=message["created_at"],
            media=media,
        )

    def _build_detail(
        self,
        ticket: dict,
        messages: list[dict],
        current_user: dict,
        state: dict | None = None,
    ) -> TicketDetailResponse:
        state = state or {}
        return TicketDetailResponse(
            id=ticket["id"],
            title=ticket["title"],
            status=ticket["status"],
            assigned_to=ticket.get("assigned_to"),
            created_at=ticket["created_at"],
            messages=[self._map_message(m, current_user) for m in _visible_to_user(messages)],
            unread_count=state.get("unread_count") or 0,
            peer_last_read_id=state.get("peer_last_read_id"),
        )

    def _build_admin_detail(
        self,
        ticket: dict,
        messages: list[dict],
        current_user: dict,
        state: dict | None = None,
    ) -> AdminTicketDetailResponse:
        state = state or {}
        return AdminTicketDetailResponse(
            id=ticket["id"],
            title=ticket["title"],
            status=ticket["status"],
            assigned_to=ticket.get("assigned_to"),
            created_at=ticket["created_at"],
            messages=[self._map_message(m, current_user) for m in messages],
            unread_count=state.get("unread_count") or 0,
            peer_last_read_id=state.get("peer_last_read_id"),
            author_id=ticket.get("author_id") or ticket.get("user_id") or 0,
            author_name=ticket.get("author_name") or "",
            author_kind=ticket.get("author_kind") or "user",
            assignee_name=ticket.get("assignee_name"),
            internal_note=ticket.get("internal_note") or "",
        )

    async def _get_ticket_or_404(self, ticket_id: int) -> dict:
        ticket = await self.repo.get_ticket(ticket_id)
        if ticket is None:
            raise HTTPException(status_code=404, detail="Тикет не найден")
        return ticket

    def _require_owner(self, ticket: dict, current_user: dict) -> None:
        if ticket["user_id"] != current_user["id"]:
            raise HTTPException(status_code=403, detail="Нет доступа к этому тикету")

    def _require_assignee(self, ticket: dict, current_user: dict) -> None:
        if ticket.get("assigned_to") != current_user["id"]:
            raise HTTPException(
                status_code=403, detail="Тикет назначен другому администратору"
            )

    # --- Пользовательские методы ---

    async def create_ticket(
        self, *, body_model: TicketCreate, current_user: dict
    ) -> TicketDetailResponse:
        ticket = await self.repo.create_ticket(
            user_id=current_user["id"],
            title=body_model.title,
            body=body_model.body,
            image_urls=body_model.image_urls,
        )
        messages = await self.repo.list_messages(ticket_id=ticket["id"])

        task = asyncio.create_task(self._notify_admins_new_ticket(ticket_id=ticket["id"]))
        _pending_notifications.add(task)
        task.add_done_callback(_pending_notifications.discard)

        if self.events:
            self.events.ticket_created(ticket=ticket)

        return self._build_detail(ticket, messages, current_user)

    async def _notify_admins_new_ticket(self, *, ticket_id: int) -> None:
        """Письмо команде поддержки о новом тикете — fire-and-forget.

        Ошибка только логируется: тикет уже создан, недоступный SMTP не
        должен превращать успешное создание тикета в ошибку для пользователя.
        Имя/роль автора берём заново из БД (та же логика, что в админ-карточке),
        а не из current_user — там нет разрешённого имени компании/специалиста.
        Текст обращения в письмо намеренно не попадает — только тема и автор.
        """
        try:
            ticket = await self.repo.get_ticket_with_meta(ticket_id)
            if ticket is None:
                logger.warning(f"Тикет не найден для уведомления | ticket_id={ticket_id}")
                return
            await mail.send_admin_new_ticket(
                ticket=ticket,
                author_name=ticket["author_name"],
                author_kind=ticket["author_kind"],
            )
        except Exception as exc:
            logger.error(
                f"Не удалось отправить письмо о новом тикете | ticket_id={ticket_id} error={exc}"
            )

    async def get_user_ticket(
        self, *, ticket_id: int, current_user: dict, mark_read: bool = True
    ) -> TicketDetailResponse:
        ticket = await self._get_ticket_or_404(ticket_id)
        self._require_owner(ticket, current_user)
        messages = await self.repo.list_messages(ticket_id=ticket_id)
        if mark_read and messages:
            await self.repo.mark_read(
                ticket_id=ticket_id,
                reader_id=current_user["id"],
                reader_role="user",
                last_id=max(m["id"] for m in messages),
            )
        state = await self.repo.read_state(
            ticket_id=ticket_id, reader_id=current_user["id"], reader_role="user"
        )
        return self._build_detail(ticket, messages, current_user, state)

    async def mark_user_read(
        self, *, ticket_id: int, last_message_id: int, current_user: dict
    ) -> int:
        """Явная отметка прочтения автором тикета."""
        ticket = await self._get_ticket_or_404(ticket_id)
        self._require_owner(ticket, current_user)
        last_read_id = await self.repo.mark_read(
            ticket_id=ticket_id,
            reader_id=current_user["id"],
            reader_role="user",
            last_id=last_message_id,
        )
        if self.events:
            self.events.ticket_read(
                ticket_id=ticket_id,
                ticket_user_id=ticket["user_id"],
                reader_role="user",
                reader_id=current_user["id"],
                last_read_id=last_read_id,
            )
        return last_read_id

    async def list_user_tickets(
        self, *, status_filter: str, current_user: dict
    ) -> list[TicketListItem]:
        rows = await self.repo.list_user_tickets(
            user_id=current_user["id"], status_filter=status_filter
        )
        return [TicketListItem.model_validate(row) for row in rows]

    async def poll_user_messages(
        self, *, ticket_id: int, since_id: int, current_user: dict, mark_read: bool = True
    ) -> list[MessageResponse]:
        ticket = await self._get_ticket_or_404(ticket_id)
        self._require_owner(ticket, current_user)
        messages = await self.repo.list_messages(ticket_id=ticket_id, since_id=since_id)
        if mark_read and messages:
            await self.repo.mark_read(
                ticket_id=ticket_id,
                reader_id=current_user["id"],
                reader_role="user",
                last_id=max(m["id"] for m in messages),
            )
        return [self._map_message(m, current_user) for m in _visible_to_user(messages)]

    async def post_user_message(
        self, *, ticket_id: int, body_model: MessageCreate, current_user: dict
    ) -> MessageResponse:
        ticket = await self._get_ticket_or_404(ticket_id)
        self._require_owner(ticket, current_user)
        message = await self.repo.add_message(
            ticket_id=ticket_id,
            author_id=current_user["id"],
            author_role="user",
            body=body_model.body,
            image_urls=body_model.image_urls,
        )
        await self._announce_message(ticket, message, current_user["id"])
        return self._map_message(message, current_user)

    async def _announce_message_change(self, ticket_id: int, emit) -> None:
        """Рассылает правку или удаление уже существующего сообщения.

        Отдельный путь, потому что опрос с `since` такие изменения не доставлял
        вовсе: клиент спрашивает только про сообщения новее последнего
        известного id, и отредактированный текст доезжал лишь при перезагрузке.

        Тикет перечитывается ради его user_id: у сообщения есть только
        ticket_id, а адресовать событие нужно автору тикета.
        """
        if not self.events:
            return
        ticket = await self.repo.get_ticket(ticket_id)
        if ticket is not None:
            emit(ticket)

    async def _announce_message(
        self, ticket: dict, message: dict, author_id: int
    ) -> None:
        """Рассылает новое сообщение и, если тикет переоткрылся, новый статус.

        Переоткрытие определяется по состоянию ДО вставки: правило зашито в
        SQL самого add_message, и повторять его здесь значило бы завести вторую
        копию, которая однажды разойдётся с первой. Поэтому в редком случае
        закрытого тикета статус просто перечитывается.
        """
        if not self.events:
            return
        self.events.message_created(
            ticket=ticket,
            message=self._event_message(message),
            author_id=author_id,
        )
        if ticket.get("status") == "closed":
            reopened = await self.repo.get_ticket(ticket["id"])
            if reopened is not None:
                self.events.ticket_updated(ticket=reopened)

    async def edit_message(
        self, *, message_id: int, body_model: MessageEdit, current_user: dict
    ) -> MessageResponse:
        message = await self.repo.get_message(message_id)
        if message is None:
            raise HTTPException(status_code=404, detail="Сообщение не найдено")
        if message["author_id"] != current_user["id"]:
            raise HTTPException(
                status_code=403, detail="Нельзя редактировать чужое сообщение"
            )
        if message.get("deleted_at") is not None:
            raise HTTPException(
                status_code=400, detail="Нельзя редактировать удалённое сообщение"
            )
        updated = await self.repo.edit_message(
            message_id=message_id,
            editor_id=current_user["id"],
            new_body=body_model.body,
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="Сообщение не найдено")
        await self._announce_message_change(
            message["ticket_id"],
            lambda ticket: self.events.message_updated(
                ticket_id=ticket["id"],
                ticket_user_id=ticket["user_id"],
                message=self._event_message(updated),
                author_id=updated.get("author_id"),
            ),
        )
        return self._map_message(updated, current_user)

    async def delete_message(self, *, message_id: int, current_user: dict) -> None:
        message = await self.repo.get_message(message_id)
        if message is None:
            raise HTTPException(status_code=404, detail="Сообщение не найдено")
        if message["author_id"] != current_user["id"]:
            raise HTTPException(
                status_code=403, detail="Нельзя удалить чужое сообщение"
            )
        await self.repo.soft_delete_message(message_id=message_id)
        await self._announce_message_change(
            message["ticket_id"],
            lambda ticket: self.events.message_deleted(
                ticket_id=ticket["id"],
                ticket_user_id=ticket["user_id"],
                message_id=message_id,
            ),
        )

    async def close_ticket(self, *, ticket_id: int, current_user: dict) -> None:
        ticket = await self._get_ticket_or_404(ticket_id)
        self._require_owner(ticket, current_user)
        closed = await self.repo.close_ticket(
            ticket_id=ticket_id, closed_by=current_user["id"]
        )
        # None означает «уже был закрыт»: рассылать нечего, состояние не менялось.
        if closed is not None and self.events:
            self.events.ticket_updated(ticket=closed)

    async def user_unread(self, *, current_user: dict) -> int:
        return await self.repo.user_unread_total(current_user["id"])

    # --- Методы администратора ---

    async def list_admin_tickets(
        self, *, ticket_filter: str, current_user: dict
    ) -> list[AdminTicketListItem]:
        self._require_admin(current_user)
        rows = await self.repo.list_admin_tickets(
            admin_id=current_user["id"], ticket_filter=ticket_filter
        )
        return [AdminTicketListItem.model_validate(row) for row in rows]

    async def list_admins(self, *, current_user: dict) -> list[AdminInfo]:
        self._require_admin(current_user)
        rows = await self.repo.list_admins()
        return [AdminInfo.model_validate(row) for row in rows]

    async def get_admin_ticket(
        self, *, ticket_id: int, current_user: dict, mark_read: bool = True
    ) -> AdminTicketDetailResponse:
        self._require_admin(current_user)
        ticket = await self.repo.get_ticket_with_meta(ticket_id)
        if ticket is None:
            raise HTTPException(status_code=404, detail="Тикет не найден")
        messages = await self.repo.list_messages(ticket_id=ticket_id)
        # Отметку ставит любой читающий администратор, а не только исполнитель:
        # позиция теперь персональная. Раньше условие «я исполнитель» означало,
        # что в неназначенном тикете счётчик не обнулялся вообще ничем.
        if mark_read and messages:
            await self.repo.mark_read(
                ticket_id=ticket_id,
                reader_id=current_user["id"],
                reader_role="admin",
                last_id=max(m["id"] for m in messages),
            )
        state = await self.repo.read_state(
            ticket_id=ticket_id, reader_id=current_user["id"], reader_role="admin"
        )
        return self._build_admin_detail(ticket, messages, current_user, state)

    async def mark_admin_read(
        self, *, ticket_id: int, last_message_id: int, current_user: dict
    ) -> int:
        """Явная отметка прочтения администратором.

        Доступна любому администратору, а не только исполнителю: читать чужой
        тикет разрешено, и его очередь не должна показывать непрочитанным то,
        что он уже открывал.
        """
        self._require_admin(current_user)
        ticket = await self._get_ticket_or_404(ticket_id)
        last_read_id = await self.repo.mark_read(
            ticket_id=ticket_id,
            reader_id=current_user["id"],
            reader_role="admin",
            last_id=last_message_id,
        )
        # Галочки пользователю ставит только исполнитель: «прочитал» от
        # заглянувшего в очередь администратора означало бы для автора, что его
        # вопросом занимаются, хотя тикет по-прежнему ничей.
        if self.events and ticket.get("assigned_to") == current_user["id"]:
            self.events.ticket_read(
                ticket_id=ticket_id,
                ticket_user_id=ticket["user_id"],
                reader_role="assignee",
                reader_id=current_user["id"],
                last_read_id=last_read_id,
            )
        return last_read_id

    async def poll_admin_messages(
        self, *, ticket_id: int, since_id: int, current_user: dict, mark_read: bool = True
    ) -> list[MessageResponse]:
        self._require_admin(current_user)
        await self._get_ticket_or_404(ticket_id)
        messages = await self.repo.list_messages(ticket_id=ticket_id, since_id=since_id)
        if mark_read and messages:
            await self.repo.mark_read(
                ticket_id=ticket_id,
                reader_id=current_user["id"],
                reader_role="admin",
                last_id=max(m["id"] for m in messages),
            )
        return [self._map_message(m, current_user) for m in messages]

    async def claim(self, *, ticket_id: int, current_user: dict) -> TicketDetailResponse:
        self._require_admin(current_user)
        await self._get_ticket_or_404(ticket_id)
        ticket = await self.repo.claim_ticket(
            ticket_id=ticket_id, admin_id=current_user["id"]
        )
        if ticket is None:
            raise HTTPException(
                status_code=409, detail="Тикет уже взят другим администратором"
            )
        if self.events:
            self.events.ticket_updated(ticket=ticket)
        messages = await self.repo.list_messages(ticket_id=ticket_id)
        return self._build_detail(ticket, messages, current_user)

    async def assign(
        self, *, ticket_id: int, target_admin_id: int, current_user: dict
    ) -> TicketDetailResponse:
        self._require_admin(current_user)
        ticket = await self._get_ticket_or_404(ticket_id)
        self._require_assignee(ticket, current_user)
        if target_admin_id == current_user["id"]:
            raise HTTPException(status_code=400, detail="Тикет уже назначен на вас")
        if not await self.repo.is_admin(target_admin_id):
            raise HTTPException(
                status_code=400, detail="Получатель не является администратором"
            )
        assigned = await self.repo.assign_ticket(
            ticket_id=ticket_id,
            admin_id=target_admin_id,
            acting_admin_id=current_user["id"],
        )
        # Пустой результат здесь — не «тикет исчез», а «его успели передать
        # между проверкой и записью»: UPDATE идёт с условием assigned_to = я.
        if assigned is None:
            raise HTTPException(
                status_code=409, detail="Тикет уже передан другому администратору"
            )
        if self.events:
            self.events.ticket_updated(ticket=assigned)
        messages = await self.repo.list_messages(ticket_id=ticket_id)
        return self._build_detail(assigned, messages, current_user)

    async def post_admin_message(
        self, *, ticket_id: int, body_model: MessageCreate, current_user: dict
    ) -> MessageResponse:
        self._require_admin(current_user)
        ticket = await self._get_ticket_or_404(ticket_id)
        self._require_assignee(ticket, current_user)
        message = await self.repo.add_message(
            ticket_id=ticket_id,
            author_id=current_user["id"],
            author_role="admin",
            body=body_model.body,
            image_urls=body_model.image_urls,
        )
        await self._announce_message(ticket, message, current_user["id"])
        return self._map_message(message, current_user)

    async def update_note(
        self, *, ticket_id: int, body_model: NoteUpdate, current_user: dict
    ) -> None:
        self._require_admin(current_user)
        ticket = await self._get_ticket_or_404(ticket_id)
        self._require_assignee(ticket, current_user)
        await self.repo.update_note(
            ticket_id=ticket_id, admin_id=current_user["id"], note=body_model.note
        )

    async def get_revisions(
        self, *, message_id: int, current_user: dict
    ) -> list[RevisionResponse]:
        self._require_admin(current_user)
        rows = await self.repo.list_revisions(message_id)
        return [RevisionResponse.model_validate(row) for row in rows]

    async def admin_unread(self, *, current_user: dict) -> dict:
        self._require_admin(current_user)
        return await self.repo.admin_unread_total(current_user["id"])

    async def admin_close_ticket(self, *, ticket_id: int, current_user: dict) -> None:
        self._require_admin(current_user)
        ticket = await self._get_ticket_or_404(ticket_id)
        self._require_assignee(ticket, current_user)
        closed = await self.repo.close_ticket(
            ticket_id=ticket_id, closed_by=current_user["id"]
        )
        if closed is not None and self.events:
            self.events.ticket_updated(ticket=closed)
