from typing import Annotated
from urllib.parse import urlencode

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm

from app.config import settings
from app.database import get_db_pool
from app.exceptions import ValidationError
from app.models import (
    ChangePasswordRequest,
    EmailChangeConfirmRequest,
    EmailChangeRequest,
    EmailRegisterConfirmRequest,
    EmailRegisterRequest,
    ForgotPasswordRequest,
    RegisterWithInviteRequest,
    RegisterWithInviteResponse,
    Token,
    UserLogin,
    UserResponse,
)
from app.models.invite_codes import InviteCodeInfoResponse
from app.models.users import PrivacyConsentRequest, ResetPasswordRequest
from app.redis import get_redis
from app.repositories.invite_codes import InviteCodeRepository
from app.repositories.password_reset import PasswordResetRepository
from app.repositories.privacy_consents import PrivacyConsentRepository
from app.repositories.sessions import SessionRepository
from app.repositories.users import UserRepository
from app.services import email_bounces
from app.services.account_slots import SLOTS_COOKIE, AccountSlotService
from app.services.email_change import EmailChangeService
from app.services.invite_codes import InviteCodeService
from app.services.password_reset import PasswordResetService
from app.services.privacy_consent import SITE_PRIVACY_POLICY_VERSION, PrivacyConsentService
from app.services.registration import RegistrationService
from app.services.sessions import SessionService
from app.services.users import UserService
from app.utils import procurement_pilot, security
from app.utils.captcha import verify_captcha
from app.utils.logging import get_logger
from app.utils.rate_limit import (
    RATE_LIMIT_AUTH,
    RATE_LIMIT_INVITE_LOOKUP,
    RATE_LIMIT_REGISTER,
    limiter,
)

logger = get_logger("routers.users")

router = APIRouter(tags=["Users"])

# Dependency
def get_user_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> UserRepository:
    return UserRepository(pool)

def get_user_service(repo: UserRepository = Depends(get_user_repository)) -> UserService:
    return UserService(repo)

UserServiceDep = Annotated[UserService, Depends(get_user_service)]


def get_session_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> SessionRepository:
    return SessionRepository(pool)

def get_session_service(
    session_repo: SessionRepository = Depends(get_session_repository),
    redis=Depends(get_redis),
) -> SessionService:
    return SessionService(session_repo, redis)

SessionServiceDep = Annotated[SessionService, Depends(get_session_service)]


def get_account_slot_service(
    session_service: SessionServiceDep,
    session_repo: SessionRepository = Depends(get_session_repository),
) -> AccountSlotService:
    return AccountSlotService(session_repo, session_service)

AccountSlotServiceDep = Annotated[AccountSlotService, Depends(get_account_slot_service)]


def get_invite_code_repository(pool: asyncpg.Pool = Depends(get_db_pool)) -> InviteCodeRepository:
    return InviteCodeRepository(pool)

def get_invite_code_service(
    invite_repo: InviteCodeRepository = Depends(get_invite_code_repository),
    user_repo: UserRepository = Depends(get_user_repository),
) -> InviteCodeService:
    return InviteCodeService(invite_repo, user_repo)

InviteCodeServiceDep = Annotated[InviteCodeService, Depends(get_invite_code_service)]


def get_registration_service(
    invite_repo: InviteCodeRepository = Depends(get_invite_code_repository),
    user_repo: UserRepository = Depends(get_user_repository),
    redis=Depends(get_redis),
) -> RegistrationService:
    return RegistrationService(invite_repo, user_repo, redis)

RegistrationServiceDep = Annotated[RegistrationService, Depends(get_registration_service)]


def get_password_reset_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
    redis=Depends(get_redis),
) -> PasswordResetService:
    return PasswordResetService(PasswordResetRepository(pool), UserRepository(pool), redis)

PasswordResetServiceDep = Annotated[PasswordResetService, Depends(get_password_reset_service)]


def get_email_change_service(
    repo: UserRepository = Depends(get_user_repository),
    redis=Depends(get_redis),
) -> EmailChangeService:
    return EmailChangeService(repo, redis)

EmailChangeServiceDep = Annotated[EmailChangeService, Depends(get_email_change_service)]


def _set_access_cookie(response: Response, access_token: str) -> None:
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=not settings.is_dev,
        samesite="lax",
        path="/",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=not settings.is_dev,
        samesite="lax",
        path="/api/auth",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 3600,
    )


def _set_slots_cookie(response: Response, value: str) -> None:
    """Кука запомненных входов (NEC-584). Пустой список — снять её, а не хранить пустую.

    Путь тот же, что у refresh-куки: читают её только ручки `/api/auth/...`.
    """
    if not value:
        response.delete_cookie(key=SLOTS_COOKIE, path="/api/auth")
        return
    response.set_cookie(
        key=SLOTS_COOKIE,
        value=value,
        httponly=True,
        secure=not settings.is_dev,
        samesite="lax",
        path="/api/auth",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 3600,
    )


# --- Auth ---

@router.post('/auth', response_model=Token)
@limiter.limit(RATE_LIMIT_AUTH)
async def authenticate_user(
    request: Request,
    response: Response,
    user_input: UserLogin,
    service: UserServiceDep,
    session_service: SessionServiceDep,
    slot_service: AccountSlotServiceDep,
):
    """Вход пользователя.

    `keep_current` — вход из «Добавить аккаунт»: текущий вход браузера не
    бросается, а откладывается в `account_slots`, и к нему потом вернутся
    одним нажатием. Откладывается только после проверки пароля: неудачная
    попытка не должна выбросить человека из аккаунта, в котором он был.
    """
    await verify_captcha(user_input.cap_token)

    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    access_token, refresh_token = await service.authenticate_user(
        user_input, ip, user_agent, session_service
    )

    if user_input.keep_current:
        slots = await slot_service.park_active(
            request.cookies.get("access_token"),
            request.cookies.get("refresh_token"),
            request.cookies.get(SLOTS_COOKIE),
        )
        _set_slots_cookie(response, slots)

    _set_access_cookie(response, access_token)
    _set_refresh_cookie(response, refresh_token)

    return {"access_token": access_token, "token_type": "bearer"}


@router.post('/auth/swagger', response_model=Token, include_in_schema=False)
@limiter.limit(RATE_LIMIT_AUTH)
async def authenticate_swagger(
    request: Request,
    response: Response,
    service: UserServiceDep,
    session_service: SessionServiceDep,
    form_data: OAuth2PasswordRequestForm = Depends(),
):
    """Авторизация для Swagger UI (form data)."""
    if settings.is_prod:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    from app.models import UserLogin

    user_input = UserLogin(username=form_data.username, password=form_data.password)
    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    access_token, refresh_token = await service.authenticate_user(
        user_input, ip, user_agent, session_service
    )

    _set_access_cookie(response, access_token)

    return {"access_token": access_token, "token_type": "bearer"}


@router.post('/auth/logout')
async def logout(
    request: Request,
    response: Response,
    session_service: SessionServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Выход — удаляет сессию из Redis и отзывает refresh в БД.

    Запомненные входы браузера (`account_slots`) выход не трогает: человек
    вышел из одного аккаунта, а не из всех, и страница входа предложит
    остальные. Убрать отложенный вход — `POST /auth/accounts/forget`.
    """
    access_token_raw = request.cookies.get("access_token")
    refresh_token_raw = request.cookies.get("refresh_token")

    await session_service.revoke_session(access_token_raw, refresh_token_raw)

    response.delete_cookie(key="access_token", path="/")
    response.delete_cookie(key="refresh_token", path="/api/auth")
    return {"status": "success", "message": "Вы вышли из системы"}


@router.post('/auth/refresh')
@limiter.limit("30/minute")
async def refresh_tokens(
    request: Request,
    response: Response,
    session_service: SessionServiceDep,
):
    """Ротация токенов: старый refresh → новая пара (access + refresh)."""
    refresh_token_raw = request.cookies.get("refresh_token")
    if not refresh_token_raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh-токен отсутствует",
        )

    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    pool = request.app.state.pool

    try:
        new_access, new_refresh = await session_service.refresh(
            refresh_token_raw, ip, user_agent, pool
        )
    except HTTPException as exc:
        if exc.status_code != status.HTTP_401_UNAUTHORIZED:
            raise
        # Пара мертва окончательно: отозвана, истекла или неизвестна. Отказ
        # обязан унести её с собой, иначе браузер приносит её снова на каждый
        # фоновый опрос и на каждое открытие формы входа — а повторное
        # предъявление отозванного токена и есть то, что отзывает цепочку.
        # Свежий вход, сделанный в соседней вкладке, умирал именно так. То же
        # самое делает /api/auth/web-session на своём 401.
        return _dead_session_response(exc)

    _set_access_cookie(response, new_access)
    _set_refresh_cookie(response, new_refresh)

    return {"status": "success"}


def _dead_session_response(exc: HTTPException) -> JSONResponse:
    """401 вместе со снятием обеих кук.

    Отдельным ответом, а не `response` из аргументов ручки: куки, поставленные
    на него, уезжают только с успешным возвратом, а исключение отдаётся мимо.
    """
    response = JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={"detail": exc.detail},
    )
    response.delete_cookie(key="access_token", path="/")
    response.delete_cookie(key="refresh_token", path="/api/auth")
    return response


def _safe_web_return_path(value: str) -> str:
    """Allow only same-origin absolute paths in auth redirects."""
    if (
        not value.startswith("/")
        or value.startswith("//")
        or "\\" in value
        or any(ord(char) < 32 for char in value)
    ):
        return "/"
    return value


def _login_url(target: str) -> str:
    """Страница входа, помнящая, куда человек шёл.

    Без `next` вход выглядит как «ничего не произошло»: гость открывает
    /analytics, его уводит сюда, он логинится — и попадает на дефолтную
    страницу раздела, а не туда, куда шёл. Открыть адрес заново он, скорее
    всего, не догадается: в его глазах вход просто не сработал.
    """
    if target == "/":
        return "/login"
    return f"/login?{urlencode({'next': target})}"


@router.get("/auth/web-session", include_in_schema=False)
async def restore_web_session(
    request: Request,
    session_service: SessionServiceDep,
    next_url: str = Query("/", alias="next"),
    anon_url: str = Query("", alias="anon"),
):
    """Restore an expired web access cookie before rendering a protected page.

    `anon` — куда уводить того, у кого сессии не оказалось вовсе. По умолчанию
    это форма входа: сюда приходят с закрытых страниц, и человек шёл именно
    туда. Но приходят и с запуска установленного приложения, где ответ «сессии
    нет» означает просто «гость», а не «войди»: у ярлыка на домашнем экране нет
    страницы, с которой его увели, и упереться в форму входа при каждом запуске
    гость не должен. Значение проверяется тем же `_safe_web_return_path`, что и
    `next`: чужой origin здесь был бы таким же готовым фишинговым переходом.
    """
    target = _safe_web_return_path(next_url)
    anon_target = _safe_web_return_path(anon_url) if anon_url else _login_url(target)
    refresh_token_raw = request.cookies.get("refresh_token")
    if not refresh_token_raw:
        return RedirectResponse(
            url=anon_target, status_code=status.HTTP_303_SEE_OTHER
        )

    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    try:
        new_access, new_refresh = await session_service.refresh(
            refresh_token_raw,
            ip,
            user_agent,
            request.app.state.pool,
        )
    except HTTPException as exc:
        if exc.status_code != status.HTTP_401_UNAUTHORIZED:
            raise
        response = RedirectResponse(
            url=anon_target, status_code=status.HTTP_303_SEE_OTHER
        )
        response.delete_cookie(key="access_token", path="/")
        response.delete_cookie(key="refresh_token", path="/api/auth")
        return response

    response = RedirectResponse(url=target, status_code=status.HTTP_303_SEE_OTHER)
    _set_access_cookie(response, new_access)
    _set_refresh_cookie(response, new_refresh)
    return response


@router.get(
    '/auth/invite/{code}',
    response_model=InviteCodeInfoResponse,
    summary="Получить информацию об инвайт-коде",
    description=(
        "Возвращает тип аккаунта (`target_type`) и роль (`role`) для указанного инвайт-кода "
        "без его активации. Используется на фронтенде для отображения типа регистрируемого аккаунта.\n\n"
        "**Ошибки:**\n"
        "- `400` — инвайт-код уже использован\n"
        "- `404` — инвайт-код не существует\n"
        "- `429` — превышен лимит запросов"
    ),
)
@limiter.limit(RATE_LIMIT_INVITE_LOOKUP)
async def get_invite_code_info(
    request: Request,
    code: str,
    service: InviteCodeServiceDep,
):
    """Проверить инвайт-код и получить тип аккаунта без регистрации."""
    invite = await service.lookup_invite_code(code)
    return InviteCodeInfoResponse(
        target_type=invite["target_type"],
        role=invite.get("role"),
        company_name=invite.get("company_name"),
    )


# --- Create ---

@router.post(
    '/auth/register',
    response_model=RegisterWithInviteResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Регистрация специалиста по инвайт-коду",
    description=(
        "Регистрирует нового специалиста (`user_type=specialist`) по одноразовому инвайт-коду.\n\n"
        "**Порядок действий:**\n"
        "1. Администратор создаёт инвайт-код через `POST /api/admin/invite-codes` и передаёт токен специалисту.\n"
        "2. Специалист вызывает этот эндпоинт с логином, паролем, кодом и токеном капчи.\n"
        "3. После успешной регистрации код становится недействительным (`is_used=true`).\n\n"
        "**Ошибки:**\n"
        "- `400` — код уже использован, капча не пройдена\n"
        "- `404` — инвайт-код не существует\n"
        "- `409` — пользователь с таким именем уже существует\n"
        "- `503` — сервис капчи недоступен"
    ),
)
@limiter.limit(RATE_LIMIT_REGISTER)
async def register_with_invite(
    request: Request,
    response: Response,
    body: RegisterWithInviteRequest,
    service: InviteCodeServiceDep,
    session_service: SessionServiceDep,
):
    """Регистрация по инвайт-коду (специалист или компания) с автоматической авторизацией."""
    await verify_captcha(body.cap_token)

    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    user_id, username, user_type, role = await service.register_with_invite(
        body.username, body.password, body.invite_code
    )

    access_token, refresh_token = await session_service.create_session_pair(
        user={"id": user_id, "username": username, "user_type": user_type},
        ip=ip,
        user_agent=user_agent,
    )

    _set_access_cookie(response, access_token)
    _set_refresh_cookie(response, refresh_token)

    return RegisterWithInviteResponse(
        id=user_id,
        username=username,
        user_type=user_type,
        role=role,
    )


@router.post(
    '/auth/register/request',
    response_model=dict,
    summary="Регистрация по email — шаг 1: отправка кода подтверждения",
    description=(
        "Принимает email, пароль и инвайт-код. Проверяет, что почта свободна, "
        "а инвайт существует и не использован, после чего отправляет 6-значный "
        "код на указанный адрес. **Аккаунт на этом шаге не создаётся** — данные "
        "хранятся в Redis 15 минут до подтверждения кодом. Инвайт-код не гасится.\n\n"
        "**Ошибки:**\n"
        "- `400` — инвайт-код уже использован, капча не пройдена\n"
        "- `404` — инвайт-код не существует\n"
        "- `409` — почта уже используется другим аккаунтом\n"
        "- `429` — превышен лимит запросов"
    ),
)
@limiter.limit(RATE_LIMIT_REGISTER)
async def register_request(
    request: Request,
    body: EmailRegisterRequest,
    service: RegistrationServiceDep,
):
    """Шаг 1 регистрации по email: отправка кода подтверждения."""
    ttl = await service.request_registration(
        body.email, body.password, body.invite_code, body.cap_token
    )
    return {
        "status": "success",
        "msg": "Код подтверждения отправлен на указанный адрес",
        "expires_in": ttl,
    }


@router.post(
    '/auth/register/confirm',
    response_model=RegisterWithInviteResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Регистрация по email — шаг 2: подтверждение кодом",
    description=(
        "Проверяет 6-значный код из письма. При совпадении создаёт аккаунт "
        "(логин — email, имя пользователя не задаётся), авто-профиль по типу "
        "инвайта, гасит инвайт-код и авторизует пользователя (cookie-сессия).\n\n"
        "**Ошибки:**\n"
        "- `400` — неверный код либо запрос не найден / истёк\n"
        "- `409` — почта уже используется другим аккаунтом\n"
        "- `429` — превышено число попыток ввода кода"
    ),
)
@limiter.limit(RATE_LIMIT_REGISTER)
async def register_confirm(
    request: Request,
    response: Response,
    body: EmailRegisterConfirmRequest,
    service: RegistrationServiceDep,
    session_service: SessionServiceDep,
    slot_service: AccountSlotServiceDep,
):
    """Шаг 2 регистрации по email: подтверждение кода и создание аккаунта.

    `keep_current` — регистрация из «Добавить аккаунт»: как и при входе,
    текущий вход откладывается в `account_slots`, и только после того, как код
    сошёлся и аккаунт создан.
    """
    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    user_id, username, user_type, role = await service.confirm_registration(
        body.email, body.code
    )

    access_token, refresh_token = await session_service.create_session_pair(
        user={
            "id": user_id,
            "username": username,
            "user_type": user_type,
            "email": body.email,
        },
        ip=ip,
        user_agent=user_agent,
    )

    if body.keep_current:
        slots = await slot_service.park_active(
            request.cookies.get("access_token"),
            request.cookies.get("refresh_token"),
            request.cookies.get(SLOTS_COOKIE),
        )
        _set_slots_cookie(response, slots)

    _set_access_cookie(response, access_token)
    _set_refresh_cookie(response, refresh_token)

    return RegisterWithInviteResponse(
        id=user_id,
        username=username,
        user_type=user_type,
        role=role,
    )


# --- Read ---

@router.get("/users/me", response_model=UserResponse)
async def get_me(
    current_user: dict = Depends(security.get_current_user),
    pool: asyncpg.Pool = Depends(get_db_pool),
):
    return UserResponse(
        id=current_user['id'],
        username=current_user['username'],
        user_type=current_user['user_type'],
        email=current_user.get('email'),
        deleted_at=current_user.get('deleted_at'),
        procurement=procurement_pilot.user_allowed(current_user),
        email_problem=(
            await email_bounces.problem_for_user(pool, current_user['id']) if current_user.get('email') else None
        ),
        privacy_consent_required=await PrivacyConsentService(PrivacyConsentRepository(pool)).required(
            current_user
        ),
        privacy_policy_version=SITE_PRIVACY_POLICY_VERSION,
    )


@router.post("/users/me/privacy-consent", status_code=status.HTTP_204_NO_CONTENT)
async def accept_privacy_consent(
    request: Request,
    body: PrivacyConsentRequest,
    current_user: dict = Depends(security.get_current_user),
    pool: asyncpg.Pool = Depends(get_db_pool),
):
    """Согласие с текущей редакцией политики конфиденциальности сайта.

    Кабинет компании и специалиста закрыт окном, пока его нет. Каждое
    согласие пишется в журнал с IP и браузером.
    """
    try:
        await PrivacyConsentService(PrivacyConsentRepository(pool)).accept(
            current_user,
            body.version,
            ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )
    except ValidationError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/users/me/email-problem/dismiss", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_email_problem(
    current_user: dict = Depends(security.get_current_user),
    pool: asyncpg.Pool = Depends(get_db_pool),
):
    """«Я проверил адрес»: плашка об отказе доставки скрыта до следующего отказа."""
    await email_bounces.dismiss(pool, current_user['id'])
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get('/users/{user_id}', response_model=UserResponse)
async def get_user_by_id(
    user_id: int,
    service: UserServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Получить информацию о пользователе (для админов)"""
    user = await service.get_user_by_id(user_id, current_user)
    return user


# --- Update ---

@router.patch('/users/me/password', response_model=dict)
async def change_password(
    data: ChangePasswordRequest,
    service: UserServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Изменить пароль"""
    msg = await service.change_password(current_user['id'], data.old_password, data.new_password)
    return {"status": "success", "msg": msg}

@router.post(
    '/users/me/email/request',
    response_model=dict,
    summary="Отправить код подтверждения на почту",
    description=(
        "Генерирует 6-значный код и отправляет его письмом на указанный адрес.\n\n"
        "Один эндпоинт для двух сценариев — режим определяется тем, есть ли у аккаунта почта:\n"
        "- **почты ещё нет** — первичная привязка (письмо «Подтвердите ваш e-mail»);\n"
        "- **почта уже есть** — смена адреса (письмо «Смена e-mail» с блоком «старый → новый»).\n\n"
        "Требует авторизации (cookie `access_token`). Код живёт 15 минут в Redis, "
        "на аккаунт хранится только один активный запрос — повторный вызов перезаписывает прежний "
        "(используется для повторной отправки кода).\n\n"
        "При смене **уже привязанного** адреса нужно передать текущий пароль "
        "(`password`) — это защищает от увода аккаунта через перехваченную сессию. "
        "Для первичной привязки (почты ещё нет) пароль не требуется.\n\n"
        "**Тело запроса:**\n"
        "```json\n{ \"new_email\": \"name@example.com\", \"password\": \"текущий пароль\" }\n```\n\n"
        "**Ответ `200`:**\n"
        '```json\n{ "status": "success", "msg": "Код подтверждения отправлен на новый адрес", '
        '"expires_in": 900 }\n```\n'
        "`expires_in` — срок жизни кода в секундах.\n\n"
        "**Ошибки:**\n"
        "- `400` — новый адрес совпадает с текущим, либо не передан пароль при смене\n"
        "- `401` — не авторизован или неверный пароль\n"
        "- `404` — пользователь не найден\n"
        "- `409` — адрес уже используется другим аккаунтом\n"
        "- `429` — превышен лимит запросов"
    ),
    responses={
        400: {"description": "Новый адрес совпадает с текущим или не передан пароль"},
        401: {"description": "Не авторизован или неверный пароль"},
        404: {"description": "Пользователь не найден"},
        409: {"description": "Адрес уже используется другим аккаунтом"},
        429: {"description": "Превышен лимит запросов"},
    },
)
@limiter.limit(RATE_LIMIT_AUTH)
async def request_email_change(
    request: Request,
    data: EmailChangeRequest,
    service: EmailChangeServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Запрос на привязку/смену почты: отправляет 6-значный код на указанный адрес.

    Делать это может только владелец аккаунта (текущий авторизованный
    пользователь). Код действует 15 минут и хранится в Redis.
    """
    ttl = await service.request_change(current_user['id'], data.new_email, data.password)
    return {
        "status": "success",
        "msg": "Код подтверждения отправлен на новый адрес",
        "expires_in": ttl,
    }

@router.post(
    '/users/me/email/confirm',
    response_model=dict,
    summary="Подтвердить почту 6-значным кодом",
    description=(
        "Проверяет код из письма и при совпадении привязывает/меняет адрес.\n\n"
        "Требует авторизации (cookie `access_token`). Допускается до 5 попыток ввода "
        "на один запрос; после исчерпания нужно запросить код заново через "
        "`POST /users/me/email/request`. После успеха почта обновляется в БД и в текущей "
        "Redis-сессии.\n\n"
        "**Тело запроса:**\n"
        "```json\n{ \"code\": \"123456\" }\n```\n"
        "`code` — ровно 6 цифр.\n\n"
        "**Ответ `200`:**\n"
        "```json\n{ \"status\": \"success\", \"msg\": \"Почта изменена\", \"email\": \"name@example.com\" }\n```\n\n"
        "**Ошибки:**\n"
        "- `400` — код неверный, либо запрос не найден / истёк\n"
        "- `401` — не авторизован\n"
        "- `409` — адрес уже используется другим аккаунтом\n"
        "- `429` — превышено число попыток или лимит запросов"
    ),
    responses={
        400: {"description": "Неверный код или запрос не найден / истёк"},
        401: {"description": "Не авторизован"},
        409: {"description": "Адрес уже используется другим аккаунтом"},
        429: {"description": "Превышено число попыток или лимит запросов"},
    },
)
@limiter.limit(RATE_LIMIT_AUTH)
async def confirm_email_change(
    request: Request,
    data: EmailChangeConfirmRequest,
    service: EmailChangeServiceDep,
    session_service: SessionServiceDep,
    current_user: dict = Depends(security.get_current_user),
    access_token: str | None = Depends(security.access_cookie_scheme),
):
    """Подтверждение привязки/смены почты кодом из письма."""
    new_email = await service.confirm_change(
        current_user['id'], data.code, session_service, access_token
    )
    return {"status": "success", "msg": "Почта изменена", "email": new_email}

@router.post(
    '/auth/forgot-password',
    response_model=dict,
    summary="Запросить ссылку для восстановления пароля",
    description=(
        "Принимает email и токен капчи. Если аккаунт с такой почтой существует, "
        "на неё отправляется письмо со ссылкой для смены пароля.\n\n"
        "В целях защиты от перебора зарегистрированных адресов ответ всегда "
        "одинаковый — `200`, один и тот же текст и одинаковое время ответа — "
        "независимо от того, найден аккаунт или нет.\n\n"
        "Текст ответа содержит подсказку про непривязанную почту: исторически "
        "регистрация шла по логину/паролю, и у части аккаунтов email не задан, "
        "так что письмо им не придёт в принципе. Подсказка одинакова для всех "
        "адресов и ничего не раскрывает — показывайте её пользователю.\n\n"
        "**Ошибки:**\n"
        "- `400` — капча не пройдена\n"
        "- `429` — превышен лимит запросов\n"
        "- `503` — сервис капчи недоступен"
    ),
)
@limiter.limit(RATE_LIMIT_AUTH)
async def forgot_password(
    request: Request,
    data: ForgotPasswordRequest,
    service: PasswordResetServiceDep,
):
    """Публичный запрос ссылки восстановления пароля по email."""
    await service.request_reset(data.email, data.cap_token)
    return {
        "status": "success",
        "msg": (
            "Если этот адрес привязан к аккаунту, мы отправили на него инструкции. "
            "Не пришло письмо? Возможно, почта не была привязана к аккаунту. "
            "Войдите по логину и привяжите её в профиле."
        ),
    }


@router.post('/auth/reset-password', response_model=dict)
async def reset_password_with_token(
    data: ResetPasswordRequest,
    service: PasswordResetServiceDep,
):
    """Сброс пароля через UUID-токен администратора."""
    await service.reset_password(
        data.token,
        data.new_password,
        data.confirm_new_password,
    )
    return {"status": "success", "message": "Пароль успешно изменён"}


# --- Delete ---

@router.delete("/users/me", status_code=status.HTTP_200_OK)
async def delete_me(
    request: Request,
    service: UserServiceDep,
    session_service: SessionServiceDep,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user: dict = Depends(security.get_current_user),
    access_token: str | None = Depends(security.access_cookie_scheme),
):
    """Удаление своего аккаунта (soft delete с 30-дневным грейс-периодом)"""
    deleted_at = await service.delete_me(
        current_user['id'], current_user['user_type'], pool
    )
    # Обновляем Redis-сессию — добавляем deleted_at
    if access_token and deleted_at:
        await session_service.update_session_field(
            access_token, 'deleted_at', deleted_at.isoformat()
        )
    return {
        "deleted_at": deleted_at.isoformat() if deleted_at else None,
        "days_left": settings.ACCOUNT_DELETE_GRACE_DAYS,
    }

@router.get('/admin/companies/{company_id}/account', status_code=status.HTTP_200_OK)
async def company_account_deletion_preview(
    company_id: int,
    service: UserServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Что заденет удаление аккаунта компании: число незавершённых заказов."""
    return {"active_orders": await service.company_active_orders(company_id, current_user)}


@router.delete('/admin/companies/{company_id}/account', status_code=status.HTTP_200_OK)
async def delete_company_account(
    company_id: int,
    service: UserServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Удалить аккаунт компании (админ): то же, что DELETE /users/me у компании."""
    deleted_at = await service.delete_company_account(company_id, current_user)
    return {
        "deleted_at": deleted_at.isoformat() if deleted_at else None,
        "days_left": settings.ACCOUNT_DELETE_GRACE_DAYS,
    }


@router.delete('/users/{user_id}', status_code=status.HTTP_200_OK)
async def delete_user_admin(
    user_id: int,
    service: UserServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """Удалить пользователя (доступно только админу). Нельзя удалить другого админа."""
    # Передаем current_user, так как сервис проверяет права и не удаляет админов
    # Но в старом коде было delete_user(pool, user_id), а проверки в роутере
    # В сервисе я реализовал проверки внутри delete_user(user_id, current_user)
    
    # Однако, метод сервиса `delete_user` я назвал так, что он делает soft delete по ID с проверкой прав.
    # Давайте уточним.
    
    # В сервисе:
    # async def delete_user(self, user_id: int, current_user: dict) -> str:
    # это как раз то что нужно для админского удаления.
    
    msg = await service.delete_user(user_id, current_user)
    return {"status": "success", "msg": msg}

@router.delete('/users/{user_id}/hard', status_code=status.HTTP_200_OK)
async def delete_user_hard(
    user_id: int,
    service: UserServiceDep,
    x_admin_token: str = Header(alias="X-Admin-Token"),
    current_user: dict = Depends(security.get_current_user),
    redis=Depends(get_redis),
):
    """
    Hard delete пользователя (полное удаление из БД).
    Доступно только админу при наличии спец. токена.

    Компанию, за которой числятся заказы, физически удалить нельзя — такой
    аккаунт обезличивается (вход в него всё равно становится невозможен).
    """
    msg = await service.delete_user_hard(user_id, x_admin_token, current_user, redis)
    return {"status": "success", "msg": msg}

@router.post('/users/me/restore', status_code=status.HTTP_200_OK)
async def restore_me(
    service: UserServiceDep,
    session_service: SessionServiceDep,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user: dict = Depends(security.get_current_user),
    access_token: str | None = Depends(security.access_cookie_scheme),
):
    """Восстановление своего аккаунта в рамках 30-дневного грейс-периода."""
    await service.restore_me(current_user['id'], current_user['user_type'], pool)
    # Убираем deleted_at из Redis-сессии
    if access_token:
        await session_service.update_session_field(access_token, 'deleted_at', None)
    return {"status": "restored"}

@router.post('/users/{user_id}/restore', status_code=status.HTTP_200_OK)
async def restore_user(
    user_id: int,
    service: UserServiceDep,
    current_user: dict = Depends(security.get_current_user)
):
    """
    Восстановление пользователя. 
    Доступно только админу.
    """
    msg = await service.restore_user(user_id, current_user)
    return {"status": "success", "message": msg}
