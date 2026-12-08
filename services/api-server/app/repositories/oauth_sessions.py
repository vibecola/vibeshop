from datetime import datetime

import asyncpg

_SESSION_COLUMNS = """
    id, oauth_account_id, refresh_token_hash, device_id, platform,
    ip_address, user_agent, expires_at, last_used_at, is_revoked,
    access_token, refresh_token, id_token, token_expires_at, tokens_on_account,
    notification_login_generation
"""


class OAuthSessionRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def create(
        self,
        *,
        oauth_account_id: int,
        refresh_token_hash: str,
        device_id: str,
        platform: str,
        ip: str | None,
        user_agent: str | None,
        expires_at: datetime,
        access_token: str | None = None,
        refresh_token: str | None = None,
        id_token: str | None = None,
        token_expires_at: datetime | None = None,
        notification_login_generation: int | None = None,
    ) -> int:
        # tokens_on_account = FALSE явно: по умолчанию в колонке TRUE, чтобы сессию,
        # заведённую старым кодом во время деплоя, читали из аккаунта (миграция 171).
        return await self.pool.fetchval(
            """
            INSERT INTO customer.sessions
                (
                    oauth_account_id, refresh_token_hash, device_id, platform,
                    ip_address, user_agent, expires_at,
                    access_token, refresh_token, id_token, token_expires_at, tokens_on_account,
                    notification_login_generation
                )
            VALUES ($1, $2, $3, $4, $5::inet, $6, $7, $8, $9, $10, $11, FALSE, $12)
            RETURNING id
            """,
            oauth_account_id,
            refresh_token_hash,
            device_id,
            platform,
            ip,
            user_agent,
            expires_at,
            access_token,
            refresh_token,
            id_token,
            token_expires_at,
            notification_login_generation,
        )

    async def get_by_token_hash(self, refresh_token_hash: str) -> asyncpg.Record | None:
        return await self.pool.fetchrow(
            f"""
            SELECT {_SESSION_COLUMNS}
            FROM customer.sessions
            WHERE refresh_token_hash = $1
            """,
            refresh_token_hash,
        )

    async def get_active_for_account(
        self,
        *,
        oauth_account_id: int,
        refresh_token_hash: str,
    ) -> asyncpg.Record | None:
        return await self.pool.fetchrow(
            f"""
            SELECT {_SESSION_COLUMNS}
            FROM customer.sessions
            WHERE oauth_account_id = $1
              AND refresh_token_hash = $2
              AND is_revoked = FALSE
              AND expires_at >= NOW()
            """,
            oauth_account_id,
            refresh_token_hash,
        )

    async def consume_active_by_token_hash(self, refresh_token_hash: str) -> asyncpg.Record | None:
        # Токены провайдера на поглощённой строке остаются: access-токен этой пары
        # живёт в Redis до своего TTL, и /auth/me по нему читает их отсюда.
        return await self.pool.fetchrow(
            f"""
            UPDATE customer.sessions
               SET is_revoked = TRUE,
                   last_used_at = NOW()
             WHERE refresh_token_hash = $1
               AND is_revoked = FALSE
               AND expires_at >= NOW()
         RETURNING {_SESSION_COLUMNS}
            """,
            refresh_token_hash,
        )

    async def get_active_login_generation(self, refresh_hash: str, account_id: int, device_id: str) -> int | None:
        return await self.pool.fetchval(
            """
            SELECT COALESCE(s.notification_login_generation, s.id)
            FROM customer.sessions s
            JOIN customer.oauth_accounts a ON a.id = s.oauth_account_id
            WHERE s.refresh_token_hash = $1 AND s.oauth_account_id = $2
              AND s.device_id = $3 AND NOT s.is_revoked AND s.expires_at >= NOW()
              AND a.deleted_at IS NULL AND a.anonymized_at IS NULL
            """,
            refresh_hash,
            account_id,
            device_id,
        )

    async def revoke(self, session_id: int) -> None:
        await self.pool.execute(
            "UPDATE customer.sessions SET is_revoked = TRUE WHERE id = $1",
            session_id,
        )

    async def revoke_with_notification_cleanup(
        self, refresh_hash: str, account_id: int, device_id: str
    ) -> datetime | None:
        return await self.pool.fetchval(
            """
            WITH revoked_session AS (
                UPDATE customer.sessions
                SET is_revoked = TRUE
                WHERE refresh_token_hash = $1 AND oauth_account_id = $2
                  AND device_id = $3 AND NOT is_revoked
                RETURNING oauth_account_id, device_id
            )
            INSERT INTO customer.notifications_revocations (oauth_account_id, device_id)
            SELECT oauth_account_id, device_id FROM revoked_session
            RETURNING revoked_at
            """,
            refresh_hash,
            account_id,
            device_id,
        )

    async def revoke_all_for_account(self, oauth_account_id: int) -> None:
        await self.pool.execute(
            """
            UPDATE customer.sessions
            SET is_revoked = TRUE
            WHERE oauth_account_id = $1 AND is_revoked = FALSE
            """,
            oauth_account_id,
        )

    async def has_active_sessions(
        self,
        oauth_account_id: int,
        exclude_session_id: int | None = None,
    ) -> bool:
        query = """
            SELECT 1
            FROM customer.sessions
            WHERE oauth_account_id = $1
              AND is_revoked = FALSE
              AND expires_at >= NOW()
        """
        args: list = [oauth_account_id]
        if exclude_session_id is not None:
            query += " AND id <> $2"
            args.append(exclude_session_id)
        query += " LIMIT 1"
        return bool(await self.pool.fetchval(query, *args))

    async def list_active_provider_tokens(self, oauth_account_id: int) -> list[asyncpg.Record]:
        """Живые сессии аккаунта, у которых есть что отзывать у провайдера: свои
        токены или токены аккаунта (tokens_on_account)."""
        return await self.pool.fetch(
            """
            SELECT id, platform, access_token, tokens_on_account
            FROM customer.sessions
            WHERE oauth_account_id = $1
              AND is_revoked = FALSE
              AND expires_at >= NOW()
              AND (tokens_on_account OR access_token IS NOT NULL)
            ORDER BY id
            """,
            oauth_account_id,
        )

    async def clear_tokens(self, session_id: int) -> None:
        await self.pool.execute(
            """
            UPDATE customer.sessions
               SET access_token = NULL,
                   refresh_token = NULL,
                   id_token = NULL,
                   token_expires_at = NULL
             WHERE id = $1
            """,
            session_id,
        )

    async def clear_tokens_for_account(self, oauth_account_id: int) -> None:
        """Все токены провайдера всех сессий аккаунта, включая отозванные строки."""
        await self.pool.execute(
            """
            UPDATE customer.sessions
               SET access_token = NULL,
                   refresh_token = NULL,
                   id_token = NULL,
                   token_expires_at = NULL
             WHERE oauth_account_id = $1
               AND (access_token IS NOT NULL OR refresh_token IS NOT NULL OR id_token IS NOT NULL)
            """,
            oauth_account_id,
        )

    async def revoke_for_device(self, oauth_account_id: int, device_id: str) -> list[str]:
        rows = await self.pool.fetch(
            """
            UPDATE customer.sessions
               SET is_revoked = TRUE
             WHERE oauth_account_id = $1
               AND device_id = $2
               AND is_revoked = FALSE
         RETURNING refresh_token_hash
            """,
            oauth_account_id,
            device_id,
        )
        return [r["refresh_token_hash"] for r in rows]

    async def update_last_used(self, session_id: int) -> None:
        await self.pool.execute(
            "UPDATE customer.sessions SET last_used_at = NOW() WHERE id = $1",
            session_id,
        )
