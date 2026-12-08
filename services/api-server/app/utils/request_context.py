"""Кто и куда сейчас стучится — для сообщений, уходящих наружу (ntfy).

Лимиты на картинки срабатывают в `app/clients/s3.py`, куда ни `Request`, ни
сессия не доходят и не должны: клиент хранилища ничего не знает про HTTP, и
протаскивать пользователя параметром через все `upload_image` — это менять
десяток вызовов ради одного уведомления. Но алерт без ответа на «кто это
сделал» бесполезен, поэтому актор и маршрут кладутся в ContextVar на входе
запроса и читаются в точке отказа.

ContextVar копируется в дочерние задачи в момент их создания, так что значение
видно и внутри `asyncio.to_thread`, и в fire-and-forget задачах уведомления.
"""
from contextvars import ContextVar

# None — запрос без сессии (публичный эндпоинт) либо работа вне запроса
# (фоновая задача, скрипт).
_actor: ContextVar[dict | None] = ContextVar("request_actor", default=None)
_route: ContextVar[str] = ContextVar("request_route", default="")

# IP и User-Agent текущего запроса — для журнала действий. Кладутся там же, где
# актор (зависимости auth), а не в middleware: AccessLogMiddleware стоит СНАРУЖИ
# ProxyHeadersMiddleware и до обработчика видит в scope адрес nginx, а не
# клиента — настоящий адрес появляется там только после `call_next`, то есть
# когда запись в журнал уже прошла.
_client: ContextVar[tuple[str | None, str | None]] = ContextVar(
    "request_client", default=(None, None)
)

# Длинный User-Agent в журнале бесполезен, а места занимает на каждой строке.
_MAX_USER_AGENT_LEN = 512

# user_type/role из сессии → человекочитаемое слово для алерта.
_ACTOR_NAMES = {
    "company": "Компания",
    "specialist": "Специалист",
    "admin": "Администратор",
    "customer": "Клиент",
}


def set_actor(user: dict | None) -> None:
    """Запомнить пользователя текущего запроса (вызывается из зависимостей auth)."""
    _actor.set(user)


def set_route(method: str, path: str) -> None:
    """Запомнить метод и путь текущего запроса (вызывается из middleware)."""
    _route.set(f"{method} {path}")


def get_route() -> str:
    return _route.get()


def set_client(ip: str | None, user_agent: str | None) -> None:
    """Запомнить адрес и клиента запроса (вызывается из зависимостей auth)."""
    if user_agent and len(user_agent) > _MAX_USER_AGENT_LEN:
        user_agent = user_agent[:_MAX_USER_AGENT_LEN]
    _client.set((ip, user_agent))


def get_client() -> tuple[str | None, str | None]:
    """`(ip, user_agent)`; `(None, None)` вне запроса — в фоновом цикле."""
    return _client.get()


def get_actor() -> dict | None:
    """Пользователь текущего запроса или None (публичный эндпоинт, фон)."""
    return _actor.get()


def describe_actor() -> str:
    """«Компания id=42» — строка для алерта.

    Роль берётся из сессии (`user_type`, с откатом на `role`). Неизвестная роль
    показывается как есть, а не подменяется прочерком: в алерте важнее увидеть
    незнакомое значение, чем ровный текст.
    """
    user = _actor.get()
    if not user:
        return "Аноним (без сессии)"
    role = str(user.get("user_type") or user.get("role") or "").lower()
    name = _ACTOR_NAMES.get(role) or (f"Роль '{role}'" if role else "Неизвестная роль")
    user_id = user.get("id")
    return f"{name} id={user_id}" if user_id is not None else f"{name} (id неизвестен)"
