import asyncio
import threading
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import app.typesense.sync as ts_sync
from app.models.specialists import SpecialistSelfCreate
from app.services.specialists import SpecialistService


def _specialist_row(*, full_name: str, is_verified: bool) -> dict:
    return {
        "id": 7,
        "full_name": full_name,
        "about": None,
        "role": "expert",
        "experience_years": 3,
        "avatar_thumbnail": None,
        "is_active": True,
        "is_published": True,
        "is_verified": is_verified,
        "is_nationwide": False,
        "priority_rank": None,
        "company_name": None,
        "projects_count": 0,
        "specializations": [],
        "segments": [],
        "city_ids": [],
    }


class _AcquireContext:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _SerializedConnection:
    def __init__(self, pool):
        self.pool = pool

    async def fetchval(self, query, *args):
        if "pg_advisory_lock" in query and "unlock" not in query:
            await self.pool.advisory_lock.acquire()
            return True
        if "pg_advisory_unlock" in query:
            self.pool.advisory_lock.release()
            return True
        raise AssertionError(f"Неожиданный SQL: {query}")

    async def fetchrow(self, query, specialist_id):
        return await self.pool.fetchrow(query, specialist_id)


class _StatePool:
    def __init__(self, row: dict):
        self.row = row
        self.advisory_lock = asyncio.Lock()
        self.fetchrow_calls = 0

    def acquire(self):
        return _AcquireContext(_SerializedConnection(self))

    async def fetchrow(self, query, specialist_id):
        self.fetchrow_calls += 1
        return dict(self.row)


class _Documents:
    def __init__(
        self,
        state: dict,
        old_write_started: threading.Event,
        new_write_completed: threading.Event | None = None,
    ):
        self.state = state
        self.old_write_started = old_write_started
        self.new_write_completed = new_write_completed or threading.Event()

    def upsert(self, document):
        if document["full_name"] == "Старое имя":
            self.old_write_started.set()
            self.new_write_completed.wait(0.15)
        self.state["document"] = dict(document)
        if document["full_name"] == "Новое имя":
            self.new_write_completed.set()
        return document


class _Collections:
    def __init__(self, documents):
        self.documents = documents

    def __getitem__(self, name):
        assert name == "specialists"
        return type("Collection", (), {"documents": self.documents})()


class _Client:
    def __init__(self, documents):
        self.collections = _Collections(documents)


async def _independent_to_thread(function, *args):
    """Запускает каждый вызов в отдельном потоке, чтобы гонка была детерминированной."""
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    def run():
        try:
            result = function(*args)
        except BaseException as exc:
            loop.call_soon_threadsafe(future.set_exception, exc)
        else:
            loop.call_soon_threadsafe(future.set_result, result)

    threading.Thread(target=run, daemon=True).start()
    return await future


@pytest.mark.asyncio
async def test_concurrent_specialist_sync_cannot_overwrite_new_state(monkeypatch):
    pool = _StatePool(_specialist_row(full_name="Старое имя", is_verified=False))
    indexed = {}
    old_write_started = threading.Event()
    new_write_completed = threading.Event()
    client = _Client(_Documents(indexed, old_write_started, new_write_completed))
    monkeypatch.setattr(ts_sync, "get_typesense_client", lambda: client)
    monkeypatch.setattr(ts_sync.asyncio, "to_thread", _independent_to_thread)

    first = asyncio.create_task(ts_sync.fetch_and_upsert_specialist(pool, 7))
    await asyncio.to_thread(old_write_started.wait, 1)

    pool.row = _specialist_row(full_name="Новое имя", is_verified=True)
    second = asyncio.create_task(ts_sync.fetch_and_upsert_specialist(pool, 7))
    await asyncio.gather(first, second)

    assert indexed["document"]["full_name"] == "Новое имя"
    assert indexed["document"]["is_public"] is True


class _FlakyPool(_StatePool):
    async def fetchrow(self, query, specialist_id):
        self.fetchrow_calls += 1
        if self.fetchrow_calls == 1:
            raise RuntimeError("временная ошибка PostgreSQL")
        return dict(self.row)


@pytest.mark.asyncio
async def test_specialist_sync_retries_transient_failure(monkeypatch):
    pool = _FlakyPool(_specialist_row(full_name="Новое имя", is_verified=True))
    indexed = {}
    client = _Client(_Documents(indexed, threading.Event()))
    monkeypatch.setattr(ts_sync, "get_typesense_client", lambda: client)

    result = await ts_sync.fetch_and_upsert_specialist(pool, 7)

    assert result is True
    assert pool.fetchrow_calls == 2
    assert indexed["document"]["full_name"] == "Новое имя"
@pytest.mark.asyncio
async def test_create_my_profile_resyncs_project_visibility():
    pool = MagicMock()
    repo = MagicMock()
    repo.pool = pool
    repo.get_by_user_id = AsyncMock(return_value={"id": 7})
    repo.update_specialist = AsyncMock(return_value={"id": 7, "is_published": True})
    service = SpecialistService(repo)

    def close_task(coroutine):
        coroutine.close()
        return MagicMock()

    with (
        patch("app.services.specialists.ts_sync.schedule", side_effect=close_task),
        patch(
            "app.services.specialists.ts_sync.fetch_and_upsert_specialist",
            new_callable=AsyncMock,
        ) as sync_specialist,
        patch(
            "app.services.specialists.ts_sync.resync_specialist_projects",
            new_callable=AsyncMock,
        ) as sync_projects,
    ):
        await service.create_my_profile(
            42,
            SpecialistSelfCreate(full_name="Иван", experience_years=5),
        )

    sync_specialist.assert_called_once_with(pool, 7)
    sync_projects.assert_called_once_with(pool, 7)

@pytest.mark.asyncio
async def test_schedule_keeps_task_until_completion():
    release = asyncio.Event()

    async def wait_for_release():
        await release.wait()

    task = ts_sync.schedule(wait_for_release(), name="test-typesense-task")
    assert task in ts_sync._background_tasks

    release.set()
    await task
    await asyncio.sleep(0)

    assert task not in ts_sync._background_tasks


@pytest.mark.asyncio
async def test_reconcile_specialists_syncs_all_current_ids():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[{"id": 3}, {"id": 7}])

    with patch.object(
        ts_sync,
        "fetch_and_upsert_specialists",
        new_callable=AsyncMock,
    ) as sync_many:
        sync_many.return_value = (2, 0)
        count = await ts_sync.reconcile_specialists(pool)

    assert count == 2
    sync_many.assert_awaited_once_with(pool, [3, 7])
