import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from catalog_importer.workers.pipeline import auto_apply

pytestmark = pytest.mark.asyncio


async def test_enqueue_apply_inserts_apply_job_and_enqueues(monkeypatch):
    inserted = {}

    async def fake_insert_job(pool, **kwargs):
        inserted.update(kwargs)

    monkeypatch.setattr(auto_apply.job_repo, "insert_job", fake_insert_job)
    enqueue_mock = AsyncMock()
    monkeypatch.setattr(auto_apply, "enqueue_import", enqueue_mock)

    feed_source_id = uuid.uuid4()
    validate_job = {
        "id": uuid.uuid4(),
        "company_id": 42,
        "importer_slug": "yml",
        "file_path": "var/imports/feed.yml",
        "source_filename": "feed.yml",
        "delete_missing": False,
        "feed_source_id": feed_source_id,
    }
    deps = SimpleNamespace(
        pool=AsyncMock(), redis=AsyncMock(), stream_name="catalog_import:imports"
    )

    new_job_id = await auto_apply.enqueue_apply(deps, validate_job)

    assert inserted["phase"] == "apply"
    assert inserted["importer_slug"] == "yml"
    assert inserted["file_path"] == "var/imports/feed.yml"
    assert inserted["parent_job_id"] == validate_job["id"]
    assert inserted["delete_missing"] is False
    assert inserted["feed_source_id"] == feed_source_id
    enqueue_mock.assert_awaited_once()
    kwargs = enqueue_mock.await_args.kwargs
    assert kwargs["phase"] == "apply"
    assert kwargs["job_id"] == str(new_job_id)
    assert kwargs["company_id"] == 42
