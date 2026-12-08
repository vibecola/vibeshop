import asyncpg
from asyncpg import Pool

from app.exceptions import DatabaseError, UserExists, UserNotFound, UserPurged
from app.models import UserType
from app.utils.logging import get_logger

logger = get_logger("repositories.users")

class UserRepository:
    def __init__(self, pool: Pool):
        self.pool = pool
        
    async def get_by_username(self, username: str) -> dict | None:
        """Получить пользователя по имени"""
        query = """
            SELECT u.id, u.username, u.password_hash, u.user_type, u.is_active,
                   u.email, u.deleted_at, c.id AS company_id
            FROM mydb.users u
            LEFT JOIN mydb.companies c ON c.user_id = u.id
            WHERE u.username = $1
        """
        return await self.pool.fetchrow(query, username)
        
    async def get_by_username_or_email(self, identifier: str) -> dict | None:
        """Получить пользователя по имени или email (email сравнивается без учёта регистра)"""
        query = """
            SELECT u.id, u.username, u.password_hash, u.user_type, u.is_active,
                   u.email, u.deleted_at, c.id AS company_id
            FROM mydb.users u
            LEFT JOIN mydb.companies c ON c.user_id = u.id
            WHERE u.username = $1 OR lower(u.email) = lower($1)
        """
        return await self.pool.fetchrow(query, identifier)

    async def get_by_id(self, user_id: int) -> dict:
        """Получить пользователя по ID"""
        query = """
            SELECT u.id, u.username, u.password_hash, u.user_type, u.is_active,
                   u.email, u.deleted_at, c.id AS company_id
            FROM mydb.users u
            LEFT JOIN mydb.companies c ON c.user_id = u.id
            WHERE u.id = $1
        """
        user = await self.pool.fetchrow(query, user_id)
        if not user:
            raise UserNotFound(f"Пользователь с id {user_id} не найден")
        return user

    async def create(self, username: str, password_hash: str, user_type: UserType) -> int:
        """Создать нового пользователя"""
        query = """
            INSERT INTO mydb.users (username, password_hash, user_type)
            VALUES ($1, $2, $3)
            RETURNING id
        """
        try:
            return await self.pool.fetchval(query, username, password_hash, user_type)
        except asyncpg.UniqueViolationError:
            raise UserExists(f"Пользователь с именем '{username}' уже существует")
        except Exception as e:
            logger.error(f"Database error in create_user: {e}")
            raise DatabaseError("Ошибка базы данных при создании пользователя")

    async def update_password(self, user_id: int, new_password_hash: str):
        """Обновить пароль пользователя"""
        query = "UPDATE mydb.users SET password_hash = $1 WHERE id = $2"
        await self.pool.execute(query, new_password_hash, user_id)

    async def update_email(self, user_id: int, new_email: str):
        """Обновить почту пользователя."""
        query = "UPDATE mydb.users SET email = $1 WHERE id = $2"
        try:
            await self.pool.execute(query, new_email, user_id)
        except asyncpg.UniqueViolationError:
            raise UserExists(f"Почта '{new_email}' уже используется")

    async def email_exists(self, email: str, exclude_user_id: int | None = None) -> bool:
        """Проверяет, занята ли почта другим (не удалённым) пользователем."""
        query = """
            SELECT 1 FROM mydb.users
            WHERE lower(email) = lower($1)
              AND deleted_at IS NULL
              AND ($2::int IS NULL OR id <> $2)
            LIMIT 1
        """
        return await self.pool.fetchval(query, email, exclude_user_id) is not None

    async def delete(self, user_id: int):
        """
        Soft delete пользователя (установка is_active = FALSE).
        Используется для админского удаления (обратная совместимость).
        """
        query = "UPDATE mydb.users SET is_active = FALSE WHERE id = $1 RETURNING id"
        res = await self.pool.fetchval(query, user_id)
        if not res:
             raise UserNotFound("Пользователь не найден")
        return res

    async def soft_delete(self, user_id: int) -> bool:
        """
        Полный soft delete через SQL-функцию (ставит deleted_at и is_active = false).
        """
        res = await self.pool.fetchval("SELECT mydb.soft_delete_user($1)", user_id)
        if not res:
            raise UserNotFound("Пользователь не найден")
        return res

    async def get_deleted_at(self, user_id: int):
        """Получить deleted_at пользователя."""
        return await self.pool.fetchval(
            "SELECT deleted_at FROM mydb.users WHERE id = $1", user_id
        )
        
    async def list_expired_deleted(self, grace_days: int) -> list[asyncpg.Record]:
        """Аккаунты кабинета с истёкшим грейсом, которые ещё не удалены окончательно.

        Профили берутся тем же запросом: после удаления строки пользователя
        связь с компанией/специалистом уже не восстановить (у специалиста FK
        ON DELETE SET NULL — он просто осиротеет), а фоновому джобу они нужны,
        чтобы снять объекты с витрины и из Typesense.
        """
        return await self.pool.fetch(
            """
            SELECT u.id,
                   u.user_type,
                   (SELECT c.id FROM mydb.companies c WHERE c.user_id = u.id) AS company_id,
                   (SELECT s.id FROM mydb.specialists s WHERE s.user_id = u.id) AS specialist_id
            FROM mydb.users u
            WHERE u.deleted_at IS NOT NULL
              AND u.deleted_at < NOW() - make_interval(days => $1)
              AND u.anonymized_at IS NULL
              AND u.user_type <> 'admin'
            ORDER BY u.id
            """,
            grace_days,
        )

    async def purge_account(
        self,
        user_id: int,
        company_id: int | None,
        specialist_id: int | None,
        unusable_password_hash: str,
    ) -> str:
        """Окончательно удаляет аккаунт с истёкшим грейсом. Одной транзакцией.

        Возвращает ``"deleted"``, если строку пользователя удалось удалить
        физически, и ``"anonymized"``, если её держат внешние ссылки
        (``companies_user_id_fkey`` — ``ON DELETE RESTRICT``) и пришлось
        ограничиться обезличиванием. Логин заменяется тумбстоуном (освобождает
        глобальный unique-индекс по username), почта снимается, пароль
        затирается непроверяемым значением — войти в такой аккаунт нельзя ни по
        логину, ни через восстановление пароля.

        Профиль гасится здесь же, до удаления пользователя: после
        ``specialists.user_id`` → ``SET NULL`` связь с ним уже не найти, а
        осиротевший специалист считается живым в ``_SPECIALIST_RECONCILE_QUERY``
        и вернулся бы в поиск следующей сверкой. См.
        migrations/178_users_anonymized_at.sql.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                if company_id is not None:
                    await conn.execute(
                        """
                        UPDATE mydb.companies
                           SET is_published = FALSE,
                               is_active    = FALSE,
                               deleted_at   = COALESCE(deleted_at, NOW()),
                               updated_at   = NOW()
                         WHERE id = $1
                        """,
                        company_id,
                    )
                if specialist_id is not None:
                    await conn.execute(
                        """
                        UPDATE mydb.specialists
                           SET is_published = FALSE,
                               is_active    = FALSE,
                               deleted_at   = COALESCE(deleted_at, NOW()),
                               updated_at   = NOW()
                         WHERE id = $1
                        """,
                        specialist_id,
                    )

                # Вложенная транзакция вместо «сначала проверим ссылки»: гонку
                # с последним заказом проверка всё равно не закрывает, а
                # откатить нужно ровно неудавшийся DELETE, не весь проход.
                #
                # Отказать могут двое, и оба означают «строку держат»:
                # FK-нарушение от companies_user_id_fkey и RaiseError (P0001) от
                # триггера tr_prevent_hard_delete_user — он бракует удаление
                # пользователя, за которым числится НЕ удалённая компания.
                # Строкой выше компания как раз помечена удалённой, так что
                # обычно до триггера дело не доходит, но ловим оба: компанию
                # могли создать заново между шагами, и тогда это ровно тот же
                # ответ «удалить нельзя», а не сбой.
                #
                # У FK-отказа два кода: до PostgreSQL 18 `ON DELETE RESTRICT`
                # приходил как 23503 (ForeignKeyViolationError), с 18-й — как
                # 23001 (RestrictViolationError). Класс у asyncpg отдельный, не
                # наследник первого: пока ловился только старый, на 18-й
                # откатывалась вся транзакция и компания с истёкшим грейсом не
                # обезличивалась ни на одном проходе.
                try:
                    async with conn.transaction():
                        await conn.execute(
                            "DELETE FROM mydb.users WHERE id = $1", user_id
                        )
                    return "deleted"
                except (
                    asyncpg.ForeignKeyViolationError,
                    asyncpg.RestrictViolationError,
                    asyncpg.RaiseError,
                ):
                    pass

                await conn.execute(
                    """
                    UPDATE mydb.users
                       SET username      = 'deleted:' || id,
                           email         = NULL,
                           password_hash = $2,
                           is_active     = FALSE,
                           anonymized_at = NOW(),
                           updated_at    = NOW()
                     WHERE id = $1
                    """,
                    user_id,
                    unusable_password_hash,
                )
        return "anonymized"

    async def restore(self, user_id: int):
        """
        Восстановление пользователя.

        Обезличенный аккаунт не воскрешается: логина и пароля у него уже нет,
        и снятый deleted_at сделал бы вид, что аккаунт живой, хотя войти в него
        невозможно. См. migrations/178_users_anonymized_at.sql.
        """
        anonymized = await self.pool.fetchval(
            "SELECT anonymized_at IS NOT NULL FROM mydb.users WHERE id = $1", user_id
        )
        if anonymized is None:
            raise UserNotFound("Пользователь не найден")
        if anonymized:
            raise UserPurged("Аккаунт удалён безвозвратно")

        query = "SELECT mydb.restore_user($1)"
        res = await self.pool.fetchval(query, user_id)
        if not res:
             raise UserNotFound("Пользователь не найден")
        return res

    async def get_registration_stats(self, user_type: str) -> dict:
        """Количество новых пользователей типа user_type за сегодня и за 7 дней."""
        row = await self.pool.fetchrow(
            """
            SELECT
                COUNT(*) FILTER (
                    WHERE created_at >= CURRENT_DATE
                ) AS today,
                COUNT(*) FILTER (
                    WHERE created_at >= CURRENT_DATE - INTERVAL '6 days'
                ) AS week
            FROM mydb.users
            WHERE user_type = $1
              AND deleted_at IS NULL
            """,
            user_type,
        )
        return {"today": row["today"], "week": row["week"]}
