"""«Паутина» (SEO), этап 0: согласие на показ в поисковиках, поля объекта
проекта, справочник жилых комплексов."""

import os
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import asyncpg
import pytest

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.exceptions import AlreadyExistsError, ValidationError
from app.models.projects import ProjectAdminUpdate, ProjectCreate, ProjectUpdate
from app.models.residential_complexes import ResidentialComplexCreate, ResidentialComplexUpdate
from app.models.specialists import (
    SEARCH_INDEXING_CONSENT_VERSION,
    SearchIndexingUpdate,
    SpecialistDetailResponse,
)
from app.repositories.projects import _with_object_place
from app.services.projects import ProjectService
from app.services.residential_complexes import ResidentialComplexService, _clean_name
from app.services.specialists import SpecialistService, _valid_ip

MIGRATION = Path(__file__).resolve().parent.parent / "migrations" / "218_seo_stage0.sql"


# --- Миграция ----------------------------------------------------------------


def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8")


def test_consent_is_off_by_default():
    """Колонка без DEFAULT: у всех существующих специалистов согласия нет."""
    sql = _sql()
    assert "ADD COLUMN IF NOT EXISTS search_indexing_at timestamptz;" in sql


def test_consent_journal_keeps_text_version_and_origin():
    sql = _sql()
    assert "CREATE TABLE IF NOT EXISTS mydb.specialist_search_consents" in sql
    for column in ("consent_version text        NOT NULL", "ip              inet", "user_agent      text"):
        assert column in sql


def test_complex_is_unique_per_city_ignoring_case():
    assert "ON mydb.residential_complexes (city_id, lower(btrim(name)))" in _sql()


def test_project_fields_are_optional_and_checked():
    sql = _sql()
    for column in ("object_city_id", "residential_complex_id", "area_m2", "rooms_count", "object_type", "realization"):
        assert f"ADD COLUMN IF NOT EXISTS {column}" in sql
    assert "object_type IN ('apartment', 'house', 'commercial', 'other')" in sql
    assert "realization IN ('realized', 'concept')" in sql
    assert "NOT NULL" not in sql.split("ALTER TABLE mydb.projects", 1)[1].split(";", 1)[0]


def test_complexes_table_is_created_before_projects_reference_it():
    sql = _sql()
    assert sql.index("CREATE TABLE IF NOT EXISTS mydb.residential_complexes") < sql.index(
        "ALTER TABLE mydb.projects"
    )


# --- Согласие ----------------------------------------------------------------


def _specialist_service(specialist: dict | None, since=None) -> SpecialistService:
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_user_id = AsyncMock(return_value=specialist)
    repo.set_search_indexing = AsyncMock(return_value=since)
    return SpecialistService(repo)


SPECIALIST = {"id": 31, "role": "expert", "search_indexing_at": None}
NOW = datetime(2026, 11, 26, 12, tzinfo=UTC)


@pytest.mark.asyncio
async def test_consent_on_stale_text_is_refused():
    service = _specialist_service(SPECIALIST)
    with pytest.raises(ValidationError):
        await service.set_my_search_indexing(
            1, SearchIndexingUpdate(enabled=True, consent_version="2020-01-01")
        )
    service.repo.set_search_indexing.assert_not_awaited()


@pytest.mark.asyncio
async def test_consent_is_written_with_origin_and_logged_once():
    service = _specialist_service(SPECIALIST, since=NOW)
    with patch("app.services.specialists.record_user_activity", AsyncMock()) as journal:
        result = await service.set_my_search_indexing(
            1,
            SearchIndexingUpdate(enabled=True, consent_version=SEARCH_INDEXING_CONSENT_VERSION),
            ip="203.0.113.7",
            user_agent="Mozilla/5.0",
        )
    assert result["enabled"] is True and result["since"] == NOW
    kwargs = service.repo.set_search_indexing.await_args.kwargs
    assert kwargs["granted"] is True
    assert kwargs["consent_version"] == SEARCH_INDEXING_CONSENT_VERSION
    assert kwargs["ip"] == "203.0.113.7"
    assert kwargs["user_agent"] == "Mozilla/5.0"
    journal.assert_awaited_once()
    assert journal.await_args.kwargs["metadata"] == {"changes": {"search_indexing": [False, True]}}


@pytest.mark.asyncio
async def test_revoking_is_accepted_with_any_version():
    """Отозвать согласие можно всегда, даже со страницы со старым текстом."""
    service = _specialist_service({**SPECIALIST, "search_indexing_at": NOW}, since=None)
    with patch("app.services.specialists.record_user_activity", AsyncMock()):
        result = await service.set_my_search_indexing(
            1, SearchIndexingUpdate(enabled=False, consent_version="old")
        )
    assert result["enabled"] is False
    assert service.repo.set_search_indexing.await_args.kwargs["granted"] is False


@pytest.mark.asyncio
async def test_repeated_consent_is_journaled_but_not_in_activity():
    service = _specialist_service({**SPECIALIST, "search_indexing_at": NOW}, since=NOW)
    with patch("app.services.specialists.record_user_activity", AsyncMock()) as journal:
        await service.set_my_search_indexing(
            1, SearchIndexingUpdate(enabled=True, consent_version=SEARCH_INDEXING_CONSENT_VERSION)
        )
    service.repo.set_search_indexing.assert_awaited_once()
    journal.assert_not_awaited()


@pytest.mark.parametrize(("raw", "expected"), [("testclient", None), ("", None), (None, None), ("::1", "::1")])
def test_only_real_ip_goes_to_inet_column(raw, expected):
    assert _valid_ip(raw) == expected


def test_public_card_defaults_to_not_indexed():
    card = SpecialistDetailResponse(
        id=1, role="expert", full_name="Имя", experience_years=0, is_active=True, is_verified=True
    )
    assert card.search_indexing is False


def test_detail_query_exposes_indexing_flag():
    source = (Path(__file__).resolve().parent.parent / "app" / "repositories" / "specialists.py").read_text(
        encoding="utf-8"
    )
    assert "(s.search_indexing_at IS NOT NULL) AS search_indexing" in source


# --- Поля объекта проекта ----------------------------------------------------


def _project_service(complex_: dict | None = None, city_exists: bool = True) -> ProjectService:
    repo = MagicMock()
    repo.get_residential_complex = AsyncMock(return_value=complex_)
    repo.city_exists = AsyncMock(return_value=city_exists)
    return ProjectService(repo)


LEVOBEREZHYE = {"id": 7, "city_id": 2, "name": "Левобережье", "is_active": True}


@pytest.mark.asyncio
async def test_city_is_taken_from_the_complex():
    service = _project_service(LEVOBEREZHYE)
    fields = await service._object_fields(ProjectUpdate(residential_complex_id=7))
    assert fields == {"residential_complex_id": 7, "object_city_id": 2}


@pytest.mark.asyncio
async def test_complex_in_another_city_is_refused():
    service = _project_service(LEVOBEREZHYE)
    with pytest.raises(ValidationError):
        await service._object_fields(ProjectUpdate(residential_complex_id=7, object_city_id=3))


@pytest.mark.asyncio
async def test_existing_city_must_match_new_complex():
    service = _project_service(LEVOBEREZHYE)
    with pytest.raises(ValidationError):
        await service._object_fields(
            ProjectUpdate(residential_complex_id=7), existing={"object_city_id": 3}
        )


@pytest.mark.asyncio
async def test_moving_city_away_from_kept_complex_is_refused():
    service = _project_service(LEVOBEREZHYE)
    with pytest.raises(ValidationError):
        await service._object_fields(
            ProjectUpdate(object_city_id=3),
            existing={"object_city_id": 2, "residential_complex_id": 7},
        )


@pytest.mark.asyncio
async def test_hidden_complex_cannot_be_picked_but_can_stay():
    hidden = {**LEVOBEREZHYE, "is_active": False}
    service = _project_service(hidden)
    with pytest.raises(ValidationError):
        await service._object_fields(ProjectUpdate(residential_complex_id=7))
    fields = await service._object_fields(
        ProjectUpdate(residential_complex_id=7, area_m2=72),
        existing={"residential_complex_id": 7, "object_city_id": 2},
    )
    assert fields["area_m2"] == Decimal("72")


@pytest.mark.asyncio
async def test_unknown_city_is_refused():
    service = _project_service(city_exists=False)
    with pytest.raises(ValidationError):
        await service._object_fields(ProjectCreate(name="x", type="design_project", object_city_id=99))


@pytest.mark.asyncio
async def test_null_clears_and_absent_is_untouched():
    service = _project_service()
    fields = await service._object_fields(ProjectAdminUpdate(area_m2=None, rooms_count=3))
    assert fields == {"area_m2": None, "rooms_count": 3}


@pytest.mark.asyncio
async def test_enums_and_area_are_stored_as_plain_values():
    service = _project_service()
    fields = await service._object_fields(
        ProjectUpdate(object_type="apartment", realization="realized", area_m2=93.25)
    )
    assert fields == {"object_type": "apartment", "realization": "realized", "area_m2": Decimal("93.2")}


def test_place_is_nested_and_area_is_a_number():
    row = _with_object_place(
        {
            "object_city_id": 2,
            "object_city_name": "Ростов-на-Дону",
            "residential_complex_id": None,
            "residential_complex_name": None,
            "area_m2": Decimal("93.0"),
        }
    )
    assert row["object_city"] == {"id": 2, "name": "Ростов-на-Дону"}
    assert row["residential_complex"] is None
    assert row["area_m2"] == 93.0
    assert "object_city_name" not in row


def test_all_project_reads_select_object_fields():
    source = (Path(__file__).resolve().parent.parent / "app" / "repositories" / "projects.py").read_text(
        encoding="utf-8"
    )
    assert source.count("LEFT JOIN mydb.residential_complexes rc ON rc.id = i.residential_complex_id") == 3


# --- Справочник ЖК -----------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "clean"),
    [("ЖК  Левобережье", "Левобережье"), ("ЖК «Вересаево»", "Вересаево"), (" Суворовский ", "Суворовский")],
)
def test_complex_name_is_cleaned(raw, clean):
    assert _clean_name(raw) == clean


def _rc_service(**repo_methods) -> ResidentialComplexService:
    repo = MagicMock()
    for name, value in repo_methods.items():
        setattr(repo, name, AsyncMock(**value) if isinstance(value, dict) else AsyncMock(return_value=value))
    return ResidentialComplexService(repo)


@pytest.mark.asyncio
async def test_duplicate_complex_is_conflict():
    service = _rc_service(city_exists=True, create={"side_effect": asyncpg.UniqueViolationError()})
    with pytest.raises(AlreadyExistsError):
        await service.create(ResidentialComplexCreate(city_id=2, name="Левобережье"))


@pytest.mark.asyncio
async def test_complex_with_projects_keeps_its_city():
    service = _rc_service(city_exists=True, get={"return_value": {"id": 7, "city_id": 2}}, count_projects=3)
    with pytest.raises(ValidationError):
        await service.update(7, ResidentialComplexUpdate(city_id=3))


@pytest.mark.asyncio
async def test_renaming_does_not_check_projects():
    service = _rc_service(update={"return_value": {"id": 7, "name": "Левобережье-2"}}, count_projects=3)
    await service.update(7, ResidentialComplexUpdate(name="ЖК Левобережье-2"))
    service.repo.update.assert_awaited_once_with(7, {"name": "Левобережье-2"})
    service.repo.count_projects.assert_not_awaited()


# --- Маршруты ----------------------------------------------------------------


def test_routes_are_mounted_and_not_shadowed():
    """/me/search-indexing должен стоять раньше /specialists/{ref}."""
    from app.main import app

    # Порядок путей в схеме — порядок регистрации маршрутов.
    flat = list(app.openapi()["paths"])
    assert "/api/v1/residential-complexes/" in flat
    me = flat.index("/api/v1/specialists/me/search-indexing")
    refs = [i for i, p in enumerate(flat) if p.startswith("/api/v1/specialists/{")]
    assert refs and me < min(refs)
