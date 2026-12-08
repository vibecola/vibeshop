"""Реестр WebSocket-соединений чата поддержки и разбор шины событий.

Один экземпляр на процесс, живёт в `app.state.support_hub`. Подписан на
Redis-канал и разносит пришедшие конверты по соединениям этого процесса.

Почему pub/sub, а не внутрипроцессная шина: api-server сейчас крутится в один
uvicorn-процесс без `--workers`, и словаря в памяти хватило бы. Но день, когда
кто-то добавит второй воркер, сломал бы доставку молча и наполовину —
половина соединений просто перестала бы получать события. Redis уже поднят для
сессий, а подписчик стоит одного цикла.
"""

import asyncio
import contextlib
import json
import time
from collections import defaultdict

from app.config import settings
from app.repositories.support import SupportRepository
from app.utils.logging import get_logger

logger = get_logger("realtime.support_hub")

# Коды закрытия. 4000+ — прикладные, клиент различает их и реагирует по-разному
# (см. docs/support-realtime.md).
WS_CLOSE_UNAUTHORIZED = 4401
WS_CLOSE_FORBIDDEN_ORIGIN = 4403
WS_CLOSE_SLOW_CONSUMER = 4008
WS_CLOSE_TOO_MANY = 4429
# 1012 Service Restart — стандартный: сервер перезапускается либо шина легла.
WS_CLOSE_BUS_DOWN = 1012

# Сколько шина может лежать, прежде чем соединения закрываются. Клиент по 1012
# уходит в резервный опрос и вернётся, когда канал оживёт; держать открытым
# сокет, по которому уже ничего не придёт, хуже — он выглядит рабочим.
_BUS_DOWN_GRACE_SECONDS = 30
_MAX_BACKOFF_SECONDS = 30


class Connection:
    """Одно соединение: сокет плюс очередь исходящих событий.

    Отправка идёт через очередь, а не прямо в сокет, потому что рассылка не
    должна ждать самого медленного получателя: один клиент на плохой сети
    задержал бы события всем остальным.
    """

    __slots__ = ("websocket", "user_id", "is_admin", "queue", "closed")

    def __init__(self, websocket, *, user_id: int, is_admin: bool) -> None:
        self.websocket = websocket
        self.user_id = user_id
        self.is_admin = is_admin
        self.queue: asyncio.Queue = asyncio.Queue(
            maxsize=settings.SUPPORT_WS_QUEUE_SIZE
        )
        self.closed = False

    def offer(self, payload: dict) -> bool:
        """Кладёт событие в очередь. False — переполнена, клиент не успевает."""
        try:
            self.queue.put_nowait(payload)
            return True
        except asyncio.QueueFull:
            return False


class SupportHub:
    def __init__(self, *, redis=None, pool=None) -> None:
        self._redis = redis
        self._pool = pool
        self._by_user: dict[int, set[Connection]] = defaultdict(set)
        self._admins: set[Connection] = set()
        self._task: asyncio.Task | None = None
        self._closing = False
        self._bus_failing_since: float | None = None

    # --- Жизненный цикл ---

    async def start(self) -> None:
        if self._redis is None or self._task is not None:
            return
        self._closing = False
        self._task = asyncio.create_task(self._subscribe_loop())

    async def stop(self) -> None:
        self._closing = True
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self._close_all(WS_CLOSE_BUS_DOWN)

    # --- Реестр ---

    def connection_count(self) -> int:
        return sum(len(conns) for conns in self._by_user.values())

    def register(self, conn: Connection) -> bool:
        """False — у человека уже открыт лимит вкладок."""
        existing = self._by_user[conn.user_id]
        if len(existing) >= settings.SUPPORT_WS_MAX_PER_USER:
            return False
        existing.add(conn)
        if conn.is_admin:
            self._admins.add(conn)
        return True

    def unregister(self, conn: Connection) -> None:
        conns = self._by_user.get(conn.user_id)
        if conns is not None:
            conns.discard(conn)
            if not conns:
                self._by_user.pop(conn.user_id, None)
        self._admins.discard(conn)

    # --- Подписка на шину ---

    async def _subscribe_loop(self) -> None:
        backoff = 1
        while not self._closing:
            pubsub = None
            try:
                pubsub = self._redis.pubsub()
                await pubsub.subscribe(settings.SUPPORT_WS_CHANNEL)
                logger.info(
                    f"Подписка на шину поддержки | channel={settings.SUPPORT_WS_CHANNEL}"
                )
                self._bus_failing_since = None
                backoff = 1
                while not self._closing:
                    message = await pubsub.get_message(
                        ignore_subscribe_messages=True, timeout=1.0
                    )
                    if message is None:
                        continue
                    await self._on_bus_message(message)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — цикл не должен умирать
                if self._bus_failing_since is None:
                    self._bus_failing_since = time.monotonic()
                logger.warning(
                    f"Шина поддержки недоступна, переподписка через {backoff} с | error={exc}"
                )
                await self._maybe_drop_connections()
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, _MAX_BACKOFF_SECONDS)
            finally:
                if pubsub is not None:
                    with contextlib.suppress(Exception):
                        await pubsub.aclose()

    async def _maybe_drop_connections(self) -> None:
        """Роняет соединения, если шина лежит дольше отведённого.

        Соединение, по которому уже ничего не придёт, хуже закрытого: клиент
        считает, что всё в порядке, и не включает резервный опрос.
        """
        if self._bus_failing_since is None:
            return
        if time.monotonic() - self._bus_failing_since < _BUS_DOWN_GRACE_SECONDS:
            return
        if not self._by_user:
            return
        logger.error("Шина поддержки лежит — закрываем соединения, клиенты уйдут в опрос")
        await self._close_all(WS_CLOSE_BUS_DOWN)

    async def _on_bus_message(self, message: dict) -> None:
        raw = message.get("data")
        if not raw:
            return
        try:
            envelope = json.loads(raw)
        except (TypeError, ValueError) as exc:
            logger.warning(f"Мусор в шине поддержки | error={exc}")
            return
        await self.dispatch(envelope)

    # --- Разбор конверта ---

    def _recipients(self, envelope: dict) -> set[Connection]:
        to = envelope.get("to") or {}
        out: set[Connection] = set()
        user_id = to.get("user_id")
        if user_id is not None:
            out |= set(self._by_user.get(user_id, ()))
        for uid in to.get("user_ids") or ():
            out |= set(self._by_user.get(uid, ()))
        if to.get("admins"):
            out |= self._admins
        return out

    @staticmethod
    def _payload_for(envelope: dict, conn: Connection) -> dict:
        """Внешний вид события для конкретного получателя.

        `is_mine` считается здесь, а не у отправителя: оно зависит от того, кто
        смотрит. Сравнение идёт по исходному author_id — у сообщений удалённых
        авторов он null, и подставленный ноль сделал бы их «своими» для
        служебного вызова, у которого id тоже ноль.
        """
        payload = {
            "event": envelope.get("event"),
            "ticket_id": envelope.get("ticket_id"),
            "data": envelope.get("data") or {},
        }
        message = payload["data"].get("message")
        if isinstance(message, dict):
            author_id = envelope.get("author_id")
            payload["data"] = dict(payload["data"])
            payload["data"]["message"] = dict(message)
            payload["data"]["message"]["is_mine"] = (
                author_id is not None and author_id == conn.user_id
            )
        return payload

    async def dispatch(self, envelope: dict) -> None:
        recipients = self._recipients(envelope)
        if not recipients:
            return

        slow: list[Connection] = []
        for conn in recipients:
            if not conn.offer(self._payload_for(envelope, conn)):
                slow.append(conn)
        for conn in slow:
            logger.warning(
                f"Соединение не успевает читать, закрываем | user_id={conn.user_id}"
            )
            await self._close(conn, WS_CLOSE_SLOW_CONSUMER)

        await self._push_unread(envelope, [c for c in recipients if c not in slow])

    async def _push_unread(
        self, envelope: dict, recipients: list[Connection]
    ) -> None:
        """Досылает пересчитанный бейдж тем, у кого он мог измениться.

        Клиент не считает непрочитанное сам и не опрашивает `/unread-count`:
        число приходит вместе с событием, которое его изменило.
        """
        target = envelope.get("unread_for")
        if target is None or self._pool is None:
            return
        repo = SupportRepository(self._pool)
        for conn in recipients:
            if target != "all" and target != conn.user_id:
                continue
            try:
                if conn.is_admin:
                    totals = await repo.admin_unread_total(conn.user_id)
                else:
                    totals = {"count": await repo.user_unread_total(conn.user_id)}
            except Exception as exc:  # noqa: BLE001 — бейдж не должен рвать доставку
                logger.warning(
                    f"Не удалось пересчитать бейдж | user_id={conn.user_id} error={exc}"
                )
                continue
            conn.offer({"event": "unread.changed", "ticket_id": None, "data": totals})

    # --- Закрытие ---

    async def _close(self, conn: Connection, code: int) -> None:
        if conn.closed:
            return
        conn.closed = True
        self.unregister(conn)
        with contextlib.suppress(Exception):
            await conn.websocket.close(code=code)

    async def _close_all(self, code: int) -> None:
        for conns in list(self._by_user.values()):
            for conn in list(conns):
                await self._close(conn, code)
        self._by_user.clear()
        self._admins.clear()
