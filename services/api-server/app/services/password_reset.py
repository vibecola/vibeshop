import asyncio
import time
from datetime import UTC, datetime

from fastapi import HTTPException, status

from app.config import settings
from app.exceptions import UserNotFound
from app.models.activity import ActivityAction, ActivityActorKind, ActivityEntity, ActivitySource
from app.repositories.password_reset import PasswordResetRepository
from app.repositories.users import UserRepository
from app.services import mail
from app.services.activity import record_user_activity
from app.utils import security
from app.utils.captcha import verify_captcha
from app.utils.code_throttle import claim_send_slot
from app.utils.logging import get_logger

logger = get_logger("services.password_reset")

RESET_COOLDOWN_PREFIX = "password_reset:cooldown:"


class PasswordResetService:
    def __init__(
        self,
        reset_repo: PasswordResetRepository,
        user_repo: UserRepository,
        redis=None,
    ):
        self.reset_repo = reset_repo
        self.user_repo = user_repo
        # Нужен только публичному request_reset; админский сценарий выдачи
        # токена писем не шлёт и обходится без Redis.
        self.redis = redis

    async def create_reset_token(
        self, user_id: int, current_user: dict, force_regenerate: bool = False
    ) -> dict:
        """
        Администратор создаёт токен для сброса пароля пользователя.
        Проверяет, что пользователь существует.
        """
        security.check_admin(current_user, "создавать токены сброса пароля")

        try:
            await self.user_repo.get_by_id(user_id)
        except UserNotFound as e:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

        if force_regenerate:
            await self.reset_repo.delete_pending_tokens_for_user(user_id)
            logger.info(
                f"Password reset token force-deleted | user_id={user_id} admin_id={current_user['id']}"
            )
        else:
            existing = await self.reset_repo.get_pending_token_for_user(user_id)
            if existing:
                logger.info(
                    f"Password reset token reused (pending exists) | user_id={user_id} admin_id={current_user['id']}"
                )
                return existing

        row = await self.reset_repo.create_token(user_id)
        logger.info(
            f"Password reset token created | user_id={user_id} admin_id={current_user['id']}"
        )
        # Токен в журнал не попадает: это действующий ключ к чужому аккаунту, и
        # журнал читают те же админы, а не только тот, кто его выдал.
        await record_user_activity(
            self.user_repo.pool,
            actor_user_id=current_user["id"],
            action=ActivityAction.PASSWORD_RESET_REQUESTED,
            entity_type=ActivityEntity.USER,
            entity_id=user_id,
            metadata={"reset_token_issued": True, "force_regenerate": force_regenerate},
        )
        return row

    async def request_reset(self, email: str, cap_token: str | None = None) -> None:
        """Публичный запрос ссылки восстановления пароля по email.

        Проверяет капчу, ищет пользователя по почте и, если он найден,
        создаёт токен сброса и отправляет письмо со ссылкой.

        Ответ всегда одинаковый (метод ничего не возвращает и не бросает
        ошибок про существование адреса) — чтобы по реакции эндпоинта нельзя
        было перебором узнать, какие email зарегистрированы (защита от
        enumeration). Реальная отправка письма — fire-and-forget.

        Одинакового кода ответа мало: ветки делают разный объём работы, и по
        времени ответа адрес всё равно опознаётся. Поэтому вся работа после
        капчи растягивается до PASSWORD_RESET_MIN_DURATION_SECONDS. Капча
        вынесена за пол сознательно — это сетевой вызов, одинаковый в обеих
        ветках, и её собственный разброс больше измеряемой разницы.
        """
        await verify_captcha(cap_token)

        started = time.perf_counter()
        try:
            await self._request_reset_inner(email)
        finally:
            # finally, а не хвост метода: ранние return (занятый слот, неизвестный
            # адрес) — как раз те ветки, ради которых пол и нужен.
            elapsed = time.perf_counter() - started
            remaining_floor = settings.PASSWORD_RESET_MIN_DURATION_SECONDS - elapsed
            if remaining_floor > 0:
                await asyncio.sleep(remaining_floor)

    async def _request_reset_inner(self, email: str) -> None:
        """Собственно поиск пользователя и отправка письма, без капчи и пола."""

        # Антиспам по адресу получателя: без него ручка шлёт новое письмо на
        # каждый запрос (токен-то переиспользуется, а письмо нет), то есть
        # заваливает чужой ящик. Слот занимаем ДО поиска пользователя и при
        # занятом выходим молча, а не через 429: иначе разница в ответе для
        # существующего и несуществующего адреса вернула бы enumeration,
        # ради защиты от которого ручка и молчит.
        if self.redis is not None:
            remaining = await claim_send_slot(
                self.redis,
                f"{RESET_COOLDOWN_PREFIX}{email.strip().lower()}",
                settings.EMAIL_CODE_RESEND_COOLDOWN_SECONDS,
            )
            if remaining:
                logger.info(f"Password reset throttled | email={email} retry_after={remaining}")
                return

        user = await self.user_repo.get_by_username_or_email(email)
        # Нет такого пользователя, у аккаунта нет почты или он удалён —
        # тихо выходим, наружу разницы не видно.
        if not user or not user.get("email") or user.get("deleted_at") is not None:
            logger.info(f"Password reset requested for unknown/ineligible email | email={email}")
            return

        # Переиспользуем активный токен, если он уже есть, иначе создаём новый —
        # чтобы повторные запросы не плодили токены.
        existing = await self.reset_repo.get_pending_token_for_user(user["id"])
        row = existing or await self.reset_repo.create_token(user["id"])

        reset_url = f"{settings.SITE_URL}/recover-password/{row['token']}"
        asyncio.create_task(mail.send_password_reset(user["email"], reset_url))

        # Запросить ссылку может кто угодно, кто знает адрес, поэтому актор
        # анонимный, а объект — аккаунт, на который её выслали. Лишняя запись в
        # базу есть только в этой ветке, но время ответа выравнивает пол в
        # request_reset. Неизвестный адрес не пишется: привязать его не к чему.
        await record_user_activity(
            self.user_repo.pool,
            actor_user_id=None,
            actor_kind=ActivityActorKind.ANONYMOUS,
            action=ActivityAction.PASSWORD_RESET_REQUESTED,
            entity_type=ActivityEntity.ACCOUNT,
            entity_id=user["id"],
            source=ActivitySource.WEB,
        )
        logger.info(f"Password reset link sent | user_id={user['id']}")

    async def reset_password(
        self,
        token_str: str,
        new_password: str,
        confirm_new_password: str,
    ) -> None:
        """
        Пользователь сбрасывает пароль через UUID-токен.
        """
        if new_password != confirm_new_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Новые пароли не совпадают",
            )

        try:
            row = await self.reset_repo.get_by_token(token_str)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Неверный формат токена",
            )

        if row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Токен не найден",
            )

        if row["is_used"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Токен уже был использован",
            )

        expires_at = row["expires_at"]
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if datetime.now(UTC) > expires_at:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Срок действия токена истёк",
            )

        new_hash = await security.hash_password_async(new_password)
        await self.user_repo.update_password(row["user_id"], new_hash)
        await self.reset_repo.mark_used(row["id"])

        # Сессии здесь нет, но пароль задал владелец ссылки — он и актор.
        await record_user_activity(
            self.user_repo.pool,
            actor_user_id=row["user_id"],
            action=ActivityAction.PASSWORD_CHANGED,
            entity_type=ActivityEntity.ACCOUNT,
            entity_id=row["user_id"],
            source=ActivitySource.WEB,
            metadata={"via": "reset_link"},
        )
        logger.info(f"Password reset via token | user_id={row['user_id']}")
