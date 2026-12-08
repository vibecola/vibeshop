"""Пилот комплектации: раздел открыт только компаниям и дизайнерам из настроек."""

from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.config import settings
from app.models.users import UserType
from app.services.procurement_shared import resolve_company_id
from app.utils import procurement_pilot as pilot


@pytest.fixture
def pilot_on(monkeypatch):
    monkeypatch.setattr(settings, "PROCUREMENT_PILOT_COMPANY_IDS", [2])
    monkeypatch.setattr(settings, "PROCUREMENT_PILOT_SPECIALIST_USERNAMES", ["testexpert"])


def test_empty_lists_open_everyone():
    assert pilot.company_allowed(17)
    assert pilot.specialist_allowed("anyone")
    assert pilot.company_sql_filter("c.id") == "TRUE"
    assert pilot.specialist_sql_filter("su.username") == "TRUE"


def test_lists_close_everyone_else(pilot_on):
    assert pilot.company_allowed(2)
    assert not pilot.company_allowed(17)
    assert not pilot.company_allowed(None)
    assert pilot.specialist_allowed(" TestExpert ")
    assert not pilot.specialist_allowed("designer")
    assert not pilot.specialist_allowed(None)


def test_sql_filters(pilot_on, monkeypatch):
    assert pilot.company_sql_filter("vc.id") == "vc.id IN (2)"
    monkeypatch.setattr(settings, "PROCUREMENT_PILOT_SPECIALIST_USERNAMES", ["o'neil", "B"])
    assert pilot.specialist_sql_filter("su.username") == "lower(su.username) IN ('b', 'o''neil')"


def test_menu_flag(pilot_on):
    assert pilot.user_allowed({"user_type": UserType.COMPANY, "company_id": 2})
    assert not pilot.user_allowed({"user_type": UserType.COMPANY, "company_id": 17})
    assert pilot.user_allowed({"user_type": UserType.SPECIALIST, "username": "testexpert"})
    assert not pilot.user_allowed({"user_type": UserType.SPECIALIST, "username": "other"})
    assert not pilot.user_allowed({"user_type": UserType.ADMIN, "username": "testexpert"})


@pytest.mark.asyncio
async def test_company_outside_pilot_is_403(pilot_on):
    companies = AsyncMock()
    with pytest.raises(HTTPException) as err:
        await resolve_company_id({"user_type": UserType.COMPANY, "company_id": 17}, companies)
    assert err.value.status_code == 403
    assert await resolve_company_id({"user_type": UserType.COMPANY, "company_id": 2}, companies) == 2


@pytest.mark.asyncio
async def test_company_resolved_by_user_is_checked_too(pilot_on):
    companies = AsyncMock()
    companies.get_id_by_user_id.return_value = 17
    with pytest.raises(HTTPException) as err:
        await resolve_company_id({"user_type": UserType.COMPANY, "company_id": None, "id": 5}, companies)
    assert err.value.status_code == 403


def test_company_ready_without_pilot_requires_moderation():
    assert pilot.company_ready_sql("c") == "c.is_published AND c.is_verified"


def test_pilot_company_is_ready_without_moderation(pilot_on):
    assert pilot.company_ready_sql("vc") == "(vc.is_published AND vc.is_verified OR vc.id IN (2))"
