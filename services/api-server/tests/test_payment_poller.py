from unittest.mock import AsyncMock, MagicMock

import pytest

from app.clients.payment_gateway import GatewayOrderStatus
from app.services.payment_poller import poll_pending_payments_once


def _status(
    paid=False,
    declined=False,
    expired=False,
    paid_amount=None,
    not_found=False,
    gateway_error=False,
    error=None,
):
    s = MagicMock(spec=GatewayOrderStatus)
    s.is_paid = paid
    s.is_declined = declined
    s.is_expired = expired
    # not_found — частный случай gateway_error, как и у реальных статусов.
    s.is_not_found = not_found
    s.is_gateway_error = gateway_error or not_found
    s.error = error or ("err" if declined else None)
    s.error_code = "8" if not_found else None
    # Явно, а не через spec: иначе атрибут вернул бы MagicMock, и сверка суммы
    # в поллере сравнивала бы мок с числом.
    s.paid_amount = paid_amount
    return s


@pytest.mark.asyncio
async def test_poller_confirms_paid_payment():
    repo = MagicMock()
    repo.list_pending_for_polling = AsyncMock(return_value=[
        {"id": 5, "provider_payment_id": "o5", "provider": "provider_a"},
    ])
    repo.confirm_topup = AsyncMock()
    repo.mark_failed = AsyncMock()
    repo.mark_expired = AsyncMock()
    repo.touch_polled_at = AsyncMock()
    client = MagicMock()
    client.get_order_status = AsyncMock(return_value=_status(paid=True))

    await poll_pending_payments_once(
        repo, {"provider_a": client}, interval_seconds=15, batch=100
    )

    repo.confirm_topup.assert_awaited_once_with(payment_id=5)
    repo.mark_failed.assert_not_awaited()


@pytest.mark.asyncio
async def test_poller_marks_declined_and_isolates_errors():
    repo = MagicMock()
    repo.list_pending_for_polling = AsyncMock(return_value=[
        {"id": 1, "provider_payment_id": "o1", "provider": "provider_a"},
        {"id": 2, "provider_payment_id": "o2", "provider": "provider_a"},
    ])
    repo.confirm_topup = AsyncMock()
    repo.mark_failed = AsyncMock()
    repo.mark_expired = AsyncMock()
    repo.touch_polled_at = AsyncMock()
    client = MagicMock()
    client.get_order_status = AsyncMock(side_effect=[
        RuntimeError("gateway down"),
        _status(declined=True),
    ])

    await poll_pending_payments_once(
        repo, {"provider_a": client}, interval_seconds=15, batch=100
    )

    repo.mark_failed.assert_awaited_once_with(2, "err")


@pytest.mark.asyncio
async def test_poller_routes_by_provider():
    """Каждый платёж опрашивается клиентом своего банка."""
    repo = MagicMock()
    repo.list_pending_for_polling = AsyncMock(return_value=[
        {"id": 1, "provider_payment_id": "o1", "provider": "provider_a"},
        {"id": 2, "provider_payment_id": "777", "provider": "provider_b"},
    ])
    repo.confirm_topup = AsyncMock()
    repo.mark_failed = AsyncMock()
    repo.mark_expired = AsyncMock()
    repo.touch_polled_at = AsyncMock()
    alfa = MagicMock()
    alfa.get_order_status = AsyncMock(return_value=_status(paid=True))
    client_b = MagicMock()
    client_b.get_order_status = AsyncMock(return_value=_status(paid=True))

    await poll_pending_payments_once(
        repo, {"provider_a": alfa, "provider_b": client_b}, interval_seconds=15, batch=100
    )

    alfa.get_order_status.assert_awaited_once_with("o1")
    client_b.get_order_status.assert_awaited_once_with("777")


@pytest.mark.asyncio
async def test_poller_defaults_missing_provider_to_first_client():
    """Строки старше миграции 131 могут не иметь provider в выборке."""
    repo = MagicMock()
    repo.list_pending_for_polling = AsyncMock(return_value=[
        {"id": 3, "provider_payment_id": "o3", "provider": None},
    ])
    repo.confirm_topup = AsyncMock()
    repo.mark_failed = AsyncMock()
    repo.mark_expired = AsyncMock()
    repo.touch_polled_at = AsyncMock()
    alfa = MagicMock()
    alfa.get_order_status = AsyncMock(return_value=_status(paid=True))

    await poll_pending_payments_once(
        repo, {"provider_a": alfa}, interval_seconds=15, batch=100
    )

    repo.confirm_topup.assert_awaited_once_with(payment_id=3)


def _repo(rows):
    repo = MagicMock()
    repo.list_pending_for_polling = AsyncMock(return_value=rows)
    repo.confirm_topup = AsyncMock()
    repo.mark_failed = AsyncMock()
    repo.mark_expired = AsyncMock()
    repo.touch_polled_at = AsyncMock()
    return repo


@pytest.mark.asyncio
async def test_poller_does_not_credit_on_amount_mismatch():
    """Банк провёл меньше, чем записано в платеже (частичное подтверждение
    при двухстадийной схеме) — баланс не зачисляем."""
    repo = _repo([
        {"id": 5, "provider_payment_id": "o5", "provider": "provider_b",
         "amount": 50000},
    ])
    client = MagicMock()
    client.get_order_status = AsyncMock(
        return_value=_status(paid=True, paid_amount=10000)
    )

    await poll_pending_payments_once(
        repo, {"provider_b": client}, interval_seconds=15, batch=100
    )

    repo.confirm_topup.assert_not_awaited()
    # Статус не терминальный: деньги у банка реальны, списывать платёж
    # в failed нельзя — нужен ручной разбор.
    repo.mark_failed.assert_not_awaited()
    repo.mark_expired.assert_not_awaited()
    repo.touch_polled_at.assert_awaited_once_with(5)


@pytest.mark.asyncio
async def test_poller_credits_when_amount_matches():
    repo = _repo([
        {"id": 6, "provider_payment_id": "o6", "provider": "provider_b",
         "amount": 50000},
    ])
    client = MagicMock()
    client.get_order_status = AsyncMock(
        return_value=_status(paid=True, paid_amount=50000)
    )

    await poll_pending_payments_once(
        repo, {"provider_b": client}, interval_seconds=15, batch=100
    )

    repo.confirm_topup.assert_awaited_once_with(payment_id=6)


@pytest.mark.asyncio
async def test_poller_credits_when_provider_omits_amount():
    """Альфа отдаёт сумму не во всех ответах — сверять нечего, доверяем статусу."""
    repo = _repo([
        {"id": 7, "provider_payment_id": "o7", "provider": "provider_a",
         "amount": 50000},
    ])
    client = MagicMock()
    client.get_order_status = AsyncMock(
        return_value=_status(paid=True, paid_amount=None)
    )

    await poll_pending_payments_once(
        repo, {"provider_a": client}, interval_seconds=15, batch=100
    )

    repo.confirm_topup.assert_awaited_once_with(payment_id=7)


def _repo_with(rows):
    repo = MagicMock()
    repo.list_pending_for_polling = AsyncMock(return_value=rows)
    repo.confirm_topup = AsyncMock()
    repo.mark_failed = AsyncMock()
    repo.mark_expired = AsyncMock()
    repo.touch_polled_at = AsyncMock()
    repo.mark_gateway_error = AsyncMock()
    return repo


@pytest.mark.asyncio
async def test_poller_records_not_found_without_closing_payment():
    """«Транзакция не найдена» фиксируется в БД, но платёж не закрывается."""
    repo = _repo_with([{"id": 8, "provider_payment_id": "888", "provider": "provider_a"}])
    client = MagicMock()
    client.get_order_status = AsyncMock(
        return_value=_status(not_found=True, error="Транзакция не найдена.")
    )

    await poll_pending_payments_once(
        repo, {"provider_a": client}, interval_seconds=15, batch=100
    )

    repo.mark_gateway_error.assert_awaited_once_with(8, "Транзакция не найдена.")
    # Ошибка опроса ничего не говорит о деньгах — статус трогать нельзя.
    repo.mark_failed.assert_not_awaited()
    repo.mark_expired.assert_not_awaited()
    repo.confirm_topup.assert_not_awaited()
    repo.touch_polled_at.assert_not_awaited()


@pytest.mark.asyncio
async def test_poller_records_generic_gateway_error():
    repo = _repo_with([{"id": 9, "provider_payment_id": "999", "provider": "provider_a"}])
    client = MagicMock()
    client.get_order_status = AsyncMock(
        return_value=_status(gateway_error=True, error="Внутренняя ошибка")
    )

    await poll_pending_payments_once(
        repo, {"provider_a": client}, interval_seconds=15, batch=100
    )

    repo.mark_gateway_error.assert_awaited_once_with(9, "Внутренняя ошибка")
    repo.mark_failed.assert_not_awaited()


@pytest.mark.asyncio
async def test_poller_skips_payment_with_unknown_provider():
    """Неизвестный провайдер не должен ронять тик и не трогает статус платежа."""
    repo = MagicMock()
    repo.list_pending_for_polling = AsyncMock(return_value=[
        {"id": 4, "provider_payment_id": "x", "provider": "unknown_provider"},
    ])
    repo.confirm_topup = AsyncMock()
    repo.mark_failed = AsyncMock()
    repo.mark_expired = AsyncMock()
    repo.touch_polled_at = AsyncMock()

    await poll_pending_payments_once(
        repo, {"provider_a": MagicMock()}, interval_seconds=15, batch=100
    )

    repo.confirm_topup.assert_not_awaited()
    repo.mark_failed.assert_not_awaited()
    repo.mark_expired.assert_not_awaited()
