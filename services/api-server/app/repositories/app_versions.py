"""Хранение настроек версий мобильного приложения."""

import asyncpg

from app.models.app_version import AppVersionSettings, MobilePlatform


class AppVersionRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def get(self, platform: MobilePlatform) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT platform, latest_version, release_notes,
                   warn_below_version, block_below_version,
                   updated_by, updated_at
            FROM mydb.mobile_app_versions
            WHERE platform = $1
            """,
            platform.value,
        )
        return dict(row) if row else None

    async def upsert(
        self,
        settings: AppVersionSettings,
        *,
        updated_by: int | None,
    ) -> dict:
        row = await self.pool.fetchrow(
            """
            INSERT INTO mydb.mobile_app_versions (
                platform, latest_version, release_notes,
                warn_below_version, block_below_version,
                updated_by, updated_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, NOW())
            ON CONFLICT (platform) DO UPDATE SET
                latest_version = EXCLUDED.latest_version,
                release_notes = EXCLUDED.release_notes,
                warn_below_version = EXCLUDED.warn_below_version,
                block_below_version = EXCLUDED.block_below_version,
                updated_by = EXCLUDED.updated_by,
                updated_at = NOW()
            RETURNING platform, latest_version, release_notes,
                      warn_below_version, block_below_version,
                      updated_by, updated_at
            """,
            settings.platform.value,
            settings.latest_version,
            settings.release_notes,
            settings.warn_below_version,
            settings.block_below_version,
            updated_by,
        )
        return dict(row)
