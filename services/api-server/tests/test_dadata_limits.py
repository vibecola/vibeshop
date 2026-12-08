"""Исчерпанный лимит геоподсказок: что видит человек и что видно в админке (NEC-287)."""
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import HTTPException

from app.clients import dadata
from app.config import settings
from app.models.admin_stats import DadataUsageResponse
from app.routers.admin import get_dadata_usage


def _resp(status: int, payload: dict | None = None) -> httpx.Response:
    return httpx.Response(status, json=payload or {})


@pytest.fixture(autouse=True)
def _clean_alert_state():
    dadata._alerted_at.clear()
    yield
    dadata._alerted_at.clear()


@pytest.mark.asyncio
@pytest.mark.parametrize("upstream_status", [401, 403, 429])
async def test_limit_answers_503_and_alerts(upstream_status):
    mock_req = AsyncMock(
        return_value=_resp(503, {"upstream_status": upstream_status, "detail": "refused"})
    )
    with patch.object(dadata.integrations, "request", mock_req), \
            patch.object(dadata.ntfy, "notify") as notify:
        with pytest.raises(HTTPException) as exc:
            await dadata.suggest_address("Киров")

    assert exc.value.status_code == 503
    assert "Попробуйте позже" in exc.value.detail
    notify.assert_called_once()


@pytest.mark.asyncio
async def test_repeated_refusal_alerts_once():
    mock_req = AsyncMock(
        return_value=_resp(503, {"upstream_status": 403, "detail": "refused"})
    )
    with patch.object(dadata.integrations, "request", mock_req), \
            patch.object(dadata.ntfy, "notify") as notify:
        for _ in range(5):
            with pytest.raises(HTTPException):
                await dadata.suggest_cities("Киров")

    assert notify.call_count == 1


@pytest.mark.asyncio
async def test_server_error_stays_502_without_alert():
    mock_req = AsyncMock(return_value=_resp(502, {"detail": "upstream HTTP error"}))
    with patch.object(dadata.integrations, "request", mock_req), \
            patch.object(dadata.ntfy, "notify") as notify:
        with pytest.raises(HTTPException) as exc:
            await dadata.suggest_address("Киров")

    assert exc.value.status_code == 502
    notify.assert_not_called()


@pytest.mark.asyncio
async def test_missing_key_answers_503():
    mock_req = AsyncMock(return_value=_resp(503, {"detail": "geo provider not configured"}))
    with patch.object(dadata.integrations, "request", mock_req):
        with pytest.raises(HTTPException) as exc:
            await dadata.suggest_address("Киров")
    assert exc.value.status_code == 503


@pytest.mark.asyncio
async def test_daily_usage_sums_services():
    payload = {
        "configured": True,
        "date": "2026-09-10",
        "services": {"suggestions": 8100, "clean": 50},
    }
    with patch.object(dadata.integrations, "request", AsyncMock(return_value=_resp(200, payload))):
        usage = await dadata.fetch_daily_usage()

    assert usage is not None
    assert usage.total == 8150
    assert usage.date == "2026-09-10"


@pytest.mark.asyncio
async def test_daily_usage_needs_secret_key():
    payload = {
        "configured": False,
        "reason": "Секретный ключ DaData не задан: расход не виден",
    }
    with patch.object(dadata.integrations, "request", AsyncMock(return_value=_resp(200, payload))):
        assert await dadata.fetch_daily_usage() is None


def _usage_status(used: int | None = None, reason: str | None = None) -> dadata.DailyUsageStatus:
    if used is None:
        return dadata.DailyUsageStatus(usage=None, reason=reason)
    return dadata.DailyUsageStatus(
        usage=dadata.DailyUsage(date="2026-09-10", services={"suggestions": used})
    )


@pytest.mark.asyncio
async def test_dashboard_reports_usage_and_threshold():
    with patch(
        "app.routers.admin.fetch_daily_usage_status",
        AsyncMock(return_value=_usage_status(8100)),
    ):
        answer = await get_dadata_usage(current_user={"id": 1, "user_type": "admin"})

    assert isinstance(answer, DadataUsageResponse)
    assert answer.used == 8100
    assert answer.left == answer.limit - 8100
    assert answer.warn_at == int(answer.limit * settings.DADATA_QUOTA_WARN_RATIO)
    assert answer.reason is None


@pytest.mark.asyncio
async def test_dashboard_says_why_usage_is_unknown():
    with patch(
        "app.routers.admin.fetch_daily_usage_status",
        AsyncMock(return_value=_usage_status(reason="Секретный ключ DaData не задан: расход не виден")),
    ):
        answer = await get_dadata_usage(current_user={"id": 1, "user_type": "admin"})

    assert answer.used is None
    assert answer.left is None
    assert answer.reason
    assert answer.limit > 0


@pytest.mark.asyncio
async def test_dashboard_keeps_null_when_dadata_silent():
    with patch(
        "app.routers.admin.fetch_daily_usage_status",
        AsyncMock(return_value=_usage_status(reason="DaData не ответила на запрос расхода")),
    ):
        answer = await get_dadata_usage(current_user={"id": 1, "user_type": "admin"})

    assert answer.used is None
    assert answer.reason
