"""Бизнес-логика версий мобильного приложения."""

from fastapi import HTTPException

from app.config import settings
from app.models.activity import ActivityAction, ActivityActorKind, ActivityEntity
from app.models.app_version import (
    AppVersionResponse,
    AppVersionSettings,
    AppVersionSettingsUpdate,
    MobilePlatform,
)
from app.repositories.app_versions import AppVersionRepository
from app.services.activity import record_user_activity
from app.utils.activity_diff import build_changes
from app.utils.app_version import parse_version, resolve_status


class AppVersionService:
    def __init__(self, repo: AppVersionRepository):
        self.repo = repo

    @staticmethod
    def _config_fallback(platform: MobilePlatform) -> AppVersionSettings:
        """Сохранить старые env-пороги до первого сохранения платформы в БД."""
        if platform == MobilePlatform.ios:
            return AppVersionSettings(
                platform=platform,
                latest_version=settings.MOBILE_IOS_LATEST_VERSION or None,
                warn_below_version=settings.MOBILE_IOS_WARN_BELOW_VERSION or None,
                block_below_version=settings.MOBILE_IOS_BLOCK_BELOW_VERSION or None,
            )
        return AppVersionSettings(
            platform=platform,
            latest_version=settings.MOBILE_ANDROID_LATEST_VERSION or None,
            warn_below_version=settings.MOBILE_ANDROID_WARN_BELOW_VERSION or None,
            block_below_version=settings.MOBILE_ANDROID_BLOCK_BELOW_VERSION or None,
        )

    async def get_settings(self, platform: MobilePlatform) -> AppVersionSettings:
        row = await self.repo.get(platform)
        if row is None:
            return self._config_fallback(platform)
        return AppVersionSettings(**row)

    async def list_settings(self) -> list[AppVersionSettings]:
        return [
            await self.get_settings(MobilePlatform.ios),
            await self.get_settings(MobilePlatform.android),
        ]

    @staticmethod
    def _validate_order(current: AppVersionSettings) -> None:
        block = parse_version(current.block_below_version)
        warn = parse_version(current.warn_below_version)
        latest = parse_version(current.latest_version)

        if block is not None and warn is not None and block > warn:
            raise HTTPException(
                status_code=400,
                detail="block_below_version не может быть выше warn_below_version",
            )
        if warn is not None and latest is not None and warn > latest:
            raise HTTPException(
                status_code=400,
                detail="warn_below_version не может быть выше latest_version",
            )
        if block is not None and latest is not None and block > latest:
            raise HTTPException(
                status_code=400,
                detail="block_below_version не может быть выше latest_version",
            )

    async def update_settings(
        self,
        platform: MobilePlatform,
        body: AppVersionSettingsUpdate,
        *,
        admin_id: int | None,
        actor_kind: ActivityActorKind | None = None,
        actor_label: str | None = None,
    ) -> AppVersionSettings:
        current = await self.get_settings(platform)
        changes = body.model_dump(exclude_unset=True)
        if "latest_version" in changes and "release_notes" not in changes:
            # Текст относится к конкретному релизу и не должен перейти к новому.
            changes["release_notes"] = None
        updated = current.model_copy(update=changes)
        self._validate_order(updated)
        row = await self.repo.upsert(updated, updated_by=admin_id)
        # Без admin_id сюда пишут машины: вебхук App Store Connect и опрос
        # Google Play. Кто именно, называет вызывающий: угадывать здесь значило
        # бы подписать релиз Android именем Apple. Без подписи «latest_version
        # написал Apple» и «написал админ» в ленте не отличить.
        await record_user_activity(
            self.repo.pool,
            actor_user_id=admin_id,
            actor_kind=actor_kind,
            actor_label=actor_label,
            action=ActivityAction.SETTINGS_CHANGED,
            entity_type=ActivityEntity.SETTINGS,
            metadata=build_changes(
                changes,
                entity=ActivityEntity.SETTINGS,
                before=current.model_dump(),
                extra={"scope": "app_versions", "platform": platform},
            ),
        )
        return AppVersionSettings(**row)

    async def check_version(
        self,
        platform: MobilePlatform,
        version: str,
    ) -> AppVersionResponse:
        current = await self.get_settings(platform)
        status = resolve_status(
            version,
            current.block_below_version,
            current.warn_below_version,
            current.latest_version,
        )
        return AppVersionResponse(
            status=status,
            latest_version=current.latest_version,
            release_notes=current.release_notes,
        )
