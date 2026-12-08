"""Номера заказов в ленте админки (NEC-437).

У одной строки платежа может быть несколько отправленных OrderId: повтор
после потерянного ответа Init уходит под следующим номером. Сверка с кабинетом
банка идёт по этим номерам, поэтому лента обязана показывать их все.
"""
from unittest.mock import MagicMock

import pytest

from app.models.admin_payments import OperationKind
from app.services.admin_payments import AdminPaymentsService


@pytest.fixture(autouse=True)
def _prod_env(monkeypatch):
    # Вне прода к номеру добавляется имя окружения — тесту оно только мешает.
    from app.config import settings
    monkeypatch.setattr(settings, "ENV", "production")


def _service():
    return AdminPaymentsService(repo=MagicMock(), payments_repo=MagicMock())


def _row(**overrides):
    row = {
        "kind": OperationKind.PAYMENT.value,
        "id": 10,
        "direction": "credit",
        "amount": 50000,
        "status": "pending",
        "raw_status": "pending",
        "created_at": None,
        "updated_at": None,
        "register_attempt": 1,
    }
    return {**row, **overrides}


def test_single_attempt_keeps_historic_number():
    fields = _service()._item_fields(_row())

    assert fields["order_number"] == "topup-10"
    assert fields["order_numbers"] == ["topup-10"]


def test_reregistered_payment_shows_every_sent_number():
    fields = _service()._item_fields(_row(register_attempt=3))

    # order_number — последний отправленный: под ним заказ живёт в банке сейчас.
    assert fields["order_number"] == "topup-10-3"
    assert fields["order_numbers"] == ["topup-10", "topup-10-2", "topup-10-3"]
    assert fields["register_attempt"] == 3


def test_transaction_has_no_order_number():
    """Внутреннее движение по балансу банк не видел — номера заказа у него нет."""
    fields = _service()._item_fields(
        _row(kind=OperationKind.TRANSACTION.value, register_attempt=None)
    )

    assert fields["order_number"] is None
    assert fields["order_numbers"] == []
    assert fields["register_attempt"] is None


# --- Опрос банка по кнопке ----------------------------------------------------


@pytest.mark.asyncio
async def test_poll_reports_lost_registration_with_numbers_to_check():
    """Ответа на Init не было: заказ мог создаться, и это не «платежа нет в банке»."""
    from unittest.mock import AsyncMock

    from app.models.admin_payments import PollOutcome

    service = _service()
    service.repo.get_payment_for_poll = AsyncMock(return_value={
        "id": 10, "account_id": 42, "amount": 50000, "status": "pending",
        "provider": "provider_b", "provider_payment_id": None,
        "transaction_id": None, "error_message": "Платёжный шлюз не ответил вовремя",
        "register_attempt": 2,
    })

    resp = await service.poll_payment(10, admin_id=1)

    assert resp.outcome == PollOutcome.NO_BANK_RESPONSE
    # Ровно то, по чему платёж ищут в кабинете эквайринга.
    assert resp.order_numbers == ["topup-10", "topup-10-2"]
    assert resp.status == "pending"


@pytest.mark.asyncio
async def test_poll_says_nothing_to_ask_only_when_init_never_left():
    """Ни одной попытки — заказ действительно не создавался."""
    from unittest.mock import AsyncMock

    from app.models.admin_payments import PollOutcome

    service = _service()
    service.repo.get_payment_for_poll = AsyncMock(return_value={
        "id": 10, "account_id": 42, "amount": 50000, "status": "pending",
        "provider": "provider_b", "provider_payment_id": None,
        "transaction_id": None, "error_message": None, "register_attempt": 0,
    })

    resp = await service.poll_payment(10, admin_id=1)

    assert resp.outcome == PollOutcome.NOTHING_TO_ASK


# --- Проверка «Заказ отправлен, ответа нет» -----------------------------------


def test_unanswered_registrations_check_finds_only_stranded_rows():
    """Условие проверки: Init ушёл (попытки есть), а PaymentId не вернулся."""
    import inspect

    from app.repositories.admin_payments import AdminPaymentsRepository

    sql = inspect.getsource(AdminPaymentsRepository.check_unanswered_registrations)
    assert "p.provider_payment_id IS NULL" in sql
    assert "p.register_attempt > 0" in sql
    assert "p.status = 'pending'" in sql
    # Порог считается от updated_at: его двигает занятая попытка, поэтому
    # платёж с Init «в полёте» в проверку не попадёт.
    assert "p.updated_at < NOW()" in sql
