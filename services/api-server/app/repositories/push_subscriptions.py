"""Подписки браузеров на уведомления о новых заказах (NEC-456)."""

import asyncpg

_COLUMNS = """
    id, user_id, endpoint, p256dh, auth, user_agent,
    device_model, platform_version, is_touch, created_at, last_success_at
"""


class PushSubscriptionRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def upsert(
        self,
        *,
        user_id: int,
        endpoint: str,
        p256dh: str,
        auth: str,
        user_agent: str,
        device_model: str | None,
        platform_version: str | None,
        is_touch: bool,
        limit: int,
    ) -> dict | None:
        """Подписать браузер на логин или обновить ключи уже подписанного.

        `None` — у логина уже `limit` устройств, а этого среди них нет. Лимит
        проверяется в том же INSERT, а не отдельным COUNT перед ним; две
        одновременные подписки одного логина могут пройти его обе и дать на
        строку больше. Это приемлемо: лимит защищает таблицу от роста на
        переустановках и чистке браузера, а не считает деньги.
        """
        row = await self.pool.fetchrow(
            f"""
            INSERT INTO mydb.push_subscriptions (
                user_id, endpoint, p256dh, auth, user_agent,
                device_model, platform_version, is_touch
            )
            SELECT $1, $2, $3, $4, $5, $6, $7, $8
             WHERE EXISTS (
                       SELECT 1 FROM mydb.push_subscriptions
                        WHERE user_id = $1 AND endpoint = $2
                   )
                OR (SELECT count(*) FROM mydb.push_subscriptions WHERE user_id = $1) < $9
            ON CONFLICT (endpoint, user_id) DO UPDATE SET
                p256dh = EXCLUDED.p256dh,
                auth = EXCLUDED.auth,
                user_agent = EXCLUDED.user_agent,
                device_model = EXCLUDED.device_model,
                platform_version = EXCLUDED.platform_version,
                is_touch = EXCLUDED.is_touch
            RETURNING {_COLUMNS}
            """,
            user_id,
            endpoint,
            p256dh,
            auth,
            user_agent,
            device_model,
            platform_version,
            is_touch,
            limit,
        )
        return dict(row) if row else None

    async def list_for_user(self, user_id: int) -> list[dict]:
        rows = await self.pool.fetch(
            f"""
            SELECT {_COLUMNS}
              FROM mydb.push_subscriptions
             WHERE user_id = $1
             ORDER BY created_at DESC, id DESC
            """,
            user_id,
        )
        return [dict(row) for row in rows]

    async def get_for_user(self, user_id: int, subscription_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            f"SELECT {_COLUMNS} FROM mydb.push_subscriptions WHERE id = $1 AND user_id = $2",
            subscription_id,
            user_id,
        )
        return dict(row) if row else None

    async def delete_for_user(self, user_id: int, subscription_id: int) -> bool:
        deleted = await self.pool.fetchval(
            "DELETE FROM mydb.push_subscriptions WHERE id = $1 AND user_id = $2 RETURNING id",
            subscription_id,
            user_id,
        )
        return deleted is not None

    async def delete(self, subscription_id: int) -> None:
        """Удалить подписку, которую сервис доставки назвал несуществующей."""
        await self.pool.execute("DELETE FROM mydb.push_subscriptions WHERE id = $1", subscription_id)

    async def mark_success(self, subscription_id: int) -> None:
        await self.pool.execute(
            "UPDATE mydb.push_subscriptions SET last_success_at = now() WHERE id = $1",
            subscription_id,
        )
