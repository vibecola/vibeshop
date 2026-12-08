"""
Сервис смены почты пользователя через 6-значный код подтверждения.

Поток:
  1. POST /users/me/email/request — владелец аккаунта присылает новый адрес.
     Генерируется 6-значный код, его SHA-256-хеш + новый адрес кладутся в Redis
     с TTL (15 минут). Сам код уходит письмом на НОВЫЙ адрес — получение письма
     подтверждает владение этой почтой.
  2. POST /users/me/email/confirm — пользователь вводит код. При совпадении
     адрес обновляется в БД, запись в Redis удаляется, поле в Redis-сессии
     актуализируется.

Третий вход в тот же вопрос — `set_by_admin`: администратор привязывает адрес
из админки сразу, без кода и письма. Метод лежит здесь, а не в своём сервисе,
ради проверки занятости адреса: двумя копиями она разъехалась бы, и один и тот
же адрес оказался бы свободен на одном экране и занят на другом.

Почему Redis, а не БД: код эфемерный и одноразовый. TTL даёт автоистечение без
cron-очистки и не засоряет таблицы. Так же в проекте уже хранятся access-токены
и nonce мобильной подписи. На один аккаунт держим только один активный запрос —
повторный вызов перезаписывает ключ.
"""

import asyncio
import json
import secrets

from fastapi import HTTPException, status

from app.config import settings
from app.exceptions import UserExists, UserNotFound
from app.models.activity import ActivityAction, ActivityEntity
from app.repositories.users import UserRepository
from app.services import mail
from app.services.activity import record_user_activity
from app.utils import security
from app.utils.code_throttle import bump_attempts, enforce_send_cooldown
from app.utils.logging import get_logger

logger = get_logger("services.email_change")


class EmailChangeService:
    REDIS_PREFIX = "email_change:"
    TTL_SECONDS = 15 * 60
    MAX_ATTEMPTS = 5

    def __init__(self, user_repo: UserRepository, redis) -> None:
        self.user_repo = user_repo
        self.redis = redis

    def _key(self, user_id: int) -> str:
        return f"{self.REDIS_PREFIX}{user_id}"

    def _cooldown_key(self, new_email: str) -> str:
        # По адресу получателя, а не по user_id: спам-цель — чужой ящик, и
        # перебирать адреса из одной сессии не должно быть дешевле.
        return f"{self.REDIS_PREFIX}cooldown:{new_email.strip().lower()}"

    def _attempts_key(self, user_id: int) -> str:
        # Отдельный ключ, а не поле в JSON: только так счётчик попыток
        # увеличивается атомарно (см. [[code_throttle]]).
        return f"{self.REDIS_PREFIX}attempts:{user_id}"

    async def request_change(
        self, user_id: int, new_email: str, password: str | None = None
    ) -> int:
        """Создаёт запрос на привязку/смену почты и отправляет код.

        Если у пользователя ещё нет почты — это первичная верификация
        (приветственное письмо). Если почта уже есть — смена адреса
        (письмо с блоком «старый → новый»). Возвращает TTL в секундах.

        Смена уже привязанного адреса требует подтверждения текущим паролем —
        чтобы перехваченная сессия не могла увести аккаунт на чужую почту.
        Первичная привязка пароль не требует.
        """
        try:
            user = await self.user_repo.get_by_id(user_id)
        except UserNotFound:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Пользователь не найден")

        if user.get("email"):
            if not password:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Введите текущий пароль для смены почты",
                )
            if not await security.verify_password_async(password, user["password_hash"]):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Неверный пароль",
                )

        if user.get("email") and user["email"].lower() == new_email.lower():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Новая почта совпадает с текущей",
            )

        if await self.user_repo.email_exists(new_email, exclude_user_id=user_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Эта почта уже используется другим аккаунтом",
            )

        # Антиспам по адресу получателя — после всех проверок (чтобы отказ не
        # запирал пользователя на минуту), но до письма.
        await enforce_send_cooldown(
            self.redis,
            self._cooldown_key(new_email),
            settings.EMAIL_CODE_RESEND_COOLDOWN_SECONDS,
            detail="Код уже отправлен. Повторная отправка будет доступна позже",
        )

        code = f"{secrets.randbelow(1_000_000):06d}"
        payload = {
            "new_email": new_email,
            "code_hash": security.hash_token(code),
        }
        await self.redis.set(self._key(user_id), json.dumps(payload), ex=self.TTL_SECONDS)
        # Новый код — новый лимит попыток; старый счётчик мог пережить
        # предыдущий запрос (у него собственный TTL).
        await self.redis.delete(self._attempts_key(user_id))

        # Текст письма зависит от сценария: первичная верификация (почты ещё
        # не было) vs смена существующего адреса (блок «старый → новый» +
        # предупреждение о безопасности). Эндпоинт один — режим определяется
        # наличием текущей почты.
        ttl_minutes = self.TTL_SECONDS // 60
        current_email = user.get("email")
        if current_email:
            send_coro = mail.send_email_change_code(
                new_email,
                code,
                ttl_minutes,
                current_email=current_email,
                new_email=new_email,
            )
            mode = "change"
        else:
            send_coro = mail.send_email_confirm(new_email, code, ttl_minutes)
            mode = "verify"

        # fire-and-forget, чтобы не блокировать ответ ожиданием SMTP
        asyncio.create_task(send_coro)

        logger.info(f"Email {mode} requested | user_id={user_id}")
        return self.TTL_SECONDS

    async def set_by_admin(self, user_id: int, new_email: str, admin_user: dict) -> str:
        """Администратор привязывает почту к аккаунту. Возвращает адрес.

        Ни кода, ни письма: подтверждать владение ящиком нечем и незачем, админ
        и так распоряжается этим аккаунтом (он же выдаёт ему ссылку смены
        пароля). Требовать код, уходящий на чужой ящик, значило бы запереть
        привязку за письмом, которого админ не увидит.

        Метод живёт рядом с `request_change`, а не в отдельном сервисе, ровно
        ради проверки занятости: двумя копиями она разъехалась бы и дала разный
        ответ на один вопрос «свободен ли адрес», а заметить это было бы нечем.

        Чужую открытую сессию метод не трогает: access-токена того человека у
        админа нет. Поле подхватится ближайшим refresh — так же, как это
        происходит с соседними вкладками при обычной смене почты.
        """
        security.check_admin(admin_user, "привязывать почту к аккаунтам")

        try:
            user = await self.user_repo.get_by_id(user_id)
        except UserNotFound:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Пользователь не найден"
            )

        # Удалённый аккаунт для админки не существует. Занять его адресом
        # значило бы держать почту занятой за учёткой, в которую уже не войти.
        if user.get("deleted_at") is not None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Пользователь не найден"
            )

        current = user.get("email")
        if current and current.lower() == new_email.lower():
            # Тот же адрес — не ошибка. Админ нажал «Сохранить», ничего не
            # изменив, и отказ здесь был бы сообщением о несуществующей беде.
            return current

        if await self.user_repo.email_exists(new_email, exclude_user_id=user_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Эта почта уже используется другим аккаунтом",
            )

        try:
            await self.user_repo.update_email(user_id, new_email)
        except UserExists as e:
            # Проверка выше не атомарна: адрес мог занять параллельный запрос.
            # Последнее слово за уникальным индексом.
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

        logger.info(
            f"Email bound by admin | user_id={user_id} admin_id={admin_user['id']} "
            f"mode={'change' if current else 'bind'}"
        )
        # Почта — это логин, и меняет её здесь не владелец ящика, а админ. Оба
        # адреса в событии: по новому аккаунт теперь находится, по старому его
        # искали до сих пор.
        await record_user_activity(
            self.user_repo.pool,
            actor_user_id=admin_user["id"],
            action=ActivityAction.EMAIL_CHANGED,
            entity_type=ActivityEntity.USER,
            entity_id=user_id,
            metadata={
                "mode": "change" if current else "bind",
                "changes": {"email": [current, new_email]},
            },
        )
        return new_email

    async def confirm_change(
        self,
        user_id: int,
        code: str,
        session_service=None,
        access_token: str | None = None,
    ) -> str:
        """Проверяет код и меняет почту. Возвращает новый адрес."""
        key = self._key(user_id)
        raw = await self.redis.get(key)
        if not raw:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Запрос на смену почты не найден или истёк",
            )

        data = json.loads(raw)

        # Попытку засчитываем ДО сверки кода и атомарно — так пачка
        # параллельных запросов тратит N попыток, а не одну.
        attempts_key = self._attempts_key(user_id)
        attempts = await bump_attempts(self.redis, attempts_key, ttl_seconds=self.TTL_SECONDS)
        if attempts > self.MAX_ATTEMPTS:
            # Лимит исчерпан — сжигаем запрос целиком, даже если код верный.
            await self.redis.delete(key, attempts_key)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Превышено число попыток. Запросите код заново",
            )

        if security.hash_token(code) != data["code_hash"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Неверный код подтверждения",
            )

        new_email = data["new_email"]
        try:
            await self.user_repo.update_email(user_id, new_email)
        except UserExists as e:
            await self.redis.delete(key, attempts_key)
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))

        await self.redis.delete(key, attempts_key)

        # Актуализируем почту в текущей Redis-сессии (как делается с deleted_at).
        # Другие сессии подхватят новое значение при ближайшем refresh.
        if session_service and access_token:
            await session_service.update_session_field(access_token, "email", new_email)

        logger.info(f"Email changed | user_id={user_id}")
        await record_user_activity(
            self.user_repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.EMAIL_CHANGED,
            entity_type=ActivityEntity.ACCOUNT,
            entity_id=user_id,
            metadata={"confirmed_by_code": True},
        )
        return new_email
