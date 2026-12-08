from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    StringConstraints,
    field_validator,
    model_validator,
)

NotificationCategory = Literal["campaign", "order_status", "photo_status"]


class NotificationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PreferenceUpdate(NotificationInput):
    enabled: StrictBool | None = None
    categories: dict[NotificationCategory, StrictBool] = Field(default_factory=dict)

    @model_validator(mode="after")
    def require_change(self):
        if self.enabled is None and not self.categories:
            raise ValueError("Укажите общий переключатель или настройки типов уведомлений")
        return self


class PreferenceResponse(BaseModel):
    enabled: bool
    updated_at: datetime | None
    categories: dict[str, bool]


class DeviceRegistration(NotificationInput):
    token: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4096)] = ""
    environment: Literal["production", "sandbox"] = "production"
    os_allowed: StrictBool


class InstallationRegistration(NotificationInput):
    token: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4096)] | None = None
    provider: Literal["apns", "fcm"] | None = None
    environment: Literal["production", "sandbox"] | None = None
    enabled: StrictBool | None = None
    consent: StrictBool | None = None
    registration_key: SecretStr | None = None


class InstallationCredential(BaseModel):
    installation_token: str


class AudienceResponse(BaseModel):
    enabled_accounts: int
    os_allowed_accounts: int
    reachable_accounts: int
    guest_allowed_installations: int = 0
    guest_reachable_installations: int = 0
    reachable_devices: int = 0


class CampaignInput(NotificationInput):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=360)]
    deep_link: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
    expires_at: AwareDatetime


class CampaignResponse(BaseModel):
    id: str
    title: str
    body: str
    deep_link: str
    expires_at: datetime | None
    created_at: datetime | None
    started_at: datetime | None
    status: str
    accepted: int
    pending: int
    skipped: int
    failed: int
    target_account_id: str | None = None


class CampaignListResponse(BaseModel):
    campaigns: list[CampaignResponse]


class TestNotificationInput(NotificationInput):
    account_id: Annotated[int, Field(ge=1, le=2**63 - 1)]

    @field_validator("account_id", mode="before")
    @classmethod
    def require_account_id(cls, value: object) -> object:
        if type(value) is int or (isinstance(value, str) and value.isascii() and value.isdecimal()):
            return value
        raise ValueError("Укажите числовой ID аккаунта")


class AccountPushInput(TestNotificationInput):
    request_id: UUID
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=360)]
    deep_link: Annotated[str, StringConstraints(strip_whitespace=True, max_length=512)] = ""
