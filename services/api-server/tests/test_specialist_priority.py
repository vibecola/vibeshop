import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.typesense.sync as ts_sync
from app.exceptions import ValidationError
from app.models.specialists import SpecialistRole, SpecialistUpdate
from app.repositories.specialists import (
    PriorityRankUpdateResult,
    SpecialistRepository,
)
from app.routers.specialists import get_specialist_service, router
from app.services.specialists import SpecialistService
from app.utils import security


class _AsyncContextManager:
    def __init__(self, value):
        self.value = value

    async def __aenter__(self):
        return self.value

    async def __aexit__(self, exc_type, exc, traceback):
        return False


class _PriorityConnection:
    def __init__(
        self,
        *,
        candidates: list[dict] | None = None,
        cleared: list[dict] | None = None,
        ranked: list[dict] | None = None,
    ):
        self.candidates = candidates or []
        self.cleared = cleared or []
        self.ranked = ranked or []
        self.execute_calls: list[tuple[str, tuple]] = []
        self.fetch_calls: list[tuple[str, tuple]] = []

    def transaction(self):
        return _AsyncContextManager(self)

    async def execute(self, query: str, *args):
        self.execute_calls.append((query, args))
        return "SELECT 1"

    async def fetch(self, query: str, *args):
        self.fetch_calls.append((query, args))
        normalized = " ".join(query.lower().split())
        if normalized.startswith("select id, role"):
            return self.candidates
        if "set priority_rank = null" in normalized:
            return self.cleared
        if "from unnest" in normalized:
            return self.ranked
        raise AssertionError(f"Неожиданный SQL в тесте: {normalized}")


class _PriorityPool:
    def __init__(self, connection: _PriorityConnection):
        self.connection = connection

    def acquire(self):
        return _AsyncContextManager(self.connection)


@pytest.fixture
def priority_api():
    service = MagicMock(spec=SpecialistService)
    service.set_priority = AsyncMock()

    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_specialist_service] = lambda: service
    application.dependency_overrides[security.get_current_user] = lambda: {
        "id": 1,
        "user_type": "admin",
    }

    with TestClient(application) as client:
        yield client, service


def test_role_scoped_priority_migration_contract():
    migration = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "126_role_scoped_specialist_priority.sql"
    )
    normalized = " ".join(migration.read_text(encoding="utf-8").lower().split())

    assert "partition by role" in normalized
    assert "create unique index" in normalized
    assert "(role, priority_rank)" in normalized
    assert "priority_rank is not null" in normalized
    assert "deleted_at is null" in normalized


@pytest.mark.asyncio
async def test_repository_replaces_only_requested_role():
    connection = _PriorityConnection(
        candidates=[{"id": 12, "role": "expert"}, {"id": 5, "role": "expert"}],
        cleared=[{"id": 3}, {"id": 12}],
        ranked=[{"id": 12}, {"id": 5}],
    )
    repo = SpecialistRepository(_PriorityPool(connection))

    result = await repo.set_priority_ranks("expert", [12, 5])

    assert set(result.affected_ids) == {3, 5, 12}
    assert len(connection.execute_calls) == 1
    clear_sql, clear_args = connection.fetch_calls[-2]
    rank_sql, rank_args = connection.fetch_calls[-1]
    assert "role = $1" in clear_sql
    assert "s.role = $1" in rank_sql
    assert clear_args == ("expert",)
    assert rank_args == ("expert", [12, 5])


@pytest.mark.asyncio
async def test_repository_rejects_missing_and_wrong_role_before_updates():
    connection = _PriorityConnection(candidates=[{"id": 12, "role": "master"}])
    repo = SpecialistRepository(_PriorityPool(connection))

    result = await repo.set_priority_ranks("expert", [12, 99])

    assert result.missing_ids == [99]
    assert result.wrong_role_ids == [12]
    assert result.affected_ids == []
    assert len(connection.fetch_calls) == 1


@pytest.mark.asyncio
async def test_repository_empty_list_clears_only_requested_role():
    connection = _PriorityConnection(cleared=[{"id": 8}])
    repo = SpecialistRepository(_PriorityPool(connection))

    result = await repo.set_priority_ranks("master", [])

    assert result.affected_ids == [8]
    assert len(connection.fetch_calls) == 2
    clear_sql, clear_args = connection.fetch_calls[-1]
    assert "role = $1" in clear_sql
    assert clear_args == ("master",)


@pytest.mark.asyncio
async def test_service_rejects_duplicate_priority_ids():
    repo = MagicMock()
    repo.set_priority_ranks = AsyncMock()
    service = SpecialistService(repo)

    with pytest.raises(ValidationError, match="повторяющиеся ID"):
        await service.set_priority("expert", [12, 12])

    repo.set_priority_ranks.assert_not_awaited()


@pytest.mark.asyncio
async def test_service_passes_role_and_schedules_one_sync_task():
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.set_priority_ranks = AsyncMock(
        return_value=PriorityRankUpdateResult([3, 5, 12], [], [])
    )
    service = SpecialistService(repo)
    scheduled = []

    def capture_task(coroutine):
        scheduled.append(coroutine)
        coroutine.close()
        return MagicMock()

    with patch("app.services.specialists.ts_sync.schedule", side_effect=capture_task):
        await service.set_priority("expert", [12, 5])

    repo.set_priority_ranks.assert_awaited_once_with("expert", [12, 5])
    assert len(scheduled) == 1


@pytest.mark.asyncio
async def test_service_turns_repository_validation_into_business_error():
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.set_priority_ranks = AsyncMock(
        return_value=PriorityRankUpdateResult([], [99], [12])
    )
    service = SpecialistService(repo)

    with pytest.raises(ValidationError) as exc_info:
        await service.set_priority("expert", [12, 99])

    message = str(exc_info.value)
    assert "99" in message
    assert "12" in message
    assert "expert" in message


@pytest.mark.asyncio
async def test_role_change_clears_existing_priority_rank():
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_id = AsyncMock(
        return_value={"id": 7, "role": "expert", "priority_rank": 2}
    )
    repo.update_specialist = AsyncMock(
        return_value={"id": 7, "role": "master", "priority_rank": None}
    )
    service = SpecialistService(repo)

    def close_task(coroutine):
        coroutine.close()
        return MagicMock()

    with patch("app.services.specialists.ts_sync.schedule", side_effect=close_task):
        await service.update_specialist(7, SpecialistUpdate(role="master"))

    fields = repo.update_specialist.await_args.args[1]
    assert fields == {"role": SpecialistRole.MASTER, "priority_rank": None}


@pytest.mark.asyncio
async def test_repeating_same_role_keeps_existing_priority_rank():
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_id = AsyncMock(
        return_value={"id": 7, "role": "expert", "priority_rank": 2}
    )
    repo.update_specialist = AsyncMock(
        return_value={"id": 7, "role": "expert", "priority_rank": 2}
    )
    service = SpecialistService(repo)

    def close_task(coroutine):
        coroutine.close()
        return MagicMock()

    with patch("app.services.specialists.ts_sync.schedule", side_effect=close_task):
        await service.update_specialist(7, SpecialistUpdate(role="expert"))

    fields = repo.update_specialist.await_args.args[1]
    assert fields == {"role": SpecialistRole.EXPERT}


@pytest.mark.asyncio
async def test_batched_typesense_sync_deduplicates_and_bounds_concurrency(monkeypatch):
    active = 0
    max_active = 0
    synchronized_ids: list[int] = []

    async def fake_sync(pool, specialist_id):
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0)
        synchronized_ids.append(specialist_id)
        active -= 1
        return True

    monkeypatch.setattr(ts_sync, "fetch_and_upsert_specialist", fake_sync)

    await ts_sync.fetch_and_upsert_specialists(
        MagicMock(),
        [1, 2, 3, 2, 4, 5],
        batch_size=2,
    )

    assert synchronized_ids == [1, 2, 3, 4, 5]
    assert max_active <= 2


def test_priority_endpoint_passes_required_role(priority_api):
    client, service = priority_api

    response = client.put(
        "/specialists/priority?role=expert",
        json={"ids": [12, 5]},
    )

    assert response.status_code == 204
    service.set_priority.assert_awaited_once_with("expert", [12, 5])


def test_priority_endpoint_requires_role(priority_api):
    client, service = priority_api

    response = client.put("/specialists/priority", json={"ids": [12, 5]})

    assert response.status_code == 422
    service.set_priority.assert_not_awaited()


def test_priority_endpoint_rejects_unknown_role(priority_api):
    client, service = priority_api

    response = client.put(
        "/specialists/priority?role=designer",
        json={"ids": [12, 5]},
    )

    assert response.status_code == 422
    service.set_priority.assert_not_awaited()


def test_priority_endpoint_returns_validation_error(priority_api):
    client, service = priority_api
    service.set_priority.side_effect = ValidationError(
        "Специалисты с ID 12 не относятся к роли expert"
    )

    response = client.put(
        "/specialists/priority?role=expert",
        json={"ids": [12]},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "Специалисты с ID 12 не относятся к роли expert"
    )
