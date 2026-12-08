"""Версии мобильного приложения: сравнение, хранение и API-контракты."""

import os
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

os.environ.setdefault("JWT_SECRET_KEY", "test_secret")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token")

from app.main import app
from app.models.app_version import (
    AppVersionSettings,
    AppVersionSettingsUpdate,
    AppVersionStatus,
    MobilePlatform,
)
from app.routers.admin_app_versions import get_app_version_service
from app.routers.app_meta import check_app_version
from app.services.app_versions import AppVersionService
from app.utils import security
from app.utils.app_version import is_below, parse_version, resolve_status
from tests.route_list import flat_routes


def test_sql_migrations_do_not_start_with_utf8_bom():
    for migration in sorted(Path("migrations").glob("*.sql")):
        assert not migration.read_bytes().startswith(b"\xef\xbb\xbf"), migration.name


class FakeAppVersionRepository:
    # pool — часть интерфейса настоящего репозитория: сервис отдаёт его журналу
    # действий. MagicMock, а не None: запись в журнал всё равно best-effort, но
    # падать на обращении к атрибуту она не должна.
    pool = MagicMock()

    def __init__(self, rows: dict[str, dict] | None = None):
        self.rows = rows or {}

    async def get(self, platform: MobilePlatform) -> dict | None:
        return self.rows.get(platform.value)

    async def upsert(
        self,
        settings: AppVersionSettings,
        *,
        updated_by: int | None,
    ) -> dict:
        row = settings.model_dump()
        row["updated_by"] = updated_by
        row["updated_at"] = None
        self.rows[settings.platform.value] = row
        return row


def version_row(platform: str, **updates) -> dict:
    row = {
        "platform": platform,
        "latest_version": "1.6.0",
        "release_notes": "Новый каталог и исправления",
        "warn_below_version": "1.4.0",
        "block_below_version": "1.2.0",
        "updated_by": 10,
        "updated_at": None,
    }
    row.update(updates)
    return row


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1.4.0", (1, 4, 0)),
        ("2.10.3", (2, 10, 3)),
        ("1.4.0-rc1", (1, 4, 0)),
        ("1.4.0+build7", (1, 4, 0)),
        ("", None),
        (None, None),
        ("abc", None),
    ],
)
def test_parse_version(raw, expected):
    assert parse_version(raw) == expected


@pytest.mark.parametrize(
    "client,minimum,expected",
    [
        ("1.3.9", "1.4.0", True),
        ("1.4.0", "1.4.0", False),
        ("2.0.0", "1.4.0", False),
        ("1.0.0", "", False),
        ("плохое", "1.4.0", False),
    ],
)
def test_is_below(client, minimum, expected):
    assert is_below(client, minimum) is expected


@pytest.mark.parametrize(
    "version,expected",
    [
        ("0.9.0", AppVersionStatus.update_required),
        ("1.0.0", AppVersionStatus.deprecated_soon),
        ("1.3.9", AppVersionStatus.deprecated_soon),
        ("1.4.0", AppVersionStatus.update_available),
        ("1.5.9", AppVersionStatus.update_available),
        ("1.6.0", AppVersionStatus.up_to_date),
        ("2.0.0", AppVersionStatus.up_to_date),
    ],
)
def test_resolve_status_levels(version, expected):
    assert resolve_status(version, "1.0.0", "1.4.0", "1.6.0") == expected


def test_update_model_requires_semver_and_at_least_one_field():
    with pytest.raises(ValidationError):
        AppVersionSettingsUpdate()
    with pytest.raises(ValidationError):
        AppVersionSettingsUpdate(latest_version="1.4")


@pytest.mark.asyncio
async def test_check_version_returns_platform_specific_status_and_release_notes():
    repo = FakeAppVersionRepository(
        {
            "ios": version_row("ios", latest_version="2.0.0"),
            "android": version_row(
                "android",
                latest_version="1.8.0",
                release_notes="Ускорили запуск Android-приложения",
            ),
        }
    )
    service = AppVersionService(repo)

    response = await check_app_version(
        service=service,
        platform=MobilePlatform.android,
        version="1.1.0",
    )

    assert response.status == AppVersionStatus.update_required
    assert response.latest_version == "1.8.0"
    assert response.release_notes == "Ускорили запуск Android-приложения"
    assert "message" not in response.model_dump()


@pytest.mark.asyncio
async def test_partial_update_preserves_other_fields():
    repo = FakeAppVersionRepository({"ios": version_row("ios")})
    service = AppVersionService(repo)

    result = await service.update_settings(
        MobilePlatform.ios,
        AppVersionSettingsUpdate(
            latest_version="1.7.0",
            release_notes="Новая лента",
        ),
        admin_id=42,
    )

    assert result.latest_version == "1.7.0"
    assert result.release_notes == "Новая лента"
    assert result.block_below_version == "1.2.0"
    assert result.updated_by == 42


@pytest.mark.asyncio
async def test_changing_latest_version_clears_old_release_notes():
    repo = FakeAppVersionRepository({"ios": version_row("ios")})
    service = AppVersionService(repo)

    result = await service.update_settings(
        MobilePlatform.ios,
        AppVersionSettingsUpdate(latest_version="1.7.0"),
        admin_id=42,
    )

    assert result.release_notes is None


@pytest.mark.asyncio
async def test_update_rejects_invalid_threshold_order():
    service = AppVersionService(FakeAppVersionRepository({"android": version_row("android")}))

    with pytest.raises(HTTPException) as exc_info:
        await service.update_settings(
            MobilePlatform.android,
            AppVersionSettingsUpdate(block_below_version="1.5.0"),
            admin_id=42,
        )

    assert exc_info.value.status_code == 400


def test_version_routes_are_registered():
    routes = {
        (route.path, route.methods) for route in flat_routes(app.routes)
    }

    assert ("/api/v1/app/version", frozenset({"GET"})) in routes
    assert ("/api/v1/admin/app-versions", frozenset({"GET"})) in routes
    assert ("/api/v1/admin/app-versions/{platform}", frozenset({"GET"})) in routes
    assert ("/api/v1/admin/app-versions/{platform}", frozenset({"PATCH"})) in routes


def test_admin_session_authorizes_app_version_admin_endpoint():
    service = AppVersionService(FakeAppVersionRepository())
    app.dependency_overrides[get_app_version_service] = lambda: service
    app.dependency_overrides[security.get_current_user] = lambda: {
        "id": 7,
        "user_type": "admin",
    }

    response = TestClient(app).get("/api/v1/admin/app-versions")

    assert response.status_code == 200
    assert [item["platform"] for item in response.json()["items"]] == ["ios", "android"]


def test_service_token_does_not_authorize_app_version_admin_endpoint():
    service = AppVersionService(FakeAppVersionRepository())
    app.dependency_overrides[get_app_version_service] = lambda: service

    response = TestClient(app).get(
        "/api/v1/admin/app-versions",
        headers={"X-Service-Token": "test-service-token"},
    )

    assert response.status_code == 401
