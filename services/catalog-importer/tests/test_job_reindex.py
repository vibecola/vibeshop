"""Переиндексация поиска по итогам задачи: одна на задачу, только изменённые товары."""

import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

import httpx
import pytest

from catalog_importer.clients.api_server import ApiServerClient
from catalog_importer.services import job_reindex
from catalog_importer.services.jobs import get_job


class _Api:
    def __init__(self, *, fail: bool = False, mode: str = "targeted"):
        self.calls: list[dict] = []
        self.fail = fail
        self.mode = mode

    async def reindex_products(self, company_id, product_ids, *, full=False, **kw):
        self.calls.append(
            {"company_id": company_id, "ids": list(product_ids), "full": full, **kw}
        )
        if self.fail:
            raise RuntimeError("api-server недоступен")
        return {"mode": self.mode, "products": len(product_ids)}


async def _rows(pg_pool, job_id) -> list[int]:
    rows = await pg_pool.fetch(
        "SELECT product_id FROM catalog_import.job_changed_products"
        " WHERE job_id = $1 ORDER BY product_id",
        job_id,
    )
    return [r["product_id"] for r in rows]


def test_changed_from_upsert_takes_only_changed_writes() -> None:
    results = {
        "A": {"status": "created", "product_id": 1, "changed": True},
        "B": {"status": "updated", "product_id": 2, "changed": False},
        "C": {"status": "updated", "product_id": 3, "changed": True},
        # api-server до признака `changed`: записанное считается изменённым.
        "D": {"status": "updated", "product_id": 4},
        "E": {"status": "error", "product_id": None, "errors": ["нет цены"]},
        "F": {"status": "ok", "product_id": None},
    }
    assert job_reindex.changed_from_upsert(results) == [1, 3, 4]


@pytest.mark.asyncio
async def test_reindex_job_sends_the_set_once_and_clears_it(
    pg_pool, insert_job, fresh_company_id
) -> None:
    job_id = await insert_job(company_id=fresh_company_id, phase="apply", status="done")
    await job_reindex.remember_changed(pg_pool, job_id, [5, 3, None, 5])
    await job_reindex.remember_changed(pg_pool, job_id, [3, 9])
    api = _Api()

    summary = await job_reindex.reindex_job(
        pg_pool, api, job_id=job_id, company_id=fresh_company_id, feed_source_id=4
    )

    assert api.calls == [{
        "company_id": fresh_company_id, "ids": [3, 5, 9], "full": False,
        # Итога apply у задачи нет — пересчёт рангов на всякий случай.
        "rerank": True,
        "job_id": job_id, "feed_source_id": 4,
    }]
    assert summary == {"called": True, "mode": "targeted", "products": 3, "rerank": True}
    assert await _rows(pg_pool, job_id) == []
    assert (await get_job(pg_pool, job_id))["stats"]["reindex"] == summary

    # Повторная доставка той же задачи: список пуст, итог не затирается.
    again = await job_reindex.reindex_job(
        pg_pool, api, job_id=job_id, company_id=fresh_company_id
    )
    assert again == {"called": False, "reason": "no_changes"}
    assert len(api.calls) == 1
    assert (await get_job(pg_pool, job_id))["stats"]["reindex"] == summary


@pytest.mark.asyncio
async def test_reindex_job_without_changes_calls_nothing(
    pg_pool, insert_job, fresh_company_id
) -> None:
    job_id = await insert_job(company_id=fresh_company_id, phase="apply", status="done")
    api = _Api()

    summary = await job_reindex.reindex_job(
        pg_pool, api, job_id=job_id, company_id=fresh_company_id
    )

    assert api.calls == []
    assert (await get_job(pg_pool, job_id))["stats"]["reindex"] == summary == {
        "called": False, "reason": "no_changes",
    }


@pytest.mark.asyncio
async def test_failed_reindex_keeps_the_set(pg_pool, insert_job, fresh_company_id) -> None:
    """Не принятый список остаётся — повторная доставка задачи отправит его снова."""
    job_id = await insert_job(company_id=fresh_company_id, phase="apply", status="done")
    await job_reindex.remember_changed(pg_pool, job_id, [7])

    summary = await job_reindex.reindex_job(
        pg_pool, _Api(fail=True), job_id=job_id, company_id=fresh_company_id
    )

    assert summary == {"called": True, "ok": False, "products": 1}
    assert await _rows(pg_pool, job_id) == [7]

    api = _Api()
    await job_reindex.reindex_job(pg_pool, api, job_id=job_id, company_id=fresh_company_id)
    assert api.calls[0]["ids"] == [7]
    assert await _rows(pg_pool, job_id) == []


@pytest.mark.asyncio
async def test_a_huge_set_asks_for_a_full_pass(
    pg_pool, insert_job, fresh_company_id, monkeypatch
) -> None:
    monkeypatch.setattr(job_reindex, "MAX_REINDEX_IDS", 2)
    job_id = await insert_job(company_id=fresh_company_id, phase="apply", status="done")
    await job_reindex.remember_changed(pg_pool, job_id, [1, 2, 3])
    api = _Api(mode="full")

    await job_reindex.reindex_job(pg_pool, api, job_id=job_id, company_id=fresh_company_id)

    assert api.calls[0]["ids"] == []
    assert api.calls[0]["full"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("phase", "status", "expected_calls"),
    [
        ("apply", "done", 1),
        ("apply", "failed", 1),
        ("apply", "cancelled", 1),
        # Фото ещё качаются или задача в работе — её конец попросит сам.
        ("apply", "downloading_images", 0),
        ("apply", "running", 0),
        ("validate", "done", 0),
    ],
)
async def test_reindex_if_finished_only_for_finished_apply_jobs(
    pg_pool, insert_job, fresh_company_id, phase, status, expected_calls
) -> None:
    job_id = await insert_job(company_id=fresh_company_id, phase=phase, status=status)
    await job_reindex.remember_changed(pg_pool, job_id, [1])
    api = _Api()

    await job_reindex.reindex_if_finished(pg_pool, api, await get_job(pg_pool, job_id))

    assert len(api.calls) == expected_calls


# ── раннер: упавшая apply-задача ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_runner_reindexes_what_a_crashed_apply_wrote(
    pg_pool, redis_client, insert_job, fresh_company_id
) -> None:
    from catalog_importer.workers.runner import process_message
    from catalog_importer.workers.stream_consumer import Message

    job_id = await insert_job(company_id=fresh_company_id, phase="apply")
    api = _Api()
    deps = SimpleNamespace(
        pool=pg_pool, redis=redis_client, stream_name="test:reindex", consumer_group="g",
        lease_ttl_s=120, heartbeat_s=40, max_attempts=3, api=api,
    )

    async def crash(d, job):
        await job_reindex.remember_changed(d.pool, job["id"], [11, 12])
        raise ValueError("битый батч")

    message = Message(id="1-0", fields={"job_id": str(job_id), "phase": "apply"})
    with patch("catalog_importer.workers.runner.run_apply", side_effect=crash):
        await process_message(deps, consumer_id="w1", message=message)

    assert (await get_job(pg_pool, job_id))["status"] == "failed"
    assert [c["ids"] for c in api.calls] == [[11, 12]]


# ── воркер фото: что считается изменением ───────────────────────────────────


def _summary(**overrides) -> dict:
    return {
        "total": 1, "pending": 0, "running": 0, "done": 1, "failed": 0,
        "uploaded": 1, "attached": 0, "publish_requested": 0,
        "publish_after_upload": True, "product_created": False, **overrides,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("attach_response", "publish_response", "remembered"),
    [
        # Набор фото заменён — товар в списке.
        ({"changed_product_ids": [42]}, {"published": True, "changed": False}, 1),
        # Набор тот же, публикация уже стояла — документ не поменялся.
        ({"changed_product_ids": []}, {"published": True, "changed": False}, 0),
        # Набор тот же, публикацию включил этот вызов.
        ({"changed_product_ids": []}, {"published": True, "changed": True}, 1),
        # api-server до признаков: прикрепление и публикация — изменения.
        # Товар один, поэтому и строка одна.
        ({"ok": True}, {"published": True}, 1),
        ({"ok": True}, {"published": False}, 1),
    ],
)
async def test_image_completion_remembers_only_changed_products(
    attach_response, publish_response, remembered
) -> None:
    from catalog_importer.workers import image_runner

    db = object()
    pool = object()
    deps = SimpleNamespace(
        pool=pool,
        api=SimpleNamespace(
            attach_import_images=AsyncMock(return_value=attach_response),
            publish_import_product_if_ready=AsyncMock(return_value=publish_response),
        ),
    )
    task = {"job_id": "00000000-0000-0000-0000-00000000000a", "company_id": 1, "product_id": 42}

    with (
        patch.object(image_runner.image_tasks, "product_uploaded_images",
                     AsyncMock(return_value=[{"uploaded_url": "u", "thumbnail_url": None}])),
        patch.object(image_runner.image_tasks, "product_image_task_summary",
                     AsyncMock(return_value=_summary())),
        patch.object(image_runner.image_tasks, "mark_product_image_tasks_attached",
                     AsyncMock(return_value=True)),
        patch.object(image_runner.image_tasks, "mark_product_image_tasks_publish_requested",
                     AsyncMock(return_value=True)),
        patch.object(image_runner, "_completion_lock", _lock_yielding(db)),
        patch.object(image_runner, "_finish_job_if_images_complete", AsyncMock()),
        patch.object(image_runner.job_reindex, "remember_changed", AsyncMock()) as remember,
    ):
        await image_runner._run_completion_actions(deps, task)

    assert remember.await_count == remembered
    # Мимо соединения лока: откат его транзакции не должен стереть запись.
    for call in remember.await_args_list:
        assert call.args == (pool, task["job_id"], [42])


def _lock_yielding(db):
    @asynccontextmanager
    async def lock(deps, task):
        yield db

    return lock


@pytest.mark.asyncio
async def test_image_completion_remembers_the_product_even_when_the_lock_rolls_back() -> None:
    """api-server набор уже заменил, а отметка о прикреплении не записалась:
    транзакция лока откатится, повтор получит «набор тот же» — и без записи
    товар остался бы в поиске без фото."""
    from catalog_importer.workers import image_runner
    from catalog_importer.workers.errors import RetriableError

    pool = object()
    deps = SimpleNamespace(
        pool=pool,
        api=SimpleNamespace(
            attach_import_images=AsyncMock(return_value={"changed_product_ids": [42]}),
            publish_import_product_if_ready=AsyncMock(),
        ),
    )
    task = {"job_id": "00000000-0000-0000-0000-00000000000c", "company_id": 1, "product_id": 42}

    with (
        patch.object(image_runner.image_tasks, "product_uploaded_images",
                     AsyncMock(return_value=[{"uploaded_url": "u", "thumbnail_url": None}])),
        patch.object(image_runner.image_tasks, "product_image_task_summary",
                     AsyncMock(return_value=_summary())),
        patch.object(image_runner.image_tasks, "mark_product_image_tasks_attached",
                     AsyncMock(return_value=False)),
        patch.object(image_runner, "_completion_lock", _lock_yielding(object())),
        patch.object(image_runner.job_reindex, "remember_changed", AsyncMock()) as remember,
        pytest.raises(RetriableError),
    ):
        await image_runner._run_completion_actions(deps, task)

    remember.assert_awaited_once_with(pool, task["job_id"], [42])


# ── клиент api-server ───────────────────────────────────────────────────────


def _client(handler) -> ApiServerClient:
    return ApiServerClient(
        httpx.AsyncClient(base_url="http://api", transport=httpx.MockTransport(handler)),
        batch_retry_backoffs=(0, 0),
    )


@pytest.mark.asyncio
async def test_client_reindex_products_payload() -> None:
    received: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal/import/products/reindex"
        received.update(json.loads(request.content))
        return httpx.Response(202, json={"mode": "targeted", "products": 2})

    result = await _client(handler).reindex_products(
        7, [1, 2], job_id="00000000-0000-0000-0000-00000000000b",
        feed_source_id=UUID("3ca989c3-721d-40e8-b94b-c5b228c8fb8f"),
    )

    assert received == {
        "company_id": 7, "product_ids": [1, 2], "full": False, "rerank": False,
        "job_id": "00000000-0000-0000-0000-00000000000b",
        "feed_source_id": "3ca989c3-721d-40e8-b94b-c5b228c8fb8f",
    }
    assert result == {"mode": "targeted", "products": 2}


@pytest.mark.asyncio
async def test_client_finalize_asks_api_server_not_to_resync() -> None:
    received: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        received.update(json.loads(request.content))
        return httpx.Response(200, json={"deleted_products": 0})

    await _client(handler).finalize_products(7, ["A"], delete_missing=True)

    assert received["reindex"] is False



@pytest.mark.parametrize(
    ("stats", "expected"),
    [
        ({"created": 0, "finalize": {"deleted_products": 0}}, False),
        ({"created": 0, "finalize": {"called": False}}, False),
        ({"created": 2, "finalize": {}}, True),
        ({"created": 0, "finalize": {"deleted_products": 3}}, True),
        (json.dumps({"created": 0}), False),
        # Итога apply нет — отмена или падение до него.
        ({"cancellation": {"stage": "apply"}}, True),
        (None, True),
    ],
)
def test_rerank_needed(stats, expected) -> None:
    assert job_reindex.rerank_needed(stats) is expected


@pytest.mark.asyncio
async def test_reindex_job_skips_rerank_when_nothing_was_created_or_deleted(
    pg_pool, insert_job, fresh_company_id
) -> None:
    job_id = await insert_job(company_id=fresh_company_id, phase="apply", status="done")
    await pg_pool.execute(
        "UPDATE catalog_import.jobs SET stats = $2::jsonb WHERE id = $1",
        job_id,
        json.dumps({"created": 0, "updated": 1, "finalize": {"called": False}}),
    )
    await job_reindex.remember_changed(pg_pool, job_id, [4])
    api = _Api()

    await job_reindex.reindex_job(pg_pool, api, job_id=job_id, company_id=fresh_company_id)

    assert api.calls[0]["rerank"] is False
