from datetime import datetime

import asyncpg


class OAuthIdentityRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def get_by_provider(
        self,
        provider: str,
        provider_user_id: str,
    ) -> asyncpg.Record | None:
        """Аккаунт человека у провайдера — один на все его устройства.
        Платформа живёт в сессии (миграция 171)."""
        return await self.pool.fetchrow(
            """
            SELECT id, provider, provider_user_id, deleted_at, anonymized_at
            FROM customer.oauth_accounts
            WHERE provider = $1 AND provider_user_id = $2
            """,
            provider,
            provider_user_id,
        )

    async def get_by_id(self, oauth_account_id: int) -> asyncpg.Record | None:
        # Токены здесь — только для сессий, заведённых до миграции 171
        # (customer.sessions.tokens_on_account).
        return await self.pool.fetchrow(
            """
            SELECT id, provider, provider_user_id, access_token, refresh_token, id_token, token_expires_at,
                   email, full_name, phone, deleted_at, anonymized_at
            FROM customer.oauth_accounts
            WHERE id = $1
            """,
            oauth_account_id,
        )

    async def get_local_by_email(self, email: str) -> asyncpg.Record | None:
        """Локальный аккаунт по email (без учёта регистра). Используется
        magic-link входом для resolve-or-create по адресу."""
        return await self.pool.fetchrow(
            """
            SELECT id, provider, provider_user_id, email,
                   full_name, phone, deleted_at, anonymized_at
            FROM customer.oauth_accounts
            WHERE provider = 'local' AND lower(email) = lower($1)
            """,
            email,
        )

    async def create_local_email(self, email: str) -> asyncpg.Record:
        """Создаёт passwordless local-аккаунт по email.

        provider_user_id = lower(email) — один аккаунт на адрес в ключе
        (provider, provider_user_id)."""
        return await self.pool.fetchrow(
            """
            INSERT INTO customer.oauth_accounts
                (provider, provider_user_id, email)
            VALUES ('local', lower($1), lower($1))
            RETURNING id, provider, provider_user_id, email,
                      full_name, phone
            """,
            email,
        )

    async def upsert(
        self,
        *,
        provider: str,
        provider_user_id: str,
    ) -> asyncpg.Record:
        """Аккаунт человека у провайдера: находит или заводит. Токены сюда больше
        не пишутся — они у сессии, выданы приложением её платформы."""
        return await self.pool.fetchrow(
            """
            INSERT INTO customer.oauth_accounts (provider, provider_user_id)
            VALUES ($1, $2)
            ON CONFLICT (provider, provider_user_id) DO UPDATE SET
                updated_at = NOW()
            RETURNING id, provider, provider_user_id
            """,
            provider,
            provider_user_id,
        )

    async def update_tokens(
        self,
        oauth_account_id: int,
        *,
        access_token: str | None,
        refresh_token: str | None,
        id_token: str | None,
        token_expires_at: datetime | None,
    ) -> None:
        """Токены, общие для сессий, заведённых до миграции 171. Только для них."""
        await self.pool.execute(
            """
            UPDATE customer.oauth_accounts
               SET access_token     = $2,
                   refresh_token    = $3,
                   id_token         = $4,
                   token_expires_at = $5,
                   updated_at       = NOW()
             WHERE id = $1
            """,
            oauth_account_id,
            access_token,
            refresh_token,
            id_token,
            token_expires_at,
        )

    async def get_profile(self, oauth_account_id: int) -> asyncpg.Record | None:
        return await self.pool.fetchrow(
            """
            SELECT id, full_name, phone,
                   delivery_address,
                   ST_Y(delivery_geo::geometry) AS delivery_latitude,
                   ST_X(delivery_geo::geometry) AS delivery_longitude
            FROM customer.oauth_accounts
            WHERE id = $1
            """,
            oauth_account_id,
        )

    async def update_profile(
        self,
        oauth_account_id: int,
        *,
        full_name: str | None,
        phone: str | None,
        delivery_address: str | None = None,
        delivery_latitude: float | None = None,
        delivery_longitude: float | None = None,
    ) -> asyncpg.Record | None:
        return await self.pool.fetchrow(
            """
            UPDATE customer.oauth_accounts
               SET full_name        = COALESCE($2, full_name),
                   phone            = COALESCE($3, phone),
                   delivery_address = COALESCE($4, delivery_address),
                   delivery_geo     = CASE
                                          WHEN $5::float8 IS NULL OR $6::float8 IS NULL THEN delivery_geo
                                          ELSE ST_SetSRID(ST_MakePoint($5::float8, $6::float8), 4326)::geography
                                      END,
                   updated_at       = NOW()
             WHERE id = $1
         RETURNING id, full_name, phone,
                   delivery_address,
                   ST_Y(delivery_geo::geometry) AS delivery_latitude,
                   ST_X(delivery_geo::geometry) AS delivery_longitude
            """,
            oauth_account_id,
            full_name,
            phone,
            delivery_address,
            delivery_longitude,   # ST_MakePoint(lon, lat) — lon идёт первым
            delivery_latitude,
        )

    async def soft_delete(self, oauth_account_id: int) -> datetime | None:
        """Мягко удаляет аккаунт (ставит deleted_at). Возвращает метку времени,
        либо None, если аккаунта нет или он уже удалён (идемпотентность)."""
        return await self.pool.fetchval(
            """
            UPDATE customer.oauth_accounts
               SET deleted_at = NOW(), updated_at = NOW()
             WHERE id = $1 AND deleted_at IS NULL
         RETURNING deleted_at
            """,
            oauth_account_id,
        )

    async def restore(self, oauth_account_id: int) -> bool:
        """Воскрешает мягко удалённый аккаунт в рамках грейс-периода.
        Обезличенный (anonymized_at IS NOT NULL) восстановить нельзя."""
        res = await self.pool.fetchval(
            """
            UPDATE customer.oauth_accounts
               SET deleted_at = NULL, updated_at = NOW()
             WHERE id = $1 AND deleted_at IS NOT NULL AND anonymized_at IS NULL
         RETURNING id
            """,
            oauth_account_id,
        )
        return res is not None

    async def anonymize_expired(self, grace_days: int = 30) -> list[int]:
        """Обезличивает аккаунты с истёкшим грейс-периодом: чистит перс. данные и
        токены, заменяет provider_user_id на тумбстоун (освобождает натуральный
        ключ и unique-индекс email). Строка сохраняется ради FK RESTRICT
        из orders/payments. Возвращает id обезличенных аккаунтов."""
        rows = await self.pool.fetch(
            """
            UPDATE customer.oauth_accounts
               SET full_name        = NULL,
                   phone            = NULL,
                   email            = NULL,
                   delivery_address = NULL,
                   delivery_geo     = NULL,
                   access_token     = NULL,
                   refresh_token    = NULL,
                   id_token         = NULL,
                   token_expires_at = NULL,
                   provider_user_id = 'deleted:' || id,
                   anonymized_at    = NOW(),
                   updated_at       = NOW()
             WHERE deleted_at IS NOT NULL
               AND deleted_at < NOW() - make_interval(days => $1)
               AND anonymized_at IS NULL
         RETURNING id
            """,
            grace_days,
        )
        return [r["id"] for r in rows]

    async def clear_tokens(self, oauth_account_id: int) -> None:
        await self.pool.execute(
            """
            UPDATE customer.oauth_accounts
               SET access_token = NULL,
                   refresh_token = NULL,
                   id_token = NULL,
                   token_expires_at = NULL,
                   updated_at = NOW()
             WHERE id = $1
            """,
            oauth_account_id,
        )
