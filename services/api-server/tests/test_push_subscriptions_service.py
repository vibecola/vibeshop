"""Подписки устройств и рассылка уведомлений о заказах (NEC-456)."""

from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.config import settings
from app.models.push_subscriptions import PushSubscriptionCreate
from app.services.mail import money
from app.services.push_subscriptions import (
    MAX_SUBSCRIPTIONS_PER_USER,
    TEST_PAYLOAD,
    PushSubscriptionService,
    new_order_payload,
)

COMPANY = {"id": 7, "user_type": "company"}
SPECIALIST = {"id": 8, "user_type": "specialist"}
WINDOWS_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36"
)


def _row(subscription_id: int = 1, **overrides) -> dict:
    row = {
        "id": subscription_id,
        "user_id": 7,
        "endpoint": f"https://push.example/{subscription_id}",
        "p256dh": "p",
        "auth": "a",
        "user_agent": WINDOWS_CHROME,
        "device_model": None,
        "platform_version": "15.0.0",
        "is_touch": False,
        "created_at": datetime(2026, 9, 15, 10, 0, tzinfo=UTC),
        "last_success_at": None,
    }
    row.update(overrides)
    return row


def _body(**overrides) -> PushSubscriptionCreate:
    data = {"endpoint": "https://push.example/1", "keys": {"p256dh": "p", "auth": "a"}}
    data.update(overrides)
    return PushSubscriptionCreate(**data)


@pytest.fixture
def repo():
    repo = MagicMock()
    repo.upsert = AsyncMock(return_value=_row())
    repo.list_for_user = AsyncMock(return_value=[_row()])
    repo.get_for_user = AsyncMock(return_value=_row())
    repo.delete_for_user = AsyncMock(return_value=True)
    repo.delete = AsyncMock()
    repo.mark_success = AsyncMock()
    return repo


@pytest.fixture(autouse=True)
def _keys(monkeypatch):
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", "private")
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", "public")


# --- модели ---------------------------------------------------------------


def test_endpoint_must_be_https():
    with pytest.raises(ValidationError):
        _body(endpoint="http://push.example/1")


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://127.0.0.1/x",
        "https://[::1]/x",
        "https://10.0.0.1/x",
        "https://localhost/x",
        "https://push.localhost/x",
        "https://intranet/x",
        "https://push.example:8443/x",
        "https://user@push.example/x",
        "https:///x",
        "https://push.example:abc/x",
    ],
)
def test_endpoint_refuses_addresses_inside_our_network(endpoint):
    # Адрес доставки приходит от клиента, а запрос по нему уходит из сети
    # сервера: IP, локальные и однословные имена, чужой порт туда не пускаем.
    with pytest.raises(ValidationError) as exc:
        _body(endpoint=endpoint)
    assert "Недопустимый адрес доставки" in str(exc.value)


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://fcm.googleapis.com/fcm/send/abc",
        "https://web.push.apple.com/abc",
        "https://updates.push.services.mozilla.com:443/wpush/v2/abc",
    ],
)
def test_endpoint_accepts_real_push_services(endpoint):
    assert _body(endpoint=endpoint).endpoint == endpoint


def test_endpoint_length_is_capped():
    with pytest.raises(ValidationError):
        _body(endpoint="https://push.example/" + "a" * 1024)


def test_client_hints_are_trimmed_not_refused():
    body = _body(device_model="  " + "X" * 100, platform_version="   ")
    assert body.device_model == "X" * 64
    assert body.platform_version is None


# --- подписка -------------------------------------------------------------


@pytest.mark.asyncio
async def test_specialist_can_subscribe(repo):
    await PushSubscriptionService(repo).subscribe(SPECIALIST, _body(), WINDOWS_CHROME)
    repo.upsert.assert_awaited_once()


@pytest.mark.asyncio
async def test_notify_new_order_respects_push_cell(repo):
    await PushSubscriptionService(repo).notify_new_order(_order(push_enabled=False))
    repo.list_for_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_subscribe_refused_while_keys_missing(repo, monkeypatch):
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", "")
    with pytest.raises(HTTPException) as exc:
        await PushSubscriptionService(repo).subscribe(COMPANY, _body(), WINDOWS_CHROME)
    assert exc.value.status_code == 503
    repo.upsert.assert_not_awaited()


@pytest.mark.asyncio
async def test_subscribe_returns_described_device(repo):
    device = await PushSubscriptionService(repo).subscribe(
        COMPANY, _body(platform_version="15.0.0", is_touch=False), WINDOWS_CHROME
    )

    kwargs = repo.upsert.await_args.kwargs
    assert kwargs["user_id"] == 7
    assert kwargs["user_agent"] == WINDOWS_CHROME
    assert kwargs["platform_version"] == "15.0.0"
    assert kwargs["limit"] == MAX_SUBSCRIPTIONS_PER_USER == 20
    assert device.platform == "windows"
    assert device.device == "Windows 11"
    assert device.browser == "Chrome"


@pytest.mark.asyncio
async def test_subscribe_over_limit_is_400(repo):
    repo.upsert.return_value = None
    with pytest.raises(HTTPException) as exc:
        await PushSubscriptionService(repo).subscribe(COMPANY, _body(), WINDOWS_CHROME)
    assert exc.value.status_code == 400
    assert exc.value.detail == "Слишком много устройств. Отключите лишние в списке"


# --- список и отключение ------------------------------------------------------


@pytest.mark.asyncio
async def test_list_devices_of_own_login(repo):
    devices = await PushSubscriptionService(repo).list_devices(COMPANY)
    repo.list_for_user.assert_awaited_once_with(7)
    assert [d.device for d in devices] == ["Windows 11"]


@pytest.mark.asyncio
async def test_remove_foreign_device_is_404(repo):
    repo.delete_for_user.return_value = False
    with pytest.raises(HTTPException) as exc:
        await PushSubscriptionService(repo).remove(COMPANY, 99)
    assert exc.value.status_code == 404
    repo.delete_for_user.assert_awaited_once_with(7, 99)


# --- проверочное уведомление ----------------------------------------------


@pytest.mark.asyncio
async def test_send_test_marks_success(repo):
    with patch("app.services.push_subscriptions.webpush.send", new=AsyncMock(return_value="ok")) as send:
        await PushSubscriptionService(repo).send_test(COMPANY, 1)
    assert send.await_args.kwargs["payload"] == TEST_PAYLOAD
    repo.mark_success.assert_awaited_once_with(1)


@pytest.mark.asyncio
async def test_send_test_to_dead_subscription_deletes_it(repo):
    with patch("app.services.push_subscriptions.webpush.send", new=AsyncMock(return_value="gone")):
        with pytest.raises(HTTPException) as exc:
            await PushSubscriptionService(repo).send_test(COMPANY, 1)
    assert exc.value.status_code == 410
    repo.delete.assert_awaited_once_with(1)


@pytest.mark.asyncio
async def test_send_test_temporary_failure_keeps_row(repo):
    with patch("app.services.push_subscriptions.webpush.send", new=AsyncMock(return_value="failed")):
        with pytest.raises(HTTPException) as exc:
            await PushSubscriptionService(repo).send_test(COMPANY, 1)
    assert exc.value.status_code == 502
    repo.delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_test_foreign_device_is_404(repo):
    repo.get_for_user.return_value = None
    with pytest.raises(HTTPException) as exc:
        await PushSubscriptionService(repo).send_test(COMPANY, 99)
    assert exc.value.status_code == 404


# --- рассылка о заказе ------------------------------------------------------


def _order(**overrides) -> dict:
    order = {
        "id": 1234,
        "company_order_number": 7,
        "owner_user_id": 7,
        "company_name": "СтройДом",
        "customer_name": "Иван Петров",
        "total_amount": Decimal("12500.00"),
    }
    order.update(overrides)
    return order


def test_new_order_payload_carries_no_customer_data():
    payload = new_order_payload(_order())
    assert payload == {
        # Заголовок — номером компании, адрес и метка — ключом заказа.
        "title": "Новый заказ №7",
        "body": f"«СтройДом» · {money(Decimal('12500.00'))}",
        "url": "/orders?order=1234",
        "tag": "order-1234",
    }
    assert "Иван" not in str(payload)


def test_user_facing_texts_have_no_dash():
    for text in (*TEST_PAYLOAD.values(), *new_order_payload(_order()).values()):
        assert "—" not in text


@pytest.mark.asyncio
async def test_notify_new_order_handles_every_outcome(repo):
    repo.list_for_user.return_value = [_row(1), _row(2), _row(3)]
    results = {"https://push.example/1": "ok", "https://push.example/2": "gone", "https://push.example/3": "failed"}

    async def fake_send(*, endpoint, p256dh, auth, payload):
        return results[endpoint]

    with patch("app.services.push_subscriptions.webpush.send", new=fake_send):
        await PushSubscriptionService(repo).notify_new_order(_order())

    repo.list_for_user.assert_awaited_once_with(7)
    repo.mark_success.assert_awaited_once_with(1)
    repo.delete.assert_awaited_once_with(2)


@pytest.mark.asyncio
async def test_notify_new_order_one_crash_does_not_stop_others(repo):
    repo.list_for_user.return_value = [_row(1), _row(2)]
    send = AsyncMock(side_effect=[RuntimeError("boom"), "ok"])

    with patch("app.services.push_subscriptions.webpush.send", new=send):
        await PushSubscriptionService(repo).notify_new_order(_order())

    repo.mark_success.assert_awaited_once_with(2)


@pytest.mark.asyncio
async def test_notify_new_order_silent_without_keys(repo, monkeypatch):
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", "")
    await PushSubscriptionService(repo).notify_new_order(_order())
    repo.list_for_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_notify_new_order_survives_db_failure(repo):
    repo.list_for_user.side_effect = RuntimeError("db down")
    await PushSubscriptionService(repo).notify_new_order(_order())


@pytest.mark.asyncio
async def test_notify_new_order_survives_malformed_order(repo):
    order = _order()
    del order["company_name"]

    with patch("app.services.push_subscriptions.webpush.send", new=AsyncMock()) as send:
        await PushSubscriptionService(repo).notify_new_order(order)

    send.assert_not_awaited()
