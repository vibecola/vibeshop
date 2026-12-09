import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from catalog_importer.workers.pipeline import apply

pytestmark = pytest.mark.asyncio


async def test_update_feed_source_after_apply_ok(monkeypatch):
    feed_source_id = uuid.uuid4()
    job_id = uuid.uuid4()

    monkeypatch.setattr(
        apply.job_repo, "get_job", AsyncMock(return_value={"id": job_id, "status": "done"})
    )
    monkeypatch.setattr(apply.feed_sources, "get", AsyncMock(return_value={"interval_hours": 6}))
    mark = AsyncMock()
    monkeypatch.setattr(apply.feed_sources, "mark_synced", mark)

    deps = SimpleNamespace(pool=AsyncMock())
    await apply._update_feed_source_after_apply(
        deps, {"id": job_id, "feed_source_id": feed_source_id}
    )

    mark.assert_awaited_once()
    kwargs = mark.await_args.kwargs
    assert kwargs["status"] == "ok"
    assert kwargs["job_id"] == job_id
    assert kwargs["interval_hours"] == 6


async def test_update_feed_source_after_apply_failed(monkeypatch):
    feed_source_id = uuid.uuid4()
    job_id = uuid.uuid4()

    monkeypatch.setattr(
        apply.job_repo,
        "get_job",
        AsyncMock(return_value={"id": job_id, "status": "failed", "error_text": "boom"}),
    )
    monkeypatch.setattr(apply.feed_sources, "get", AsyncMock(return_value={"interval_hours": 3}))
    mark = AsyncMock()
    monkeypatch.setattr(apply.feed_sources, "mark_synced", mark)

    deps = SimpleNamespace(pool=AsyncMock())
    await apply._update_feed_source_after_apply(
        deps, {"id": job_id, "feed_source_id": feed_source_id}
    )

    kwargs = mark.await_args.kwargs
    assert kwargs["status"] == "failed"
    assert kwargs["error"] == "boom"


async def test_update_feed_source_skipped_without_feed_source_id(monkeypatch):
    mark = AsyncMock()
    monkeypatch.setattr(apply.feed_sources, "mark_synced", mark)
    get_job = AsyncMock()
    monkeypatch.setattr(apply.job_repo, "get_job", get_job)

    deps = SimpleNamespace(pool=AsyncMock())
    await apply._update_feed_source_after_apply(deps, {"id": uuid.uuid4()})

    mark.assert_not_awaited()
    get_job.assert_not_awaited()
