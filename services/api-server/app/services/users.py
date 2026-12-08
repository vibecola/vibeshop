from datetime import UTC, datetime, timedelta

import asyncpg
from fastapi import HTTPException, status

from app.config import settings
from app.exceptions import DatabaseError, UserExists, UserNotFound, UserPurged
from app.models import UserLogin, UserRegister, UserType
from app.models.activity import (
    ActivityAction,
    ActivityActorKind,
    ActivityEntity,
    ActivitySource,
)
from app.repositories.orders import OrdersRepository
from app.repositories.users import UserRepository
from app.services.account_content import retire_account_content, return_account_content
from app.services.activity import record_user_activity
from app.typesense import sync as ts_sync
from app.utils import security
from app.utils.logging import get_logger
from app.utils.token_compare import tokens_match

logger = get_logger("services.users")


def _grace_expired(deleted_at: datetime | None) -> bool:
    """Истёк ли грейс восстановления у мягко удалённого аккаунта."""
    if deleted_at is None:
        return False
    if deleted_at.tzinfo is None:
        deleted_at = deleted_at.replace(tzinfo=UTC)
    grace = timedelta(days=settings.ACCOUNT_DELETE_GRACE_DAYS)
    return datetime.now(UTC) - deleted_at > grace


class UserService:
    def __init__(self, user_repo: UserRepository):
        self.user_repo = user_repo

    async def authenticate_user(
        self,
        user_input: UserLogin,
        ip: str | None,
        user_agent: str | None,
        session_service,
    ) -> tuple[str, str]:
        """Проверяет логин/пароль, создаёт сессию. Возвращает (access_token, refresh_token)."""
        db_user = await self.user_repo.get_by_username_or_email(user_input.username)
        if not db_user or not await security.verify_password_async(user_input.password, db_user['password_hash']):
            logger.warning(f"Failed login attempt | username: {user_input.username}")
            # Введённый логин в журнал не попадает: перечислить по нему чужие
            # адреса было бы ровно тем, от чего единообразный ответ 401 и
            # защищает. Остаются факт, адрес и — если логин существует — чей
            # аккаунт пытались открыть.
            await record_user_activity(
                self.user_repo.pool,
                actor_user_id=db_user["id"] if db_user else None,
                actor_kind=None if db_user else ActivityActorKind.ANONYMOUS,
                action=ActivityAction.LOGIN_FAILED,
                entity_type=ActivityEntity.ACCOUNT,
                entity_id=db_user["id"] if db_user else None,
                source=ActivitySource.WEB,
                metadata={"account_exists": bool(db_user)},
                ip=ip,
                user_agent=user_agent,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Неверный логин или пароль"
            )

        # Грейс истёк — аккаунта больше нет, даже если фоновая зачистка до строки
        # ещё не дошла (она ходит раз в сутки). Иначе между истечением срока и
        # ближайшим проходом джоба человек снова попадал бы на «Аккаунт
        # отключён» с кнопкой восстановления, которая отвечает 410.
        if _grace_expired(db_user.get('deleted_at')):
            logger.info(f"Login refused for purged account | id: {db_user['id']}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Аккаунт удалён"
            )

        if security.ph.check_needs_rehash(db_user['password_hash']):
            new_hash = await security.hash_password_async(user_input.password)
            await self.user_repo.update_password(db_user['id'], new_hash)
            logger.info(f"Password rehashed | id: {db_user['id']}")

        logger.info(f"User logged in | id: {db_user['id']}, username: {user_input.username}")
        tokens = await session_service.create_session_pair(
            user=dict(db_user),
            ip=ip,
            user_agent=user_agent,
        )
        await record_user_activity(
            self.user_repo.pool,
            actor_user_id=db_user["id"],
            action=ActivityAction.LOGGED_IN,
            entity_type=ActivityEntity.ACCOUNT,
            entity_id=db_user["id"],
            company_id=db_user.get("company_id"),
            source=ActivitySource.WEB,
            ip=ip,
            user_agent=user_agent,
        )
        return tokens

    async def register_user(self, user: UserRegister) -> tuple[int, str, str]:
        """
        Регистрирует нового пользователя.
        Возвращает (user_id, username, user_type).
        """
        if not tokens_match(user.token, settings.ADMIN_TOKEN):
            logger.warning(f"Failed registration attempt with invalid token | username: {user.username}")
            raise HTTPException(status_code=401, detail="Неверный токен администратора")
        
        hashed_password = await security.hash_password_async(user.password)
        try:
            user_id = await self.user_repo.create(
                user.username, 
                hashed_password, 
                user.user_type
            )
            await record_user_activity(
                self.user_repo.pool,
                actor_user_id=user_id,
                action=ActivityAction.REGISTERED,
                entity_type=ActivityEntity.ACCOUNT,
                entity_id=user_id,
                source=ActivitySource.WEB,
            )
            return user_id, user.username, user.user_type
        except UserExists as e:
            raise HTTPException(status_code=409, detail=str(e))
        except DatabaseError as e:
            raise HTTPException(status_code=500, detail=str(e))

    async def get_user_by_id(self, user_id: int, current_user: dict) -> dict:
        """
        Получает пользователя по ID с проверкой прав.
        """
        if current_user['user_type'] != UserType.ADMIN and current_user['id'] != user_id:
             raise HTTPException(status_code=403, detail="Нет прав")
        
        try:
            user = await self.user_repo.get_by_id(user_id)
            return dict(user)
        except UserNotFound as e:
            raise HTTPException(status_code=404, detail=str(e))

    async def change_password(self, user_id: int, old_password: str, new_password: str) -> str:
        """
        Меняет пароль пользователя.
        """
        try:
            db_user = await self.user_repo.get_by_id(user_id)
        except UserNotFound as e:
            raise HTTPException(status_code=404, detail=str(e))

        if not await security.verify_password_async(old_password, db_user['password_hash']):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Неверный старый пароль"
            )
        
        new_hash = await security.hash_password_async(new_password)
        await self.user_repo.update_password(user_id, new_hash)
        await record_user_activity(
            self.user_repo.pool,
            actor_user_id=user_id,
            action=ActivityAction.PASSWORD_CHANGED,
            entity_type=ActivityEntity.ACCOUNT,
            entity_id=user_id,
        )
        return "Пароль успешно обновлен"

    async def delete_user(self, user_id: int, current_user: dict) -> str:
        """
        Удаляет пользователя (soft delete).
        Проверяет права (если админ удаляет другого юзера).
        """
        security.check_admin(current_user, "удалять пользователей")
            
        try:
            target_user = await self.user_repo.get_by_id(user_id)
        except UserNotFound as e:
            raise HTTPException(status_code=404, detail=str(e))
        
        if target_user['user_type'] == UserType.ADMIN:
            raise HTTPException(status_code=403, detail="Нельзя удалить администратора")
            
        try:
            await self.user_repo.delete(user_id)
        except UserNotFound as e:
            raise HTTPException(status_code=404, detail=str(e))
        
        logger.info(f"User deleted by admin | target_id: {user_id}, admin_id: {current_user['id']}")
        await record_user_activity(
            self.user_repo.pool,
            actor_user_id=current_user["id"],
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.USER,
            entity_id=user_id,
            metadata={"user_type": target_user["user_type"]},
        )
        return "Пользователь удален"

    async def delete_user_hard(
        self, user_id: int, admin_token: str, current_user: dict, redis=None
    ) -> str:
        """
        Hard delete пользователя.
        """
        security.check_admin(current_user, "удалять пользователей")

        if not tokens_match(admin_token, settings.ADMIN_TOKEN):
            raise HTTPException(status_code=403, detail="Неверный токен администратора")

        try:
            target_user = await self.user_repo.get_by_id(user_id)
        except UserNotFound as e:
            raise HTTPException(status_code=404, detail=str(e))

        if target_user['user_type'] == UserType.ADMIN:
            raise HTTPException(status_code=403, detail="Нельзя удалить администратора")

        # Тем же путём, что и фоновая зачистка по истечении грейса: голый DELETE
        # на компании падал бы FK-нарушением (companies_user_id_fkey RESTRICT) и
        # отвечал 500. Профиль гасится, сессии отзываются, строка удаляется, а
        # если её держат заказы — обезличивается.
        from app.services.account_purge import AccountPurgeService
        purge = AccountPurgeService(self.user_repo.pool, redis)
        outcome = await purge.purge_account(
            user_id=user_id,
            company_id=await self.user_repo.pool.fetchval(
                "SELECT id FROM mydb.companies WHERE user_id = $1", user_id
            ),
            specialist_id=await self.user_repo.pool.fetchval(
                "SELECT id FROM mydb.specialists WHERE user_id = $1", user_id
            ),
        )

        logger.info(f"User HARD deleted by admin | target_id: {user_id}, admin_id: {current_user['id']}")
        # Строки в mydb больше нет, и восстановить её из API нечем — журнал
        # остаётся единственным следом того, что аккаунт вообще существовал.
        await record_user_activity(
            self.user_repo.pool,
            actor_user_id=current_user["id"],
            action=ActivityAction.PURGED,
            entity_type=ActivityEntity.USER,
            entity_id=user_id,
            metadata={
                "user_type": target_user["user_type"],
                "email": target_user.get("email"),
            },
        )
        if outcome == "anonymized":
            return "Аккаунт обезличен: строку держат заказы, вход невозможен"
        return "Пользователь полностью удален"

    async def restore_user(self, user_id: int, current_user: dict) -> str:
        """
        Восстановление пользователя администратором.

        Возвращает ровно то же, что и кнопка на экране «Аккаунт отключён»:
        контент, файлы и выдачу. Иначе админское восстановление оставляло бы
        аккаунт наполовину живым — войти можно, а каталога нет.
        """
        security.check_admin(current_user, "восстанавливать пользователей")

        # Метку времени надо снять ДО восстановления: она и есть ключ, которым
        # помечен контент этого удаления.
        deleted_at = await self.user_repo.get_deleted_at(user_id)

        try:
            user = await self.user_repo.get_by_id(user_id)
            await self.user_repo.restore(user_id)
        except UserNotFound as e:
            raise HTTPException(status_code=404, detail=str(e))
        except UserPurged as e:
            raise HTTPException(status_code=410, detail=str(e))

        if deleted_at is not None:
            pool = self.user_repo.pool
            company_id, specialist_id = await self._profile_ids(
                pool, user_id, user["user_type"]
            )
            ts_sync.schedule(
                return_account_content(
                    pool,
                    user_id=user_id,
                    company_id=company_id,
                    specialist_id=specialist_id,
                    deleted_at=deleted_at,
                ),
                name=f"account-return-{user_id}",
            )

        await record_user_activity(
            self.user_repo.pool,
            actor_user_id=current_user["id"],
            action=ActivityAction.RESTORED,
            entity_type=ActivityEntity.USER,
            entity_id=user_id,
        )
        return "Пользователь восстановлен"

    async def delete_me(self, user_id: int, user_type: str, pool: asyncpg.Pool) -> datetime:
        """
        Soft-delete своего аккаунта + каскадное удаление из Typesense.
        Возвращает deleted_at.
        """
        if user_type == UserType.ADMIN:
            raise HTTPException(status_code=403, detail="Администраторы не могут удалить свой аккаунт")

        deleted_at = await self._retire_account(pool, user_id, user_type)
        logger.info(f"Account self-deleted | user_id={user_id}, type={user_type}")
        await record_user_activity(
            pool,
            actor_user_id=user_id,
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.ACCOUNT,
            entity_id=user_id,
            metadata={"user_type": user_type, "grace_days": 30},
        )
        return deleted_at

    async def company_active_orders(self, company_id: int, current_user: dict) -> int:
        """Сколько заказов отменит удаление аккаунта компании (для окна админки)."""
        security.check_admin(current_user, "удалять аккаунты компаний")
        return await OrdersRepository(self.user_repo.pool).count_company_active_orders(company_id)

    async def delete_company_account(self, company_id: int, current_user: dict) -> datetime:
        """Удаление аккаунта компании администратором — ровно то же, что делает
        сама компания на /account: 30 дней на возврат, снятие с выдачи, файлы,
        отмена незавершённых заказов. Вернуть — `restore_user` или сама компания
        на экране «Аккаунт отключён».
        """
        security.check_admin(current_user, "удалять аккаунты компаний")
        pool = self.user_repo.pool
        user_id = await pool.fetchval(
            "SELECT user_id FROM mydb.companies WHERE id = $1", company_id
        )
        if user_id is None:
            raise HTTPException(status_code=404, detail="Компания не найдена")
        if await self.user_repo.get_deleted_at(user_id) is not None:
            raise HTTPException(status_code=409, detail="Аккаунт компании уже удалён")

        deleted_at = await self._retire_account(pool, user_id, UserType.COMPANY)
        logger.info(
            f"Company account deleted by admin | company_id={company_id}, "
            f"user_id={user_id}, admin_id={current_user['id']}"
        )
        await record_user_activity(
            pool,
            actor_user_id=current_user["id"],
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.USER,
            entity_id=user_id,
            company_id=company_id,
            metadata={"user_type": UserType.COMPANY, "grace_days": 30},
        )
        return deleted_at

    async def delete_specialist_account(
        self, specialist_id: int, current_user: dict
    ) -> datetime | None:
        """Удаление аккаунта специалиста администратором — тот же путь, что у
        компании и у самого специалиста на /account: отметка на пользователе,
        30 дней на возврат, потом зачистка.

        Раньше админ помечал удалённой только карточку (`specialists.deleted_at`),
        а пользователь оставался живым: вход проходил, карточка не находилась,
        и кабинет уводил человека в мастер настройки, который нельзя закончить.
        Ни экрана «Аккаунт отключён», ни отсчёта грейса, ни зачистки у такого
        аккаунта не было — она отбирает по `users.deleted_at`.

        Возвращает `None`, когда за карточкой нет пользователя (админ завёл её
        сам): удалять там нечего, кроме самой карточки, и это делает вызывающий.
        """
        security.check_admin(current_user, "удалять аккаунты специалистов")
        pool = self.user_repo.pool
        row = await pool.fetchrow(
            "SELECT user_id FROM mydb.specialists WHERE id = $1 AND deleted_at IS NULL",
            specialist_id,
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Специалист не найден")
        user_id = row["user_id"]
        if user_id is None:
            return None
        if await self.user_repo.get_deleted_at(user_id) is not None:
            raise HTTPException(status_code=409, detail="Аккаунт специалиста уже удалён")

        deleted_at = await self._retire_account(pool, user_id, UserType.SPECIALIST)
        logger.info(
            f"Specialist account deleted by admin | specialist_id={specialist_id}, "
            f"user_id={user_id}, admin_id={current_user['id']}"
        )
        await record_user_activity(
            pool,
            actor_user_id=current_user["id"],
            action=ActivityAction.DELETED,
            entity_type=ActivityEntity.USER,
            entity_id=user_id,
            specialist_id=specialist_id,
            metadata={"user_type": UserType.SPECIALIST, "grace_days": 30},
        )
        return deleted_at

    async def _retire_account(self, pool: asyncpg.Pool, user_id: int, user_type: str) -> datetime:
        """Общая часть удаления аккаунта: отметка, отмена заказов, снятие контента."""
        try:
            await self.user_repo.soft_delete(user_id)
        except UserNotFound:
            raise HTTPException(status_code=404, detail="Пользователь не найден")

        deleted_at = await self.user_repo.get_deleted_at(user_id)
        company_id, specialist_id = await self._profile_ids(pool, user_id, user_type)

        # Заказы отменяются сразу, а не фоном: окно удаления обещает это до
        # нажатия, и ответ на DELETE не должен приходить раньше, чем обещание
        # исполнено. Восстановление аккаунта отмену не возвращает. Автор отмены
        # в истории — сама компания, даже когда удалял админ: заказ у
        # покупателя отменён продавцом, а не площадкой.
        if company_id is not None:
            cancelled = await OrdersRepository(pool).cancel_company_active_orders(
                company_id=company_id, user_id=user_id
            )
            if cancelled:
                logger.info(f"Account deleted: cancelled {cancelled} orders | company_id={company_id}")

        # Одной фоновой задачей, а не пятью: порядок внутри неё существенный
        # (выдача → сущности → файлы), а параллельные задачи его не держат.
        ts_sync.schedule(
            retire_account_content(
                pool,
                user_id=user_id,
                company_id=company_id,
                specialist_id=specialist_id,
                deleted_at=deleted_at,
            ),
            name=f"account-retire-{user_id}",
        )
        return deleted_at

    async def restore_me(self, user_id: int, user_type: str, pool: asyncpg.Pool) -> None:
        """
        Восстановление своего аккаунта в рамках 30-дневного грейс-периода.
        """
        if user_type == UserType.ADMIN:
            raise HTTPException(status_code=403, detail="Администраторы не могут использовать этот эндпоинт")

        deleted_at = await self.user_repo.get_deleted_at(user_id)
        if not deleted_at:
            raise HTTPException(status_code=400, detail="Аккаунт не удалён")

        if _grace_expired(deleted_at):
            raise HTTPException(status_code=410, detail="Срок восстановления истёк")

        try:
            await self.user_repo.restore(user_id)
        except UserNotFound:
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        except UserPurged as e:
            raise HTTPException(status_code=410, detail=str(e))

        company_id, specialist_id = await self._profile_ids(pool, user_id, user_type)

        # Порядок обратный удалению: сначала файлы и строки, потом выдача.
        # Ресинк, запущенный раньше снятия `deleted_at` с товаров, не нашёл бы
        # их и оставил компанию с пустым каталогом до следующей правки.
        ts_sync.schedule(
            return_account_content(
                pool,
                user_id=user_id,
                company_id=company_id,
                specialist_id=specialist_id,
                deleted_at=deleted_at,
            ),
            name=f"account-return-{user_id}",
        )

        logger.info(f"Account self-restored | user_id={user_id}, type={user_type}")
        await record_user_activity(
            pool,
            actor_user_id=user_id,
            action=ActivityAction.RESTORED,
            entity_type=ActivityEntity.ACCOUNT,
            entity_id=user_id,
            metadata={"user_type": user_type},
        )

    @staticmethod
    async def _profile_ids(
        pool: asyncpg.Pool, user_id: int, user_type: str
    ) -> tuple[int | None, int | None]:
        """id компании и специалиста аккаунта — что из них есть, то и есть."""
        company_id = specialist_id = None
        if user_type == UserType.COMPANY:
            company_id = await pool.fetchval(
                "SELECT id FROM mydb.companies WHERE user_id = $1", user_id
            )
        elif user_type == UserType.SPECIALIST:
            specialist_id = await pool.fetchval(
                "SELECT id FROM mydb.specialists WHERE user_id = $1", user_id
            )
        return company_id, specialist_id
