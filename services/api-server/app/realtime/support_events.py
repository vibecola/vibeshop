"""Публикация событий чата техподдержки в Redis pub/sub.

Отправитель ничего не знает про соединения: он кладёт в канал конверт с
адресатами, а разносит его SupportHub — возможно, в другом процессе.

Конверт:

    {
      "event":      "message.created",
      "ticket_id":  41,
      "to":         {"user_id": 108, "admins": true},
      "unread_for": "all" | <user_id> | null,
      "author_id":  24 | null,
      "data":       {...}
    }

`to` — кому разносить: автору тикета и/или всем администраторам (очередь
должна видеть чужие тикеты, поэтому фильтрация по конкретному тикету
остаётся клиенту). `author_id` служебный: `is_mine` зависит от получателя,
поэтому считается при выдаче, а не здесь. `unread_for` говорит, кому
пересчитать бейдж: "all" — всем получателям, число — только соединениям
этого человека, null — никому.

Наружу уходят только `event`, `ticket_id` и `data`.
"""

import asyncio
import json

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("realtime.support_events")

# Держим ссылки на fire-and-forget таски — asyncio хранит только слабую
# ссылку, без неё таск может быть собран сборщиком мусора до завершения.
_pending: set[asyncio.Task] = set()


class SupportEvents:
    """Тонкий издатель. Отсутствующий Redis выключает публикацию целиком."""

    def __init__(self, redis=None) -> None:
        self._redis = redis

    # --- Внутреннее ---

    def _emit(
        self,
        *,
        event: str,
        ticket_id: int,
        to_user_id: int | None,
        to_admins: bool,
        data: dict,
        unread_for: str | int | None = None,
        author_id: int | None = None,
    ) -> None:
        """Ставит публикацию в фон.

        Публикация не ждётся: ответ на POST с сообщением не должен зависеть от
        того, успел ли Redis разослать уведомление. Само сообщение к этому
        моменту уже в БД.
        """
        if self._redis is None:
            return
        envelope = {
            "event": event,
            "ticket_id": ticket_id,
            "to": {"user_id": to_user_id, "admins": to_admins},
            "unread_for": unread_for,
            "author_id": author_id,
            "data": data,
        }
        task = asyncio.create_task(self._publish(envelope))
        _pending.add(task)
        task.add_done_callback(_pending.discard)

    async def _publish(self, envelope: dict) -> None:
        try:
            await self._redis.publish(
                settings.SUPPORT_WS_CHANNEL,
                json.dumps(envelope, ensure_ascii=False, default=str),
            )
        except Exception as exc:  # noqa: BLE001 — уведомление не должно ронять запрос
            logger.error(
                f"Не удалось опубликовать событие поддержки | "
                f"event={envelope.get('event')} ticket_id={envelope.get('ticket_id')} "
                f"error={exc}"
            )

    # --- Сообщения ---

    def message_created(
        self, *, ticket: dict, message: dict, author_id: int | None
    ) -> None:
        self._emit(
            event="message.created",
            ticket_id=ticket["id"],
            to_user_id=ticket["user_id"],
            to_admins=True,
            data={"message": message},
            unread_for="all",
            author_id=author_id,
        )

    def message_updated(
        self, *, ticket_id: int, ticket_user_id: int, message: dict,
        author_id: int | None,
    ) -> None:
        # Правки и удаления по опросу с `since` не доезжали вовсе: клиент
        # спрашивает только про сообщения новее последнего известного id.
        self._emit(
            event="message.updated",
            ticket_id=ticket_id,
            to_user_id=ticket_user_id,
            to_admins=True,
            data={"message": message},
            author_id=author_id,
        )

    def message_deleted(
        self, *, ticket_id: int, ticket_user_id: int, message_id: int
    ) -> None:
        self._emit(
            event="message.deleted",
            ticket_id=ticket_id,
            to_user_id=ticket_user_id,
            to_admins=True,
            data={"message_id": message_id},
            unread_for="all",
        )

    # --- Тикеты ---

    def ticket_created(self, *, ticket: dict) -> None:
        # Автору отдавать нечего: он только что получил карточку в ответе.
        self._emit(
            event="ticket.created",
            ticket_id=ticket["id"],
            to_user_id=None,
            to_admins=True,
            data={
                "id": ticket["id"],
                "title": ticket.get("title"),
                "status": ticket.get("status"),
            },
            unread_for="all",
        )

    def ticket_updated(self, *, ticket: dict) -> None:
        self._emit(
            event="ticket.updated",
            ticket_id=ticket["id"],
            to_user_id=ticket["user_id"],
            to_admins=True,
            data={
                "id": ticket["id"],
                "status": ticket.get("status"),
                "assigned_to": ticket.get("assigned_to"),
            },
            unread_for="all",
        )

    def ticket_read(
        self, *, ticket_id: int, ticket_user_id: int, reader_role: str,
        reader_id: int, last_read_id: int,
    ) -> None:
        """Собеседнику — для галочек, самому читателю — синхронизировать вкладки.

        Бейдж пересчитывается только у читателя: у остальных ничего не
        изменилось, они лишь узнали, что их сообщения увидели.
        """
        self._emit(
            event="ticket.read",
            ticket_id=ticket_id,
            to_user_id=ticket_user_id,
            to_admins=True,
            data={"reader": reader_role, "last_read_id": last_read_id},
            unread_for=reader_id,
        )

    # --- Эфемерное ---

    def typing(self, *, ticket_id: int, ticket_user_id: int, role: str) -> None:
        """«Печатает…» — через ту же шину, иначе не дойдёт до другого воркера."""
        self._emit(
            event="typing",
            ticket_id=ticket_id,
            to_user_id=ticket_user_id,
            to_admins=True,
            data={"role": role},
        )
