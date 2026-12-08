from datetime import datetime

import asyncpg


class SessionRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def create(
        self,
        user_id: int,
        token_hash: str,
        ip: str | None,
        user_agent: str | None,
        expires_at: datetime,
        family_id,
    ) -> int:
        """Создать новую сессию в цепочке `family_id`, вернуть её id.

        Цепочка приходит снаружи, а не берётся из DEFAULT: вход начинает новую,
        ротация продолжает старую, и решать это может только вызывающий.
        """
        query = """
            INSERT INTO mydb.sessions
                (user_id, refresh_token_hash, ip_address, user_agent, expires_at, family_id)
            VALUES ($1, $2, $3::inet, $4, $5, $6)
            RETURNING id
        """
        return await self.pool.fetchval(
            query, user_id, token_hash, ip, user_agent, expires_at, family_id
        )

    async def get_by_token_hash(self, token_hash: str) -> asyncpg.Record | None:
        """Найти сессию по хешу refresh_token."""
        query = """
            SELECT id, user_id, is_revoked, expires_at, ip_address, user_agent,
                   rotated_at, family_id
            FROM mydb.sessions
            WHERE refresh_token_hash = $1
        """
        return await self.pool.fetchrow(query, token_hash)

    async def get_account_cards(self, token_hashes: list[str]) -> list[asyncpg.Record]:
        """Сессии по хешам вместе с тем, как их владелец выглядит в переключателе.

        Одним запросом на все запомненные входы браузера: переключатель
        открывается на каждой странице кабинета, и пять походов в базу на одно
        нажатие были бы платой за то, что вход не один.

        Имя и картинка — компании или специалиста, смотря чей это аккаунт: логин
        человек узнаёт хуже, чем название своей компании. Уменьшенная картинка
        впереди полной: в строке списка она меньше сорока пикселей.
        """
        if not token_hashes:
            return []
        query = """
            SELECT s.id, s.refresh_token_hash, s.user_id, s.is_revoked, s.expires_at,
                   u.username, u.email, u.user_type, u.deleted_at,
                   c.name AS company_name,
                   COALESCE(c.logo_thumbnail, c.logo) AS company_logo,
                   sp.full_name AS specialist_name,
                   COALESCE(sp.avatar_thumbnail, sp.avatar) AS specialist_avatar
            FROM mydb.sessions s
            JOIN mydb.users u ON u.id = s.user_id
            LEFT JOIN mydb.companies c ON c.user_id = u.id
            LEFT JOIN mydb.specialists sp ON sp.user_id = u.id
            WHERE s.refresh_token_hash = ANY($1::text[])
        """
        return await self.pool.fetch(query, token_hashes)

    async def revoke(self, session_id: int) -> None:
        """Отозвать сессию по id — logout.

        `rotated_at` не ставится намеренно: он означает «отозвана ротацией», и
        только такой отзыв даёт окно снисхождения в `SessionService.refresh`.
        Токен, отозванный выходом из системы, обязан не работать сразу.
        """
        await self.pool.execute(
            "UPDATE mydb.sessions SET is_revoked = TRUE WHERE id = $1",
            session_id,
        )

    async def mark_rotated(self, session_id: int) -> None:
        """Отозвать сессию ротацией: тот же отзыв плюс отметка времени.

        По этой отметке `SessionService.refresh` отличает гонку двух вкладок
        (и потерянный ответ на refresh) от настоящего повторного использования
        украденного токена. См. migrations/159_sessions_rotated_at.sql.
        """
        await self.pool.execute(
            "UPDATE mydb.sessions SET is_revoked = TRUE, rotated_at = NOW() WHERE id = $1",
            session_id,
        )

    async def revoke_family(self, family_id) -> None:
        """Отозвать цепочку ротаций целиком (Token Reuse Detection).

        Границы отзыва — цепочка, а не человек: предъявленный дважды токен
        доказывает, что скомпрометирован именно этот вход, и остальные
        устройства владельца тут ни при чём. Отзыв по `user_id` разлогинивал их
        все, а поводом чаще была не кража, а вторая копия куки у самого
        владельца. См. migrations/162_sessions_token_family.sql.

        Заодно снимает `rotated_at` с уже отозванных строк цепочки, и это не
        уборка, а часть отзыва: окно снисхождения выдаёт новую пару по недавно
        ротированному токену, так что уцелевшая отметка позволила бы тому же
        вору, из-за которого отзыв и сработал, тут же получить свежую сессию.
        После отзыва в этой цепочке не работает ничего.
        """
        await self.pool.execute(
            """
            UPDATE mydb.sessions
               SET is_revoked = TRUE, rotated_at = NULL
             WHERE family_id = $1
               AND (is_revoked = FALSE OR rotated_at IS NOT NULL)
            """,
            family_id,
        )

    async def revoke_all_for_user(self, user_id: int) -> list:
        """Отозвать все refresh-сессии человека и вернуть их цепочки.

        Единственный случай, когда отзыв идёт по `user_id`, а не по цепочке:
        аккаунта больше нет, и оставлять живым хоть одно устройство незачем.
        Цепочки нужны вызывающему, чтобы вымести из Redis ещё живые
        access-токены — в БД их нет.
        """
        rows = await self.pool.fetch(
            """
            UPDATE mydb.sessions
               SET is_revoked = TRUE, rotated_at = NULL
             WHERE user_id = $1
         RETURNING family_id
            """,
            user_id,
        )
        return list({row["family_id"] for row in rows if row["family_id"] is not None})

    async def update_last_used(self, session_id: int) -> None:
        await self.pool.execute(
            "UPDATE mydb.sessions SET last_used_at = NOW() WHERE id = $1",
            session_id,
        )

    async def cleanup_expired(self) -> int:
        """Удалить истёкшие/отозванные сессии старше 30 дней. Возвращает кол-во удалённых."""
        rows = await self.pool.fetch("""
            DELETE FROM mydb.sessions
            WHERE (expires_at < NOW() OR is_revoked = TRUE)
              AND created_at < NOW() - INTERVAL '30 days'
            RETURNING id
        """)
        return len(rows)
