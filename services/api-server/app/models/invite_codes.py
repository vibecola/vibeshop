from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.specialists import SpecialistRole
from app.models.users import validate_username


class InviteTargetType(str, Enum):
    SPECIALIST = "specialist"
    COMPANY = "company"


class InviteCodeCreate(BaseModel):
    target_type: InviteTargetType = Field(
        InviteTargetType.SPECIALIST,
        description="Тип пользователя, для которого создаётся инвайт",
    )
    role: SpecialistRole | None = Field(
        None,
        description="Роль специалиста (обязательна для target_type=specialist)",
    )
    company_name: str | None = Field(None, max_length=255)
    count: int = Field(1, ge=1, le=100, description="Количество генерируемых кодов")

    @model_validator(mode="after")
    def validate_role_for_target(self):
        if self.target_type == InviteTargetType.SPECIALIST and self.role is None:
            raise ValueError("Поле 'role' обязательно для инвайт-кодов специалистов")
        if self.target_type == InviteTargetType.COMPANY and self.role is not None:
            raise ValueError("Поле 'role' не должно быть указано для инвайт-кодов компаний")
        return self


class InviteCodeResponse(BaseModel):
    id: int
    invite_code: str
    invite_url: str
    target_type: str
    role: str | None
    company_name: str | None
    is_used: bool
    created_at: datetime
    used_at: datetime | None


class InviteCodeInfoResponse(BaseModel):
    target_type: InviteTargetType
    role: str | None = None
    company_name: str | None = None


class RegisterWithInviteRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=8)
    invite_code: str = Field(..., min_length=1)
    cap_token: str | None = Field(None, description="Токен проверки капчи")

    @field_validator("username")
    @classmethod
    def username_valid(cls, v: str) -> str:
        return validate_username(v)


class RegisterWithInviteResponse(BaseModel):
    id: int
    username: str | None = None
    user_type: str
    role: str | None = None
