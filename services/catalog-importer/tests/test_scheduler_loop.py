import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from catalog_importer.workers import scheduler

pytestmark = pytest.mark.asyncio


class _FakeAcquire:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc):
        return False


def _deps(conn) -> SimpleNamespace:
    pool = SimpleNamespace(acquire=lambda: _FakeAcquire(conn))
    return SimpleNamespace(pool=pool, scheduler_tick_s=60)


def _patch_common(monkeypatch, *, sources, sets_shutdown_event):
    """Патчит due_for_sync/tick и заставляет _sleep завершать цикл (1 проход)."""
    due = AsyncMock(return_value=sources)
    tick = AsyncMock()
    monkeypatch.setattr(scheduler.feed_sources, "due_for_sync", due)
    monkeypatch.setattr(scheduler, "tick_feed_source", tick)
    monkeypatch.setattr(
        scheduler.feed_sources, "requeue_interrupted_downloads", AsyncMock(return_value=0)
    )

    async def fake_sleep(event, timeout):
        event.set()

    if sets_shutdown_event:
        monkeypatch.setattr(scheduler, "_sleep_until_shutdown", fake_sleep)
    return due, tick


async def test_run_scheduler_processes_due_when_leader(monkeypatch):
    conn = AsyncMock()
    monkeypatch.setattr(
        scheduler.advisory_lock, "try_session_advisory_lock", AsyncMock(return_value=True)
    )
    unlock = AsyncMock()
    monkeypatch.setattr(scheduler.advisory_lock, "session_advisory_unlock", unlock)
    due, tick = _patch_common(monkeypatch, sources=[{"id": 1}, {"id": 2}], sets_shutdown_event=True)

    event = asyncio.Event()
    await scheduler.run_scheduler(_deps(conn), event)

    due.assert_awaited()
    assert tick.await_count == 2
    unlock.assert_awaited_once()


async def test_new_leader_requeues_downloads_the_old_one_left(monkeypatch):
    """Всё, что числится `downloading` в момент взятия лока, качал прежний лидер."""
    monkeypatch.setattr(
        scheduler.advisory_lock, "try_session_advisory_lock", AsyncMock(return_value=True)
    )
    monkeypatch.setattr(scheduler.advisory_lock, "session_advisory_unlock", AsyncMock())
    _patch_common(monkeypatch, sources=[], sets_shutdown_event=True)
    requeue = AsyncMock(return_value=2)
    monkeypatch.setattr(scheduler.feed_sources, "requeue_interrupted_downloads", requeue)

    deps = _deps(AsyncMock())
    await scheduler.run_scheduler(deps, asyncio.Event())

    requeue.assert_awaited_once_with(deps.pool)


async def test_non_leader_does_not_touch_downloads(monkeypatch):
    """Не-лидер не знает, чьё скачивание идёт: живой лидер может качать прямо сейчас."""
    monkeypatch.setattr(
        scheduler.advisory_lock, "try_session_advisory_lock", AsyncMock(return_value=False)
    )
    monkeypatch.setattr(scheduler.advisory_lock, "session_advisory_unlock", AsyncMock())
    _patch_common(monkeypatch, sources=[], sets_shutdown_event=True)
    requeue = AsyncMock(return_value=0)
    monkeypatch.setattr(scheduler.feed_sources, "requeue_interrupted_downloads", requeue)

    await scheduler.run_scheduler(_deps(AsyncMock()), asyncio.Event())

    requeue.assert_not_awaited()


async def test_run_scheduler_skips_when_not_leader(monkeypatch):
    conn = AsyncMock()
    monkeypatch.setattr(
        scheduler.advisory_lock,
        "try_session_advisory_lock",
        AsyncMock(return_value=False),
    )
    unlock = AsyncMock()
    monkeypatch.setattr(scheduler.advisory_lock, "session_advisory_unlock", unlock)
    due, tick = _patch_common(monkeypatch, sources=[{"id": 1}], sets_shutdown_event=True)

    event = asyncio.Event()
    await scheduler.run_scheduler(_deps(conn), event)

    due.assert_not_awaited()
    tick.assert_not_awaited()
    unlock.assert_not_awaited()  # лок не брали — не освобождаем


async def test_run_scheduler_respects_preset_shutdown(monkeypatch):
    conn = AsyncMock()
    try_lock = AsyncMock(return_value=True)
    monkeypatch.setattr(scheduler.advisory_lock, "try_session_advisory_lock", try_lock)
    monkeypatch.setattr(scheduler.advisory_lock, "session_advisory_unlock", AsyncMock())
    due, tick = _patch_common(monkeypatch, sources=[{"id": 1}], sets_shutdown_event=False)

    event = asyncio.Event()
    event.set()  # уже остановлены до входа в цикл
    await scheduler.run_scheduler(_deps(conn), event)

    due.assert_not_awaited()
    tick.assert_not_awaited()
