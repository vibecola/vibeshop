"""WebSocket живого чата техподдержки.

Канал уведомлений: сюда приходят события об изменениях, но ничего не
сохраняется. Отправка сообщений и отметка о прочтении идут обычным HTTP —
иначе доставку пришлось бы подтверждать, а сокет получил бы собственный
протокол поверх уже существующего REST.

Роутер подключается в `build_web()`, то есть висит только под `/api` и не
попадает ни в `/api/v1`, ни в мобильную спецификацию: чат сейчас веб-овый, а
приложению нужен зафиксированный контракт, которого у эфемерного канала нет.
"""

import asyncio
import contextlib
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.config import settings
from app.realtime.support_hub import (
    WS_CLOSE_FORBIDDEN_ORIGIN,
    WS_CLOSE_TOO_MANY,
    WS_CLOSE_UNAUTHORIZED,
    Connection,
)
from app.repositories.procurement import ProcurementRepository
from app.repositories.support import SupportRepository
from app.utils import security
from app.utils.logging import get_logger

logger = get_logger("routers.support_ws")

router = APIRouter(tags=["Support"])

_ACCESS_COOKIE = "access_token"
_MAX_FRAME_BYTES = 4096


def _origin_allowed(origin: str | None) -> bool:
    """Проверка Origin — своя, потому что CORS на WebSocket не действует.

    Браузер шлёт рукопожатие с кукой и без preflight, так что чужая страница
    открыла бы сокет от имени залогиненного человека (CSWSH). Пустой Origin —
    это не браузер (curl, мобильный клиент), и его пропускаем: кука туда не
    попадёт сама по себе, а без сессии соединение всё равно закроется.
    """
    if not origin:
        return True
    return origin in settings.cors_origins_list


async def _load_session(redis, token: str | None) -> dict | None:
    if not token:
        return None
    raw = await redis.get(security.session_key(token))
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


@router.websocket("/support/ws")
async def support_ws(websocket: WebSocket) -> None:
    # accept до проверок намеренно: закрытие без рукопожатия браузер показывает
    # как безликую сетевую ошибку, и клиент не отличит «разлогинен» от «нет
    # связи». С кодом закрытия он знает, идти на логин или переподключаться.
    await websocket.accept()

    if not _origin_allowed(websocket.headers.get("origin")):
        logger.warning(f"WS отказ по Origin | origin={websocket.headers.get('origin')}")
        await websocket.close(code=WS_CLOSE_FORBIDDEN_ORIGIN)
        return

    app = websocket.app
    redis = getattr(app.state, "redis", None)
    hub = getattr(app.state, "support_hub", None)
    if redis is None or hub is None:
        await websocket.close(code=WS_CLOSE_UNAUTHORIZED)
        return

    token = websocket.cookies.get(_ACCESS_COOKIE)
    session = await _load_session(redis, token)
    if session is None:
        await websocket.close(code=WS_CLOSE_UNAUTHORIZED)
        return

    conn = Connection(
        websocket,
        user_id=session["id"],
        is_admin=session.get("user_type") == "admin",
    )
    if not hub.register(conn):
        await websocket.close(code=WS_CLOSE_TOO_MANY)
        return

    logger.info(f"WS подключение | user_id={conn.user_id} admin={conn.is_admin}")
    tasks = [
        asyncio.create_task(_sender(conn)),
        asyncio.create_task(_receiver(conn, app)),
        asyncio.create_task(_revalidate(conn, redis, token)),
    ]
    try:
        # Достаточно любой из трёх причин: разрыв, отказ сессии, ошибка отправки.
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        hub.unregister(conn)
        conn.closed = True
        with contextlib.suppress(Exception):
            await websocket.close()
        logger.info(f"WS отключение | user_id={conn.user_id}")


async def _sender(conn: Connection) -> None:
    """Единственный, кто пишет в сокет: очередь развязывает рассылку и сеть."""
    while True:
        payload = await conn.queue.get()
        await conn.websocket.send_json(payload)


async def _revalidate(conn: Connection, redis, token: str) -> None:
    """Периодически перепроверяет сессию.

    Соединение может висеть сутками, а access-токен живёт час: без этой
    проверки ни выход из системы, ни каскадный отзыв при краже токена не
    закрывали бы уже открытый сокет. Обновление токена старый ключ не удаляет,
    поэтому штатная ротация соединение не рвёт — оно доживёт до конца TTL, и
    клиент переподключится уже с новой кукой.
    """
    while True:
        await asyncio.sleep(settings.SUPPORT_WS_REVALIDATE_SECONDS)
        if await redis.get(security.session_key(token)) is None:
            logger.info(f"WS сессия истекла | user_id={conn.user_id}")
            with contextlib.suppress(Exception):
                await conn.websocket.close(code=WS_CLOSE_UNAUTHORIZED)
            return


async def _receiver(conn: Connection, app) -> None:
    """Входящие кадры.

    Принимаются только «печатает…» и ping. Отправку сообщений и отметку
    прочтения сокет не принимает: это записи, у них есть свои HTTP-ручки с
    валидацией, ответом и кодами ошибок, а второй способ сделать то же самое
    рано или поздно разошёлся бы с первым.
    """
    last_typing = 0.0
    last_procurement_typing = 0.0
    loop = asyncio.get_running_loop()
    while True:
        try:
            raw = await conn.websocket.receive_text()
        except WebSocketDisconnect:
            return
        if len(raw) > _MAX_FRAME_BYTES:
            logger.warning(f"WS кадр слишком велик | user_id={conn.user_id}")
            continue
        try:
            frame = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if not isinstance(frame, dict):
            continue

        kind = frame.get("type")
        if kind == "ping":
            conn.offer({"event": "pong", "ticket_id": None, "data": {}})
            continue
        if kind == "procurement_typing":
            # Свой счётчик паузы: «печатает» в чате поддержки и в заявке не глушат друг друга.
            now = loop.time()
            if now - last_procurement_typing < settings.SUPPORT_WS_TYPING_THROTTLE_SECONDS:
                continue
            last_procurement_typing = now
            await _handle_procurement_typing(conn, app, frame.get("request_id"), frame.get("company_id"))
            continue
        if kind != "typing":
            logger.warning(f"WS неизвестный кадр | user_id={conn.user_id} type={kind}")
            continue

        now = loop.time()
        if now - last_typing < settings.SUPPORT_WS_TYPING_THROTTLE_SECONDS:
            continue
        last_typing = now
        await _handle_typing(conn, app, frame.get("ticket_id"))


async def _handle_typing(conn: Connection, app, ticket_id) -> None:
    if not isinstance(ticket_id, int):
        return
    pool = getattr(app.state, "pool", None)
    events = getattr(app.state, "support_events", None)
    if pool is None or events is None:
        return
    ticket = await SupportRepository(pool).get_ticket(ticket_id)
    if ticket is None:
        return
    # Писать в тикет может владелец, читать — ещё и любой администратор.
    # «Печатает…» шлём по тому же правилу, что и сообщение.
    if not conn.is_admin and ticket["user_id"] != conn.user_id:
        return
    events.typing(
        ticket_id=ticket_id,
        ticket_user_id=ticket["user_id"],
        role="admin" if conn.is_admin else "user",
    )


async def _handle_procurement_typing(conn: Connection, app, request_id, company_id) -> None:
    """«Печатает…» в обсуждении заявки комплектации (ветка «заявка × компания»).

    Право то же, что у сообщения: дизайнер — владелец проекта, компания — её владелец, пока
    заявка ей видна; в закрытую заявку не пишут, и печатать в неё не о чем. Чужой или
    кривой кадр молча отбрасывается: отвечать на него нечем, а ошибка в логе на каждое
    нажатие клавиши была бы шумом.
    """
    if not isinstance(request_id, int) or not isinstance(company_id, int):
        return
    if isinstance(request_id, bool) or isinstance(company_id, bool):
        return
    pool = getattr(app.state, "pool", None)
    events = getattr(app.state, "procurement_events", None)
    if pool is None or events is None:
        return
    row = await ProcurementRepository(pool).thread_participants(request_id, company_id)
    if row is None or not row["chat_open"]:
        return
    if conn.user_id == row["designer_user_id"]:
        events.typing(request_id, company_id, "designer", [row["company_user_id"]])
    elif conn.user_id == row["company_user_id"] and row["company_sees"]:
        events.typing(request_id, company_id, "company", [row["designer_user_id"]])
