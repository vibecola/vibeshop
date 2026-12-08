from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from app.exceptions import ForbiddenError
from app.utils import security
from app.utils.logging import get_logger
from app.utils.token_compare import tokens_match

logger = get_logger("utils.admin_auth")

# Заголовки, которые nginx ставит в каждом location к api-server
# (services/nginx/default.conf). Запрос хотя бы с одним из них пришёл через
# прокси, то есть из интернета; ssh-туннель на 127.0.0.1:8000 хоста идёт мимо
# nginx и их не несёт.
_PROXY_HEADERS = ("x-forwarded-for", "x-real-ip", "x-forwarded-proto")


def _service_user(request: Request) -> dict | None:
    """Пользователь сервисного вызова, если пришёл X-Service-Token; иначе None.

    Неверный или ненастроенный токен — отказ, а не проход дальше к сессии:
    скрипт с опечаткой в токене должен узнать об этом сразу.

    Токен принимается только в обход nginx (NEC-577): он открывает всё
    админское API без сессии и капчи, и утёкший файл не должен работать из
    интернета. nginx режет заголовок и сам, здесь — второй рубеж на случай
    правки его конфига. Проверка идёт до сверки токена: снаружи нельзя узнать
    ни верен ли токен, ни настроен ли он вообще.
    """
    from app.config import settings

    service_token = request.headers.get("X-Service-Token")
    if not service_token:
        return None
    if any(header in request.headers for header in _PROXY_HEADERS):
        logger.warning("X-Service-Token через прокси отклонён | path=%s", request.url.path)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Сервисный токен принимается только через ssh-туннель к api-server",
        )
    if not settings.SERVICE_TOKEN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Сервисный токен не настроен на сервере",
        )
    if not tokens_match(service_token, settings.SERVICE_TOKEN):
        logger.warning("Invalid X-Service-Token in admin request")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Неверный сервисный токен",
        )
    return {"id": 0, "user_type": "admin", "service": True}


async def require_admin(
    request: Request,
    current_user: dict | None = Depends(security.get_current_user_optional),
) -> dict:
    """Allow admin session auth or service-token auth for admin endpoints."""
    service_user = _service_user(request)
    if service_user:
        return service_user

    if current_user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Не авторизован",
        )

    try:
        security.check_admin(current_user, "управлять admin-эндпоинтом")
    except ForbiddenError as e:
        logger.warning(
            "Unauthorized access to admin endpoint | user_id=%s user_type=%s",
            current_user.get("id"),
            current_user.get("user_type"),
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    return current_user


AdminUserDep = Annotated[dict, Depends(require_admin)]


async def require_user_or_service(
    request: Request,
    current_user: dict | None = Depends(security.get_current_user_optional),
) -> dict:
    """Ручка кабинета, в которую можно и скрипту: сессия любой роли или X-Service-Token.

    Роль и владение проверяет сервис, как и раньше. Сервисный вызов приходит
    админом, поэтому проверка владения для него не срабатывает — ровно как для
    админской сессии.
    """
    service_user = _service_user(request)
    if service_user:
        return service_user
    if current_user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Не авторизован",
        )
    return current_user


UserOrServiceDep = Annotated[dict, Depends(require_user_or_service)]


def audit_actor(current_user: dict) -> str:
    """Подпись изменения в журнале: кто его сделал.

    Вызов по X-Service-Token приходит с `id = 0`, и `admin:0` в журнале
    выглядел бы как запись несуществующего админа. Скрипт подписывается как
    `service` — отличить его от человека и есть смысл журнала.
    """
    if current_user.get("service"):
        return "service"
    return f"admin:{current_user['id']}"


async def require_admin_or_test_reader(
    request: Request,
    current_user: dict | None = Depends(security.get_current_user_optional),
) -> dict:
    """
    Пустить админа — или внешнего читателя с X-Test-Token.

    Тестовый токен нужен, чтобы отдать наружу черновую статью (мобильной
    команде — витрину блоков), не раздавая SERVICE_TOKEN: тот открывает всё
    админское API целиком, включая запись и удаление. Этот же токен вешается
    только на чтение одной статьи, поэтому им нельзя ни опубликовать, ни
    испортить ничего.

    Отсутствие заголовка — обычная админская проверка, поведение не меняется.
    """
    from app.config import settings

    test_token = request.headers.get("X-Test-Token")
    if test_token:
        if not settings.TEST_TOKEN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Тестовый токен не настроен на сервере",
            )
        if not tokens_match(test_token, settings.TEST_TOKEN):
            logger.warning("Invalid X-Test-Token in admin request")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Неверный тестовый токен",
            )
        return {"id": 0, "user_type": "admin", "service": True, "read_only": True}

    return await require_admin(request, current_user)


TestReaderDep = Annotated[dict, Depends(require_admin_or_test_reader)]
