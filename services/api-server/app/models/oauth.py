from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.users import validate_email


class VKAuthRequest(BaseModel):
    """Данные от мобилки после VK ID login."""
    code: str = Field(..., min_length=1)
    code_verifier: str = Field(
        ..., min_length=43, max_length=128, pattern=r"^[A-Za-z0-9_\-]+$"
    )
    device_id: str = Field(..., min_length=1)
    redirect_uri: str = Field(..., min_length=1)
    state: str | None = Field(None, min_length=32, pattern=r"^[A-Za-z0-9_\-]+$")
    platform: Literal["ios", "android"] = Field(...)
    model_config = {"json_schema_extra": {"examples": [{
        "code": "abc123",
        "code_verifier": "a" * 43,
        "device_id": "dev-xyz",
        "redirect_uri": "https://buildshop.app/auth/vk/callback",
    }]}}


class MobileUserInfo(BaseModel):
    """Данные мобильного пользователя, возвращаемые клиенту.

    Для OAuth-провайдеров заполняется из профиля VK/Yandex, для провайдера
    `local` — из самого аккаунта (login, email, full_name, phone).
    """
    provider: str
    provider_user_id: str
    login: str = ""
    first_name: str = ""
    last_name: str = ""
    avatar: str = ""
    email: str = ""
    phone: str = ""
    qr_code: str = ""


class EmailLoginRequest(BaseModel):
    """Инициация входа по email-коду. device_id/platform опциональны —
    привязывают будущую сессию к устройству, как при OAuth-входе."""
    email: str = Field(..., description="Email для входа")
    device_id: str | None = Field(None, min_length=1, description="Идентификатор устройства")
    platform: Literal["ios", "android"] | None = Field(None, description="Платформа устройства")

    @field_validator("email")
    @classmethod
    def email_valid(cls, v: str) -> str:
        return validate_email(v)

    model_config = {"json_schema_extra": {"examples": [{"email": "ivan@example.com"}]}}


class EmailLoginInitResponse(BaseModel):
    """Ответ на инициацию: session_id, которым клиент подтверждает код."""
    session_id: str
    expires_in: int
    # Через сколько секунд можно запросить код повторно (антиспам).
    retry_after: int


class EmailLoginVerifyRequest(BaseModel):
    """Подтверждение входа: session_id из инициации + код из письма."""
    session_id: str = Field(..., min_length=1)
    code: str = Field(..., pattern=r"^\d{6}$", description="6-значный код из письма")


class OAuthLoginResponse(BaseModel):
    """Ответ на успешный VK-логин. Токен возвращается в теле — мобилка хранит в Keychain/Keystore."""
    access_token: str
    refresh_token: str
    user: MobileUserInfo
    is_new: bool


class CustomerProfileUpdate(BaseModel):
    full_name: str | None = Field(None, min_length=1, max_length=200)
    phone: str | None = Field(None, min_length=5, max_length=32)
    delivery_address: str | None = Field(None, min_length=1, max_length=1000)
    delivery_latitude: float | None = Field(None, ge=-90, le=90)
    delivery_longitude: float | None = Field(None, ge=-180, le=180)

    @model_validator(mode="after")
    def validate_delivery_fields(self):
        has_address = self.delivery_address is not None
        has_lat = self.delivery_latitude is not None
        has_lon = self.delivery_longitude is not None
        has_any = has_address or has_lat or has_lon
        has_all = has_address and has_lat and has_lon
        if has_any and not has_all:
            raise ValueError(
                "delivery_address, delivery_latitude и delivery_longitude передаются только вместе"
            )
        return self


class CustomerProfileResponse(BaseModel):
    full_name: str | None = None
    phone: str | None = None
    delivery_address: str | None = None
    delivery_latitude: float | None = None
    delivery_longitude: float | None = None
    qr_code: str = ""


class MobileAccountDeletionResponse(BaseModel):
    """Ответ на удаление аккаунта. Аккаунт отключён сразу, перс. данные
    хранятся ещё `days_left` дней (грейс на восстановление повторным входом),
    затем обезличиваются."""
    deleted_at: str
    days_left: int = 30


class OAuthRefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=1)


class OAuthRefreshResponse(BaseModel):
    access_token: str
    refresh_token: str
