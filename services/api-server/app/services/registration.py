"""
Регистрация по email с подтверждением через 6-значный код.

Поток (confirm-then-create — аккаунт создаётся только после подтверждения):
  1. POST /auth/register/request — пользователь присылает email, пароль и
     инвайт-код. Проверяем, что email свободен и инвайт валиден (НЕ гасим его).
     Argon2-хеш пароля + хеш кода кладём в Redis с TTL (15 минут). Сам код
     уходит письмом на указанный адрес — получение письма подтверждает владение
     почтой. Строки в БД на этом шаге ещё нет.
  2. POST /auth/register/confirm — пользователь вводит код. При совпадении в
     одной транзакции создаётся аккаунт (email + username=NULL), авто-профиль
     по типу инвайта и гасится инвайт-код.

Почему инвайт гасится только на шаге 2: код одноразовый. Спали мы его при
отправке письма — брошенная регистрация сожгла бы код впустую. Поэтому на шаге 1
инвайт только проверяется, а гасится атомарно с созданием пользователя
(`FOR UPDATE`), что заодно корректно разрешает гонку двух регистраций по одному
коду — второй получит «код уже использован».

Почему Redis, а не БД: данные эфемерные и одноразовые, TTL даёт автоистечение.
Тот же паттерн используется в смене почты ([[EmailChangeService]]).
"""

import asyncio
import json
import secrets

import asyncpg
from fastapi import HTTPException, status

from app.config import settings
from app.models import UserType
from app.models.activity import ActivityAction, ActivityEntity, ActivitySource
from app.models.invite_codes import InviteTargetType
from app.repositories.invite_codes import InviteCodeRepository
from app.repositories.users import UserRepository
from app.services import mail
from app.services.activity import record_user_activity
from app.utils import security
from app.utils.captcha import verify_captcha
from app.utils.code_throttle import bump_attempts, enforce_send_cooldown
from app.utils.logging import get_logger

logger = get_logger("services.registration")


class RegistrationService:
    REDIS_PREFIX = "pending_registration:"
    TTL_SECONDS = 15 * 60
    MAX_ATTEMPTS = 5

    def __init__(
        self,
        invite_repo: InviteCodeRepository,
        user_repo: UserRepository,
        redis,
    ) -> None:
        self.invite_repo = invite_repo
        self.user_repo = user_repo
        self.redis = redis

    def _key(self, email: str) -> str:
        return f"{self.REDIS_PREFIX}{email.lower()}"

    def _cooldown_key(self, email: str) -> str:
        return f"{self.REDIS_PREFIX}cooldown:{email.lower()}"

    def _attempts_key(self, email: str) -> str:
        # Отдельный ключ, а не поле в JSON: только так счётчик попыток
        # увеличивается атомарно (см. [[code_throttle]]).
        return f"{self.REDIS_PREFIX}attempts:{email.lower()}"

    async def request_registration(
        self, email: str, password: str, invite_code: str, cap_token: str | None = None
    ) -> int:
        """Шаг 1: проверки + код в Redis + письмо. Возвращает TTL в секундах.

        Аккаунт здесь не создаётся и инвайт-код не гасится.

        Капча проверяется только на первичном запросе. Повторная отправка кода
        (когда pending-запись для этого email уже есть в Redis — а появиться она
        могла только после успешной капчи) её не требует: иначе одноразовый
        токен капчи со скрытого шага 1 не дал бы переотправить код.
        """
        key = self._key(email)
        # SafeRedis не отдаёт exists — наличие pending-записи проверяем через get.
        is_resend = await self.redis.get(key) is not None
        if not is_resend:
            await verify_captcha(cap_token)

        if await self.user_repo.email_exists(email):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Эта почта уже используется другим аккаунтом",
            )

        # Только проверка инвайта (без гашения). Гонку с фактическим гашением
        # разрешает транзакция на шаге confirm.
        invite = await self.invite_repo.get_by_token(invite_code)
        if invite is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Инвайт-код не существует")
        if invite["is_used"]:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Инвайт-код уже был использован")

        # Антиспам по адресу получателя. Занимаем слот после проверок инвайта и
        # занятости почты (иначе опечатка в инвайт-коде запирала бы человека на
        # минуту), но до Argon2 и письма — это две самые дорогие операции шага,
        # и обе выполняются на адрес, который заказчик может не контролировать.
        # IP-лимита тут мало: он в памяти процесса и снимается сменой IP.
        await enforce_send_cooldown(
            self.redis,
            self._cooldown_key(email),
            settings.EMAIL_CODE_RESEND_COOLDOWN_SECONDS,
            detail="Код уже отправлен. Повторная отправка будет доступна позже",
        )

        code = f"{secrets.randbelow(1_000_000):06d}"
        password_hash = await security.hash_password_async(password)
        payload = {
            "email": email,
            "password_hash": password_hash,
            "invite_code": invite_code,
            "code_hash": security.hash_token(code),
        }
        await self.redis.set(key, json.dumps(payload), ex=self.TTL_SECONDS)
        # Новый код — новый лимит попыток; старый счётчик мог пережить
        # предыдущий запрос (у него собственный TTL).
        await self.redis.delete(self._attempts_key(email))

        # В дев-режиме печатаем код в консоль — чтобы тестировать flow без
        # работающего SMTP. В проде код уходит только письмом.
        if settings.is_dev:
            logger.info(f"[DEV] Код подтверждения регистрации для {email}: {code}")

        # fire-and-forget, чтобы не блокировать ответ ожиданием SMTP
        asyncio.create_task(mail.send_email_confirm(email, code, self.TTL_SECONDS // 60))

        logger.info(f"Registration requested | email={email}")
        return self.TTL_SECONDS

    async def confirm_registration(
        self, email: str, code: str
    ) -> tuple[int, str | None, str, str | None]:
        """Шаг 2: сверка кода и создание аккаунта.

        Возвращает (user_id, username, user_type, role). username = None.
        """
        key = self._key(email)
        raw = await self.redis.get(key)
        if not raw:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Запрос на регистрацию не найден или истёк",
            )

        data = json.loads(raw)

        # Попытку засчитываем ДО сверки кода и атомарно — так пачка
        # параллельных запросов тратит N попыток, а не одну.
        attempts_key = self._attempts_key(email)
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

        user_id, user_type, role = await self._create_account(
            data["email"], data["password_hash"], data["invite_code"]
        )

        await self.redis.delete(key, attempts_key)

        logger.info(f"User registered via email | user_id={user_id}, user_type={user_type}")
        await record_user_activity(
            self.invite_repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.REGISTERED,
            entity_type=ActivityEntity.ACCOUNT,
            entity_id=user_id,
            source=ActivitySource.EMAIL,
            metadata={"user_type": user_type, "role": role},
        )
        return user_id, None, user_type, role

    async def _create_account(
        self, email: str, password_hash: str, invite_code: str
    ) -> tuple[int, str, str | None]:
        """Создаёт пользователя (email, username=NULL), авто-профиль и гасит инвайт.

        Всё в одной транзакции — по образцу [[InviteCodeService]].register_with_invite,
        но логином служит email, а отдельное имя пользователя не задаётся.
        """
        pool = self.invite_repo.pool

        async with pool.acquire() as conn:
            async with conn.transaction():
                code_row = await conn.fetchrow(
                    """SELECT id, target_type, role, company_name, is_used, used_at
                       FROM mydb.invite_codes WHERE token = $1 FOR UPDATE""",
                    invite_code,
                )
                if code_row is None:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Инвайт-код не существует")
                if code_row["is_used"]:
                    logger.warning(
                        f"Attempt to reuse invite code | code_id={code_row['id']}, "
                        f"used_at={code_row['used_at']}"
                    )
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Инвайт-код уже был использован",
                    )

                target_type = code_row["target_type"]
                user_type = (
                    UserType.SPECIALIST if target_type == InviteTargetType.SPECIALIST
                    else UserType.COMPANY
                )

                try:
                    user_id = await conn.fetchval(
                        """INSERT INTO mydb.users (username, email, password_hash, user_type, invited_by)
                           VALUES (NULL, $1, $2, $3, $4) RETURNING id""",
                        email, password_hash, user_type, code_row["company_name"],
                    )
                except asyncpg.UniqueViolationError:
                    # email мог быть занят между шагами request и confirm
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="Эта почта уже используется другим аккаунтом",
                    )
                except Exception as e:
                    logger.error(f"Database error in registration confirm: {e}")
                    raise HTTPException(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        detail="Ошибка базы данных при создании пользователя",
                    )

                if target_type == InviteTargetType.SPECIALIST:
                    await conn.execute(
                        """INSERT INTO mydb.specialists (user_id, role, full_name, is_published)
                           VALUES ($1, $2, '', false)""",
                        user_id, code_row["role"],
                    )
                else:
                    await conn.execute(
                        """INSERT INTO mydb.companies (user_id, name, is_published)
                           VALUES ($1, '', false)""",
                        user_id,
                    )

                await conn.execute(
                    "UPDATE mydb.invite_codes SET is_used = true, used_at = NOW(), "
                    "used_by_user_id = $2 WHERE token = $1",
                    invite_code, user_id,
                )

        return user_id, user_type.value, code_row["role"]
