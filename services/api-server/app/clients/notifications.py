"""Внутренний gRPC-клиент сервиса мобильных уведомлений."""

import grpc
from fastapi import HTTPException
from google.protobuf.message import Message

from app.config import settings
from app.utils.logging import get_logger
from generated.notifications_pb2_grpc import NotificationsStub

logger = get_logger("clients.notifications")

_channel: grpc.aio.Channel | None = None
_stub: NotificationsStub | None = None
_ERRORS = {
    grpc.StatusCode.INVALID_ARGUMENT: (400, "Проверьте параметры уведомления"),
    grpc.StatusCode.NOT_FOUND: (404, "Выпуск или устройство не найдено"),
    grpc.StatusCode.ALREADY_EXISTS: (409, "Запись уже существует"),
    grpc.StatusCode.ABORTED: (409, "Операция конфликтует с предыдущей"),
    grpc.StatusCode.FAILED_PRECONDITION: (409, "Операция недоступна в текущем состоянии"),
    grpc.StatusCode.PERMISSION_DENIED: (403, "Недостаточно прав для этой операции"),
    grpc.StatusCode.RESOURCE_EXHAUSTED: (429, "Слишком много запросов"),
}
_UNAVAILABLE = (503, "Сервис уведомлений временно недоступен")
_REGISTRATION_CONFLICTS = {
    "push_token_in_use": "Пуш-токен зарегистрирован за другой установкой.",
    "registration_stale": "Регистрация устарела. Повторите запрос.",
    "registration_key_mismatch": "Ключ регистрации уже использован для другого запроса.",
    "registration_key_confirmed": "Повторная выдача ключа установки завершена.",
}


def enabled() -> bool:
    return bool(settings.NOTIFICATIONS_GRPC_TARGET and settings.NOTIFICATIONS_TOKEN)


async def init_client() -> None:
    global _channel, _stub
    if _stub is None and enabled():
        _channel = grpc.aio.insecure_channel(settings.NOTIFICATIONS_GRPC_TARGET)
        _stub = NotificationsStub(_channel)


async def close_client() -> None:
    global _channel, _stub
    if _channel is not None:
        await _channel.close()
    _channel = None
    _stub = None


async def call(method: str, message: Message, *, timeout: float = 5):
    if _stub is None:
        await init_client()
    if _stub is None:
        raise HTTPException(status_code=_UNAVAILABLE[0], detail=_UNAVAILABLE[1])

    try:
        return await getattr(_stub, method)(
            message,
            metadata=(("x-notifications-token", settings.NOTIFICATIONS_TOKEN),),
            timeout=timeout,
        )
    except grpc.aio.AioRpcError as exc:
        code = exc.code()
        http_status, detail = _ERRORS.get(code, _UNAVAILABLE)
        headers = None
        if code == grpc.StatusCode.FAILED_PRECONDITION and method == "SendAccountPush":
            detail = "У аккаунта нет доступных устройств с разрешёнными уведомлениями."
        elif method == "RegisterInstallation":
            if code == grpc.StatusCode.PERMISSION_DENIED:
                detail = "Проверьте ключ и платформу установки."
            elif http_status == 409:
                for key, value in exc.trailing_metadata() or ():
                    if key == "x-error-code" and value in _REGISTRATION_CONFLICTS:
                        detail = _REGISTRATION_CONFLICTS[value]
                        headers = {"X-Error-Code": value}
                        break
        if http_status >= 500:
            logger.warning("RPC мобильных уведомлений недоступен | method=%s code=%s", method, code)
        raise HTTPException(status_code=http_status, detail=detail, headers=headers) from exc
