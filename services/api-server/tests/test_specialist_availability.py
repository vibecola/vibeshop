"""Занятость мастера: расчёт состояния, запись статуса, документ индекса."""

import os
import sys
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError as PydanticValidationError

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.exceptions import ForbiddenError, SpecialistNotFound
from app.models.specialists import AvailabilityStatus, AvailabilityUpdate
from app.services.specialists import SpecialistService, availability_view
from app.typesense.indexer import specialist_to_doc
from app.utils.availability import effective_availability, moscow_today

TODAY = date(2026, 10, 6)


def _at(day: date, hour: int = 12) -> datetime:
    """Момент в этот день по Москве (UTC+3)."""
    return datetime(day.year, day.month, day.day, hour - 3, tzinfo=UTC)


# --- Формула состояния -------------------------------------------------------


@pytest.mark.parametrize(
    ("days_ago", "state", "rank"),
    [
        (0, "available", 0),
        (14, "available", 0),
        (15, "unconfirmed", 2),
    ],
)
def test_available_lives_fourteen_days(days_ago, state, rank):
    result = effective_availability(
        "available", None, _at(TODAY - timedelta(days=days_ago)), today=TODAY
    )
    assert (result.state, result.rank) == (state, rank)


def test_available_never_confirmed_is_unconfirmed():
    """Мастер, который статус не ставил: DEFAULT 'available' без подтверждения."""
    result = effective_availability("available", None, None, today=TODAY)
    assert result.state == "unconfirmed"
    assert result.confirm_by is None


def test_confirm_by_is_the_last_day_it_holds():
    result = effective_availability("available", None, _at(TODAY), today=TODAY)
    assert result.confirm_by == TODAY + timedelta(days=14)


@pytest.mark.parametrize(
    ("offset", "state", "rank"),
    [
        (-1, "unconfirmed", 2),  # дата прошла — сами свободным не делаем
        (0, "busy_soon", 1),  # «занят до 6-го» шестого числа — ещё правда
        (14, "busy_soon", 1),
        (15, "busy", 3),
    ],
)
def test_busy_until_boundaries(offset, state, rank):
    result = effective_availability(
        "busy", TODAY + timedelta(days=offset), _at(TODAY - timedelta(days=30)), today=TODAY
    )
    assert (result.state, result.rank) == (state, rank)


def test_not_accepting_is_last():
    result = effective_availability("not_accepting", None, _at(TODAY), today=TODAY)
    assert (result.state, result.rank) == ("not_accepting", 4)


def test_unknown_status_does_not_break_indexing():
    """Строка без статуса (чтение до миграции) читается как «не подтверждён»."""
    assert effective_availability(None, None, None, today=TODAY).state == "unconfirmed"


def test_day_is_cut_in_moscow():
    """23:30 UTC — в Москве уже следующий день."""
    assert moscow_today(datetime(2026, 10, 5, 23, 30, tzinfo=UTC)) == TODAY
    # Подтвердил в 23:30 UTC 5-го = 6-го по Москве: срок считается от 6-го.
    confirmed = datetime(2026, 10, 5, 23, 30, tzinfo=UTC)
    result = effective_availability("available", None, confirmed, today=TODAY)
    assert result.confirm_by == TODAY + timedelta(days=14)


# --- Тело запроса ------------------------------------------------------------


def test_busy_requires_date():
    with pytest.raises(PydanticValidationError):
        AvailabilityUpdate(status="busy")


def test_busy_date_in_the_past_is_refused():
    with pytest.raises(PydanticValidationError):
        AvailabilityUpdate(status="busy", busy_until=moscow_today() - timedelta(days=1))


def test_busy_date_beyond_a_year_is_refused():
    with pytest.raises(PydanticValidationError):
        AvailabilityUpdate(status="busy", busy_until=moscow_today() + timedelta(days=366))


def test_date_is_dropped_for_other_statuses():
    """Хвост от прежнего выбора не мешает сменить статус."""
    body = AvailabilityUpdate(status="available", busy_until=moscow_today() + timedelta(days=3))
    assert body.busy_until is None


# --- Сервис ------------------------------------------------------------------


def _service(specialist: dict | None, saved: dict | None = None) -> SpecialistService:
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_user_id = AsyncMock(return_value=specialist)
    repo.set_availability = AsyncMock(return_value=saved)
    return SpecialistService(repo)


MASTER = {
    "id": 10,
    "role": "master",
    "availability_status": "available",
    "busy_until": None,
    "availability_confirmed_at": None,
}


@pytest.mark.asyncio
async def test_expert_cannot_set_availability():
    service = _service({**MASTER, "role": "expert"})
    with pytest.raises(ForbiddenError):
        await service.set_my_availability(1, AvailabilityUpdate(status="available"))
    service.repo.set_availability.assert_not_awaited()


@pytest.mark.asyncio
async def test_no_profile_is_not_found():
    service = _service(None)
    with pytest.raises(SpecialistNotFound):
        await service.set_my_availability(1, AvailabilityUpdate(status="available"))


@pytest.mark.asyncio
async def test_confirming_the_same_status_is_not_logged():
    """Повтор «свободен» двигает подтверждение, но в журнал не идёт."""
    saved = {
        "availability_status": "available",
        "busy_until": None,
        "availability_confirmed_at": datetime.now(UTC),
    }
    service = _service(dict(MASTER), saved)
    with (
        patch("app.services.specialists.record_user_activity", AsyncMock()) as journal,
        patch("app.services.specialists.ts_sync") as ts_sync,
    ):
        result = await service.set_my_availability(1, AvailabilityUpdate(status="available"))

    service.repo.set_availability.assert_awaited_once_with(10, "available", None)
    journal.assert_not_awaited()
    ts_sync.schedule.assert_called_once()
    assert result["state"] == "available"
    assert result["confirm_by"] == moscow_today() + timedelta(days=14)


@pytest.mark.asyncio
async def test_changing_status_is_logged():
    until = moscow_today() + timedelta(days=5)
    saved = {
        "availability_status": "busy",
        "busy_until": until,
        "availability_confirmed_at": datetime.now(UTC),
    }
    service = _service(dict(MASTER), saved)
    with (
        patch("app.services.specialists.record_user_activity", AsyncMock()) as journal,
        patch("app.services.specialists.ts_sync"),
    ):
        result = await service.set_my_availability(
            1, AvailabilityUpdate(status=AvailabilityStatus.BUSY, busy_until=until)
        )

    journal.assert_awaited_once()
    assert set(journal.await_args.kwargs["metadata"]["fields"]) == {
        "availability_status",
        "busy_until",
    }
    assert result["state"] == "busy_soon"
    assert result["busy_until"] == until


# --- Ответ API и документ индекса ---------------------------------------------


def test_public_view_hides_when_the_master_confirmed():
    row = {**MASTER, "availability_confirmed_at": datetime.now(UTC)}
    assert availability_view(row, private=False) == {
        "state": "available",
        "status": "available",
        "busy_until": None,
        "confirmed_at": None,
        "confirm_by": None,
    }
    assert availability_view(row, private=True)["confirmed_at"] is not None


def test_expert_has_no_availability():
    assert availability_view({**MASTER, "role": "expert"}, private=True) is None


def test_expert_document_sorts_neutrally():
    doc = specialist_to_doc(
        {"id": 1, "is_active": True, "role": "expert", "availability_status": "not_accepting"}, []
    )
    assert doc["availability_rank"] == 0
    assert "availability_state" not in doc


def test_master_document_carries_rank_state_and_date():
    until = moscow_today() + timedelta(days=3)
    doc = specialist_to_doc(
        {
            "id": 1,
            "is_active": True,
            "role": "master",
            "availability_status": "busy",
            "busy_until": until,
        },
        [],
    )
    assert doc["availability_rank"] == 1
    assert doc["availability_state"] == "busy_soon"
    # Полночь по Москве этого дня — не UTC, иначе дата на карточке съедет на сутки.
    assert datetime.fromtimestamp(doc["busy_until"], UTC) == datetime(
        until.year, until.month, until.day, tzinfo=UTC
    ) - timedelta(hours=3)


def test_both_index_queries_select_availability():
    """Синк и реиндекс — два запроса; забытый оставил бы всех «не подтверждёнными»."""
    import app.typesense.reindex as reindex
    import app.typesense.sync as sync

    for query in (sync._SPECIALIST_QUERY, reindex._SPECIALISTS_QUERY):
        for column in ("s.availability_status", "s.busy_until", "s.availability_confirmed_at"):
            assert query.count(column) == 2, column  # SELECT и GROUP BY
