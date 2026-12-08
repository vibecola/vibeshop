"""Трасса api-server → visual-search через метаданные gRPC (NEC-589).

GRPCIntegration Sentry кладёт `sentry-trace` в метаданные каждого вызова и
открывает клиентский отрезок; сервер visual-search с той же интеграцией
продолжает трассу. Тест поднимает настоящий aio-сервер и зовёт настоящий
клиент api-server: проверяется ровно та цепочка, что работает в проде.
"""

import grpc
import pytest
import pytest_asyncio
import sentry_sdk
from sentry_sdk.integrations.grpc import GRPCIntegration

from app.clients import visual_search


class _Collect(sentry_sdk.transport.Transport):
    envelopes: list = []

    def capture_envelope(self, envelope):
        _Collect.envelopes.append(envelope)


@pytest_asyncio.fixture
async def server(monkeypatch):
    from generated import visual_search_pb2, visual_search_pb2_grpc

    seen: dict = {}

    class Servicer(visual_search_pb2_grpc.VisualSearchServicer):
        async def EmbedImage(self, request, context):
            seen.update(dict(context.invocation_metadata()))
            return visual_search_pb2.EmbedImageResponse(embedding=[0.0] * 384, model="t")

    _Collect.envelopes = []
    # До создания канала: интеграция перехватывает конструкторы каналов.
    sentry_sdk.init(
        dsn="http://k@localhost/1", transport=_Collect, traces_sample_rate=1.0,
        integrations=[GRPCIntegration()],
    )
    srv = grpc.aio.server()
    visual_search_pb2_grpc.add_VisualSearchServicer_to_server(Servicer(), srv)
    port = srv.add_insecure_port("127.0.0.1:0")
    await srv.start()
    monkeypatch.setattr(visual_search.settings, "VISUAL_SEARCH_ADDR", f"127.0.0.1:{port}")
    await visual_search.close_client()
    yield seen
    await visual_search.close_client()
    await srv.stop(None)
    sentry_sdk.init()


@pytest.mark.asyncio
async def test_embed_call_carries_the_trace_and_is_a_span(server):
    with sentry_sdk.start_transaction(name="POST /api/search/photo", op="http.server") as tx:
        assert len(await visual_search.embed_image(b"img")) == 384
    sentry_sdk.flush()

    assert server["sentry-trace"].startswith(tx.trace_id)
    transactions = [
        item.payload.json
        for env in _Collect.envelopes
        for item in env.items
        if item.type == "transaction"
    ]
    spans = [span for t in transactions for span in t.get("spans", [])]
    assert [s["op"] for s in spans if s["op"].startswith("grpc")] == ["grpc.client"]
    # Сервер в этом процессе создан после init с той же интеграцией — ровно как
    # visual-search (app/sentry.py). Его транзакция продолжает трассу клиента.
    served = [t for t in transactions if t["contexts"]["trace"].get("op") == "grpc.server"]
    assert [t["contexts"]["trace"]["trace_id"] for t in served] == [tx.trace_id]
