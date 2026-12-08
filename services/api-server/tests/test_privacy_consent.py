"""Обязательное согласие с политикой конфиденциальности при входе в кабинет."""

import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError as PydanticValidationError

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.exceptions import ValidationError
from app.models.users import PrivacyConsentRequest, UserResponse
from app.services.privacy_consent import SITE_PRIVACY_POLICY_VERSION, PrivacyConsentService

ROOT = Path(__file__).resolve().parent.parent


def _service(accepted: str | None = None) -> PrivacyConsentService:
    repo = MagicMock()
    repo.accepted_version = AsyncMock(return_value=accepted)
    repo.accept = AsyncMock()
    return PrivacyConsentService(repo)


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["company", "specialist"])
async def test_cabinet_roles_are_asked_until_current_version(role):
    assert await _service(None).required({"id": 1, "user_type": role}) is True
    assert await _service("2020-01-01").required({"id": 1, "user_type": role}) is True
    assert await _service(SITE_PRIVACY_POLICY_VERSION).required({"id": 1, "user_type": role}) is False


@pytest.mark.asyncio
async def test_admin_is_never_asked():
    service = _service(None)
    assert await service.required({"id": 1, "user_type": "admin"}) is False
    service.repo.accepted_version.assert_not_awaited()


@pytest.mark.asyncio
async def test_broken_read_does_not_lock_the_cabinet():
    service = _service()
    service.repo.accepted_version = AsyncMock(side_effect=RuntimeError("db"))
    assert await service.required({"id": 1, "user_type": "company"}) is False


@pytest.mark.asyncio
async def test_consent_to_stale_version_is_refused():
    service = _service()
    with pytest.raises(ValidationError):
        await service.accept({"id": 1}, "2020-01-01")
    service.repo.accept.assert_not_awaited()


@pytest.mark.asyncio
async def test_consent_is_journaled_with_origin():
    service = _service()
    await service.accept({"id": 7}, SITE_PRIVACY_POLICY_VERSION, ip="203.0.113.9", user_agent="UA")
    service.repo.accept.assert_awaited_once_with(7, SITE_PRIVACY_POLICY_VERSION, "203.0.113.9", "UA")


@pytest.mark.asyncio
async def test_non_ip_client_host_is_not_written():
    service = _service()
    await service.accept({"id": 7}, SITE_PRIVACY_POLICY_VERSION, ip="testclient")
    assert service.repo.accept.await_args.args[2] is None


def test_unchecked_box_is_not_a_consent():
    """accepted=false не проходит модель: согласие только отметкой."""
    with pytest.raises(PydanticValidationError):
        PrivacyConsentRequest(version=SITE_PRIVACY_POLICY_VERSION, accepted=False)


def test_me_defaults_do_not_block():
    me = UserResponse(id=1, user_type="admin")
    assert me.privacy_consent_required is False


def test_migration_keeps_a_journal():
    sql = (ROOT / "migrations" / "219_privacy_policy_consents.sql").read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS privacy_accepted_version text" in sql
    assert "CREATE TABLE IF NOT EXISTS mydb.user_privacy_consents" in sql


def test_site_policy_carries_the_same_version_date():
    """Дата редакции в API и в тексте политики на сайте меняются вместе."""
    policy = (ROOT.parent / "frontend-next" / "src" / "content" / "legal" / "privacy.ts").read_text(
        encoding="utf-8"
    )
    year, month, day = SITE_PRIVACY_POLICY_VERSION.split("-")
    assert f"Редакция от {day}.{month}.{year}" in policy


def test_consent_route_is_mounted():
    from app.main import app

    assert "/api/v1/users/me/privacy-consent" in app.openapi()["paths"]
