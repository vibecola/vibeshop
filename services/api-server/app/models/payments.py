from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator


class PaymentStatus(StrEnum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    EXPIRED = "expired"


class TopupCreate(BaseModel):
    amount: int = Field(..., gt=0, description="Сумма пополнения в копейках")
    idempotency_key: str = Field(..., min_length=8, max_length=128)


class TopupResponse(BaseModel):
    payment_id: int
    payment_url: str | None
    status: PaymentStatus


class TopupListItem(BaseModel):
    payment_id: int
    amount: int
    status: PaymentStatus
    created_at: datetime
    updated_at: datetime
    # Ссылка на форму оплаты — отдаётся только для pending, чтобы клиент мог
    # продолжить незавершённое пополнение. Для финальных статусов — null.
    payment_url: str | None = None


class TopupListResponse(BaseModel):
    items: list[TopupListItem]
    total: int
    page: int
    page_size: int


class PaymentSettingsUpdateRequest(BaseModel):
    """Частичное обновление: не переданные поля не меняются.

    Поэтому оба поля опциональны — админка правит рубильник, не рискуя
    случайно сбросить минимальную сумму (и наоборот).
    """

    topup_min_kopecks: int | None = Field(
        None, gt=0, description="Минимальная сумма пополнения в копейках"
    )
    topup_enabled: bool | None = Field(
        None, description="false — пополнение баланса отключено"
    )

    @model_validator(mode="after")
    def at_least_one_field(self) -> "PaymentSettingsUpdateRequest":
        if self.topup_min_kopecks is None and self.topup_enabled is None:
            raise ValueError("Нужно передать хотя бы одно поле")
        return self


class PaymentSettingsResponse(BaseModel):
    topup_min_kopecks: int
    topup_enabled: bool
    updated_by: int | None = None
    updated_at: datetime | None = None
