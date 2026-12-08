import pytest
from pydantic import ValidationError

from app.models.payments import TopupCreate, PaymentStatus


def test_topup_create_valid():
    body = TopupCreate(amount=50000, idempotency_key="abcdef12345")
    assert body.amount == 50000
    assert body.idempotency_key == "abcdef12345"


def test_topup_create_rejects_non_positive_amount():
    with pytest.raises(ValidationError):
        TopupCreate(amount=0, idempotency_key="abcdef12345")


def test_topup_create_rejects_short_idempotency_key():
    with pytest.raises(ValidationError):
        TopupCreate(amount=50000, idempotency_key="short")


def test_payment_status_enum_values():
    assert PaymentStatus.PENDING == "pending"
    assert PaymentStatus.SUCCEEDED == "succeeded"
    assert PaymentStatus.FAILED == "failed"
    assert PaymentStatus.EXPIRED == "expired"
