"""Трасса через Redis Stream импорта и доли выборки (NEC-589)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import sentry_sdk

from catalog_importer.queue.stream import enqueue_import
from catalog_importer.utils import sentry as sentry_utils


class _Collect(sentry_sdk.transport.Transport):
    envelopes: list = []

    def capture_envelope(self, envelope):
        _Collect.envelopes.append(envelope)


@pytest.fixture
def sentry():
    _Collect.envelopes = []
    sentry_sdk.init(
        dsn="http://k@localhost/1",
        transport=_Collect,
        traces_sampler=sentry_utils._make_sampler(0.1),
    )
    yield
    sentry_sdk.init()


def _transactions():
    sentry_sdk.flush()
    return [
        item.payload.json
        for env in _Collect.envelopes
        for item in env.items
        if item.type == "transaction"
    ]


async def _enqueue(redis):
    await enqueue_import(redis, stream="s", job_id="j-1", phase="validate", company_id=7)
    return redis.xadd.await_args.args[1]


async def test_worker_continues_the_trace_of_whoever_enqueued(sentry):
    redis = SimpleNamespace(xadd=AsyncMock(return_value="1-0"))
    with sentry_sdk.start_transaction(name="POST /imports", op="http.server", sampled=True) as http:
        fields = await _enqueue(redis)
    assert fields[sentry_utils.TRACE_FIELD].startswith(http.trace_id)

    op = sentry_utils.IMPORT_TASK_OP
    with sentry_utils.task_transaction(fields, op=op, name="import.validate"):
        pass

    worker = [t for t in _transactions() if t["transaction"] == "import.validate"]
    assert len(worker) == 1
    assert worker[0]["contexts"]["trace"]["trace_id"] == http.trace_id
    assert worker[0]["tags"]["job_id"] == "j-1"


async def test_no_trace_fields_without_an_active_trace(sentry):
    # Задачу поставил планировщик: продолжать нечего, воркер начнёт свою.
    redis = SimpleNamespace(xadd=AsyncMock(return_value="1-0"))
    fields = await _enqueue(redis)
    assert set(fields) == {"job_id", "phase", "company_id"}


def test_import_tasks_are_all_kept_images_are_thinned_health_dropped():
    sampler = sentry_utils._make_sampler(0.1)
    tx = lambda op: {"transaction_context": {"op": op}}  # noqa: E731
    assert sampler(tx(sentry_utils.IMPORT_TASK_OP)) == 1.0
    # Даже если постановщик трассу писал: картинок тысячи на выгрузку.
    assert sampler({**tx(sentry_utils.IMAGE_TASK_OP), "parent_sampled": True}) == 0.01
    assert sampler({"asgi_scope": {"path": "/health"}, "parent_sampled": True}) == 0.0
    assert sampler({"asgi_scope": {"path": "/api/feeds"}, "parent_sampled": True}) == 1.0
    assert sampler({"asgi_scope": {"path": "/api/feeds"}}) == 0.1


def test_disabled_without_dsn():
    settings = SimpleNamespace(sentry_dsn="")
    assert sentry_utils.init_sentry(settings, component="api") is False
