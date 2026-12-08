"""События комплектации в сокет кабинета (NEC-623).

Те же канал и хаб, что у чата поддержки, но конверт адресован списком
пользователей (`to.user_ids`), а `ticket_id` пуст. Сокет несёт только сигнал:
в `data` лежат `request_id` и `reason`, всё остальное экран перечитывает через
REST под своим допуском. Ни телефонов, ни названий проекта здесь нет по
построению.
"""

import asyncio
import json

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("realtime.procurement_events")

# asyncio хранит только слабую ссылку на таск — держим свои.
_pending: set[asyncio.Task] = set()


class ProcurementEvents:
    """Тонкий издатель. Отсутствующий Redis выключает публикацию целиком."""

    def __init__(self, redis=None) -> None:
        self._redis = redis

    def _emit(self, event: str, user_ids: list[int], data: dict) -> None:
        if self._redis is None:
            return
        recipients = list(dict.fromkeys(user_ids))
        if not recipients:
            return
        try:
            asyncio.get_running_loop()
        except RuntimeError:  # вне цикла публиковать некому; корутину не создаём
            return
        envelope = {
            "event": event,
            "ticket_id": None,
            "to": {"user_ids": recipients},
            "unread_for": None,
            "author_id": None,
            "data": data,
        }
        task = asyncio.create_task(self._publish(envelope))
        _pending.add(task)
        task.add_done_callback(_pending.discard)

    async def _publish(self, envelope: dict) -> None:
        try:
            await self._redis.publish(settings.SUPPORT_WS_CHANNEL, json.dumps(envelope, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001 — сигнал не должен ронять запрос
            logger.error(f"Не удалось опубликовать событие комплектации | event={envelope.get('event')} error={exc}")

    def request_new(self, request_id: int, user_ids: list[int]) -> None:
        self._emit("procurement.request.new", user_ids, {"request_id": request_id})

    def request_changed(self, request_id: int, reason: str, user_ids: list[int], offer_id: int | None = None) -> None:
        """`offer_id` — только у сигналов о самом предложении: экран дизайнера подсвечивает его."""
        data: dict = {"request_id": request_id, "reason": reason}
        if offer_id is not None:
            data["offer_id"] = offer_id
        self._emit("procurement.request.changed", user_ids, data)

    def typing(self, request_id: int, company_id: int, role: str, user_ids: list[int]) -> None:
        """«Печатает…» в ветке заявки: собеседнику, через ту же шину, что и остальные сигналы.

        `role` — кто печатает (`designer` / `company`): экран показывает строку только про
        собеседника, а свои вкладки того же человека сигнал не получают вовсе.
        """
        self._emit(
            "procurement.typing",
            user_ids,
            {"request_id": request_id, "company_id": company_id, "role": role},
        )
