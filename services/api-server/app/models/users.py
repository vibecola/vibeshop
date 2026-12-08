import re
from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_\-а-яА-ЯёЁ]+$")
# Намеренно простая проверка: «есть @, есть точка в домене, нет пробелов».
# Полную валидацию (MX и пр.) делать смысла нет — адрес всё равно
# подтверждается кодом, отправленным на него.
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validate_username(value: str) -> str:
    if not USERNAME_PATTERN.match(value):
        raise PydanticCustomError(
            "username_invalid",
            "Имя пользователя может содержать только буквы (латинские или русские), "
            "цифры, дефис и нижнее подчёркивание",
        )
    return value


def validate_username_or_email(value: str) -> str:
    """Для входа: разрешаем либо корректный логин, либо корректный email."""
    if USERNAME_PATTERN.match(value):
        return value
    if EMAIL_PATTERN.match(value.strip()) and len(value) <= 255:
        return value.strip().lower()
    raise PydanticCustomError(
        "login_invalid",
        "Введите корректный логин или адрес электронной почты",
    )


def validate_email(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 255 or not EMAIL_PATTERN.match(value):
        raise PydanticCustomError(
            "email_invalid",
            "Некорректный адрес электронной почты",
        )
    return value


# --- Enums ---
class UserType(StrEnum):
    SPECIALIST = "specialist"
    ADMIN = "admin"
    COMPANY = "company"


# --- User Schemas ---
class UserRegister(BaseModel):
    """Модель для регистрации пользователя"""
    username: str = Field(..., min_length=3, max_length=50, description="Имя пользователя")
    password: str = Field(..., min_length=8, description="Пароль")

    @field_validator("username")
    @classmethod
    def username_valid(cls, v: str) -> str:
        return validate_username(v)

    token: str = Field(..., description="Токен админа")
    user_type: UserType = Field(..., description="Тип пользователя")

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "username": "john_doe",
                    "password": "SecurePass123",
                    "token": "supersecrettoken",
                    "user_type": "specialist",
                }
            ]
        }
    }


class UserLogin(BaseModel):
    """Модель для входа пользователя"""
    username: str = Field(..., max_length=255, description="Логин или email")
    password: str = Field(..., description="Пароль")
    cap_token: str | None = Field(None, description="Токен проверки")
    keep_current: bool = Field(
        False,
        description="Добавить аккаунт, не выходя из текущего: текущий вход браузера откладывается",
    )

    @field_validator("username")
    @classmethod
    def username_valid(cls, v: str) -> str:
        return validate_username_or_email(v)

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "username": "john_doe",
                    "password": "SecurePass123",
                }
            ]
        }
    }


class ChangePasswordRequest(BaseModel):
    """Смена пароля пользователя"""
    old_password: str = Field(..., description="Текущий пароль (для проверки)")
    new_password: str = Field(..., min_length=8, description="Новый пароль")


class EmailProblem(BaseModel):
    """Почта пользователя не принимает наши письма (отказ доставки) — для плашки в кабинете."""

    address: str
    reason: str
    bounced_at: datetime


class UserResponse(BaseModel):
    id: int
    username: str | None = None
    user_type: UserType
    email: str | None = None
    deleted_at: datetime | None = None
    # Пилот комплектации: показывать ли раздел в меню. Только в /users/me.
    procurement: bool = False
    # Письма на текущий адрес возвращаются отказом. Только в /users/me.
    email_problem: EmailProblem | None = None
    # Кабинет закрыт окном согласия с политикой конфиденциальности, пока
    # человек не примет текущую редакцию. Только в /users/me.
    privacy_consent_required: bool = False
    privacy_policy_version: str | None = None


class PrivacyConsentRequest(BaseModel):
    """Согласие с политикой конфиденциальности сайта (окно после входа в кабинет)."""
    version: str = Field(..., min_length=1, max_length=32, description="Редакция, которую видел человек")
    accepted: Literal[True] = Field(..., description="Отметка «Согласен». false не принимается")


class EmailRegisterRequest(BaseModel):
    """Шаг 1 регистрации по email: отправка кода подтверждения.

    Аккаунт на этом этапе НЕ создаётся — данные кладутся в Redis до ввода кода.
    Роль определяется инвайт-кодом (как и в регистрации по логину).
    """
    email: str = Field(..., description="Адрес электронной почты (он же логин)")
    password: str = Field(..., min_length=8, description="Пароль")
    invite_code: str = Field(..., min_length=1, description="Инвайт-код")
    cap_token: str | None = Field(None, description="Токен проверки капчи")

    @field_validator("email")
    @classmethod
    def email_valid(cls, v: str) -> str:
        return validate_email(v)


class EmailRegisterConfirmRequest(BaseModel):
    """Шаг 2 регистрации по email: подтверждение 6-значным кодом.

    При совпадении кода создаётся аккаунт и гасится инвайт-код.
    """
    email: str = Field(..., description="Адрес, на который отправлялся код")
    code: str = Field(..., min_length=6, max_length=6, description="6-значный код из письма")
    keep_current: bool = Field(
        False,
        description="Регистрация из «Добавить аккаунт»: текущий вход браузера откладывается",
    )

    @field_validator("email")
    @classmethod
    def email_valid(cls, v: str) -> str:
        return validate_email(v)

    @field_validator("code")
    @classmethod
    def code_valid(cls, v: str) -> str:
        if not v.isdigit():
            raise PydanticCustomError("code_invalid", "Код должен состоять из 6 цифр")
        return v


class EmailChangeRequest(BaseModel):
    """Запрос на смену почты — генерирует код подтверждения."""
    new_email: str = Field(..., description="Новый адрес электронной почты")
    password: str | None = Field(
        None,
        description="Текущий пароль — обязателен при смене уже привязанного адреса",
    )

    @field_validator("new_email")
    @classmethod
    def new_email_valid(cls, v: str) -> str:
        return validate_email(v)


class EmailChangeConfirmRequest(BaseModel):
    """Подтверждение смены почты 6-значным кодом."""
    code: str = Field(..., min_length=6, max_length=6, description="6-значный код из письма")

    @field_validator("code")
    @classmethod
    def code_valid(cls, v: str) -> str:
        if not v.isdigit():
            raise PydanticCustomError("code_invalid", "Код должен состоять из 6 цифр")
        return v


class Token(BaseModel):
    access_token: str
    token_type: str


class SessionStateResponse(BaseModel):
    """GET /api/auth/session: есть ли у браузера сессия. Кто вошёл — не здесь, а в /users/me."""

    authenticated: bool
    refreshable: bool


class PasswordResetTokenResponse(BaseModel):
    token: str
    user_id: int
    created_at: datetime
    expires_at: datetime


class PasswordResetTokenRequest(BaseModel):
    """Параметры для получения/генерации токена сброса пароля."""
    force_regenerate: bool = Field(
        False,
        description="Если true — удаляет существующий активный токен и создаёт новый",
    )


class AdminEmailBindRequest(BaseModel):
    """Привязка почты к аккаунту администратором.

    Пароля здесь нет намеренно: код подтверждения и текущий пароль стерегут
    смену почты самим человеком (`EmailChangeRequest`), а админ и так может
    выдать этому аккаунту ссылку смены пароля. Требовать с него ещё и код,
    уходящий на чужой ящик, значило бы запереть привязку за письмом, которого
    админ не увидит.
    """
    email: str = Field(..., description="Адрес электронной почты")

    @field_validator("email")
    @classmethod
    def email_valid(cls, v: str) -> str:
        return validate_email(v)


class AdminEmailBindResponse(BaseModel):
    """Что стало с почтой аккаунта после привязки."""
    user_id: int
    email: str


class ResetPasswordRequest(BaseModel):
    """Сброс пароля через токен."""
    token: str = Field(..., description="UUID-токен из ссылки администратора")
    new_password: str = Field(..., min_length=8, description="Новый пароль")
    confirm_new_password: str = Field(..., description="Повтор нового пароля")


class ForgotPasswordRequest(BaseModel):
    """Запрос ссылки для восстановления пароля по email."""
    email: str = Field(..., description="Адрес электронной почты аккаунта")
    cap_token: str | None = Field(None, description="Токен проверки капчи")

    @field_validator("email")
    @classmethod
    def email_valid(cls, v: str) -> str:
        return validate_email(v)
