"""Выборка трассировок и адресаты заголовков трассы (NEC-589)."""

import re

import pytest

from app.utils.sentry_tracing import make_traces_sampler, normalize_path, propagation_targets

sampler = make_traces_sampler(0.1, 0.3)


def ctx(path, *, parent=None, kind="http"):
    return {"asgi_scope": {"type": kind, "path": path}, "parent_sampled": parent}


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("/api/v1/products/5", "/products/5"),
        ("/api/products/5", "/products/5"),
        ("/api", "/"),
        ("/metrics", "/metrics"),
        ("/apiary/x", "/apiary/x"),
    ],
)
def test_normalize_path_strips_only_the_version_mount(raw, expected):
    assert normalize_path(raw) == expected


@pytest.mark.parametrize(
    "path",
    ["/metrics", "/health", "/api/health", "/api/v1/analytics/impressions",
     "/api/analytics/track", "/api/am-callback", "/api/appstoreconnect", "/static/x.css"],
)
def test_service_and_intake_paths_are_never_traced(path):
    # Даже если родитель уже пишет трассу: приём аналитики — самый частый POST.
    assert sampler(ctx(path, parent=True)) == 0.0


@pytest.mark.parametrize(
    "path", ["/api/v1/products/34285", "/api/products/feed", "/api/v1/search", "/api/articles/abc"],
)
def test_visitor_facing_paths_get_the_higher_rate(path):
    assert sampler(ctx(path)) == 0.3


def test_company_analytics_dashboard_is_not_mistaken_for_intake():
    assert sampler(ctx("/api/companies/5/analytics/overview")) == 0.1


def test_parent_yes_is_continued_in_full():
    assert sampler(ctx("/api/companies/me", parent=True)) == 1.0


def test_parent_no_does_not_silence_the_api():
    # Браузер пишет 1% и в остальных шлёт «-0»; без этого API молчал бы вслед.
    assert sampler(ctx("/api/companies/me", parent=False)) == 0.1
    assert sampler(ctx("/api/products/5", parent=False)) == 0.3


def test_websocket_is_not_one_endless_transaction():
    assert sampler(ctx("/api/support/ws", kind="websocket")) == 0.0


def test_non_http_transaction_gets_the_base_rate():
    assert sampler({"transaction_context": {"name": "import.apply"}}) == 0.1


def test_propagation_targets_cover_only_own_hosts():
    targets = propagation_targets([
        "http://syncdb:8005", "http://analytics:8080/", "", None, "http://syncdb:8005/x",
    ])
    assert len(targets) == 2

    def propagated(url):
        return any(re.search(t, url) for t in targets)

    assert propagated("http://syncdb:8005/api/feeds")
    assert propagated("http://analytics:8080/internal/summary")
    # Другой порт, похожее имя или чужой хост — мимо.
    assert not propagated("http://syncdb:9000/")
    assert not propagated("http://syncdb:80051/")
    assert not propagated("https://suggestions.dadata.ru/suggestions/api/4_1/rs/suggest/address")
    assert not propagated("https://evil.example/?u=http://syncdb:8005/")


def test_transcoder_heartbeat_is_not_traced_even_inside_a_sampled_job():
    assert sampler(ctx("/internal/video-posts/42/heartbeat", parent=True)) == 0.0
    assert sampler(ctx("/internal/video-posts/42/complete", parent=True)) == 1.0


def test_trace_fields_carry_the_current_trace_and_nothing_outside_one():
    import sentry_sdk

    from app.utils.sentry_tracing import BAGGAGE_FIELD, TRACE_FIELD, trace_fields

    sentry_sdk.init(dsn="http://k@localhost/1", traces_sample_rate=1.0)
    try:
        assert trace_fields() == {}
        with sentry_sdk.start_transaction(name="POST /video-posts/me/1/confirm") as tx:
            fields = trace_fields()
        assert fields[TRACE_FIELD].startswith(tx.trace_id)
        assert BAGGAGE_FIELD in fields
    finally:
        sentry_sdk.init()
