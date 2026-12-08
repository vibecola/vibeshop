"""Баланс облачного биллинга: что видит дашборд и когда уходит push."""
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.clients import yandex_cloud
from app.routers.admin import get_yandex_cloud_balance
from app.services import yandex_cloud_balance


def _account(balance: float) -> httpx.Response:
    return httpx.Response(
        200,
        json={"balance": balance, "currency": "RUB", "name": "account-372", "active": True},
    )


@pytest.fixture(autouse=True)
def _warn_threshold():
    with patch.object(yandex_cloud.settings, "YANDEX_CLOUD_BALANCE_WARN_RUB", 50.0):
        yield


@pytest.mark.asyncio
async def test_balance_is_read_via_integrations():
    mock_req = AsyncMock(return_value=_account(257.196430851))
    with patch.object(yandex_cloud.integrations, "request", mock_req):
        account = await yandex_cloud.fetch_billing_balance()

    assert account.balance == pytest.approx(257.196430851)
    assert account.name == "account-372"
    assert mock_req.await_args.args[:2] == ("GET", "/internal/v1/cloud/balance")


@pytest.mark.asyncio
async def test_missing_role_detail_is_propagated():
    resp = httpx.Response(
        502,
        json={"detail": "У сервисного аккаунта нет роли billing.accounts.viewer на платёжном аккаунте"},
    )
    with patch.object(yandex_cloud.integrations, "request", AsyncMock(return_value=resp)):
        with pytest.raises(yandex_cloud.YandexCloudError, match="billing.accounts.viewer"):
            await yandex_cloud.fetch_billing_balance()


@pytest.mark.asyncio
async def test_dashboard_reports_balance_and_threshold():
    with patch.object(yandex_cloud.integrations, "request", AsyncMock(return_value=_account(257.196430851))):
        response = await get_yandex_cloud_balance(current_user={})

    assert response.balance == pytest.approx(257.196430851)
    assert response.warn_below == 50.0
    assert response.low is False
    assert response.reason is None


@pytest.mark.asyncio
async def test_dashboard_marks_low_balance():
    with patch.object(yandex_cloud.integrations, "request", AsyncMock(return_value=_account(49.99))):
        response = await get_yandex_cloud_balance(current_user={})

    assert response.low is True


@pytest.mark.asyncio
async def test_dashboard_says_why_balance_is_unknown():
    resp = httpx.Response(503, json={"detail": "Ключ Yandex Cloud не задан: баланс не виден"})
    with patch.object(yandex_cloud.integrations, "request", AsyncMock(return_value=resp)):
        response = await get_yandex_cloud_balance(current_user={})

    assert response.balance is None
    assert response.low is False
    assert response.warn_below == 50.0
    assert "не задан" in response.reason


def _redis(slot_free: bool = True) -> AsyncMock:
    redis = AsyncMock()
    redis.set_nx = AsyncMock(return_value=slot_free)
    return redis


async def _check(balance: float, redis: AsyncMock):
    with (
        patch.object(yandex_cloud.integrations, "request", AsyncMock(return_value=_account(balance))),
        patch.object(yandex_cloud_balance.ntfy, "notify") as notify,
    ):
        await yandex_cloud_balance.check_once(redis)
    return notify


@pytest.mark.asyncio
async def test_low_balance_alerts():
    redis = _redis()
    notify = await _check(49.5, redis)

    notify.assert_called_once()
    title, message = notify.call_args.args
    assert title == "Yandex Cloud: баланс меньше 50 ₽"
    assert "49,50 ₽" in message
    redis.delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_low_balance_does_not_alert_again_within_a_day():
    notify = await _check(10.0, _redis(slot_free=False))
    notify.assert_not_called()


@pytest.mark.asyncio
async def test_healthy_balance_is_silent_and_rearms_the_alert():
    redis = _redis()
    notify = await _check(50.0, redis)

    notify.assert_not_called()
    redis.set_nx.assert_not_awaited()
    redis.delete.assert_awaited_once()


@pytest.mark.asyncio
async def test_unreadable_balance_is_not_an_alert():
    redis = _redis()
    resp = httpx.Response(502, json={"detail": "ошибка"})
    with (
        patch.object(yandex_cloud.integrations, "request", AsyncMock(return_value=resp)),
        patch.object(yandex_cloud_balance.ntfy, "notify") as notify,
    ):
        result = await yandex_cloud_balance.check_once(redis)

    assert result is None
    notify.assert_not_called()
    redis.set_nx.assert_not_awaited()
    redis.delete.assert_not_awaited()
