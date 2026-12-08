"""Pydantic-модели статей специалистов (редактор Editor.js)."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.models.mixins import AbsoluteUrlsMixin

MAX_TITLE_LENGTH = 200
MAX_EXCERPT_LENGTH = 240
MAX_AUTHOR_NAME_LENGTH = 200


# --- Nested schemas ---


class ArticleImageItem(AbsoluteUrlsMixin, BaseModel):
    """Загруженная фотография статьи"""

    id: int
    image_url: str
    thumbnail_url: str | None = None


# --- Requests ---


class ArticleCreate(BaseModel):
    """Создание статьи. Все поля опциональны — черновик создаётся пустым."""

    title: str = Field(default="", max_length=MAX_TITLE_LENGTH)
    excerpt: str = Field(default="", max_length=MAX_EXCERPT_LENGTH)
    content: dict[str, Any] | None = None
    cover_image_id: int | None = None
    is_published: bool = False


class ArticleUpdate(BaseModel):
    """Частичное обновление статьи. Незаданные поля не меняются."""

    title: str | None = Field(default=None, max_length=MAX_TITLE_LENGTH)
    excerpt: str | None = Field(default=None, max_length=MAX_EXCERPT_LENGTH)
    content: dict[str, Any] | None = None
    cover_image_id: int | None = None
    is_published: bool | None = None

    # Явный сброс обложки: cover_image_id=null. Отличить «не передано» от
    # «передано null» позволяет model_fields_set в сервисе.

    @field_validator("content")
    @classmethod
    def _validate_content(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        if v is None:
            return v
        blocks = v.get("blocks")
        if not isinstance(blocks, list):
            raise ValueError("content должен содержать список blocks")
        return v


class ArticleAdminCreate(ArticleCreate):
    """Создание статьи администратором от имени произвольного автора."""

    author_name: str = Field(min_length=1, max_length=MAX_AUTHOR_NAME_LENGTH)
    specialist_id: int | None = Field(default=None, ge=1)


class ArticleAdminUpdate(ArticleUpdate):
    """Частичное обновление статьи администратором."""

    author_name: str | None = Field(default=None, min_length=1, max_length=MAX_AUTHOR_NAME_LENGTH)
    specialist_id: int | None = Field(default=None, ge=1)


class ArticleTransferRequest(BaseModel):
    """Передача админской статьи специалисту — полная смена владельца.

    Отдельная ручка, а не specialist_id в ArticleAdminUpdate: тот лишь
    проставляет привязку, оставляя статью админской (created_by_admin=true),
    тогда как передача снимает флаг и отдаёт статью в кабинет специалиста —
    это разные операции с разными проверками (лимит статей у получателя).
    """

    specialist_id: int = Field(ge=1)


# --- Responses ---

# Списочной модели нет: список статей кабинета отдаёт Typesense
# (коллекция articles, scoped-ключ специалиста), как и список проектов.


class ArticleDetailResponse(AbsoluteUrlsMixin, BaseModel):
    """Полная статья вместе с контентом Editor.js"""

    id: int
    share_url: str | None = None
    specialist_id: int | None = None
    author_name: str | None = None
    created_by_admin: bool = False
    title: str
    excerpt: str
    content: dict[str, Any]
    cover_image_id: int | None = None
    cover_url: str | None = None
    is_published: bool
    published_at: datetime | None = None
    views_count: int
    reading_minutes: int
    created_at: datetime
    updated_at: datetime


class ArticlePublicResponse(AbsoluteUrlsMixin, BaseModel):
    """Опубликованная статья для читателя"""

    id: int
    share_url: str | None = None
    title: str
    excerpt: str
    content: dict[str, Any]
    cover_url: str | None = None
    published_at: datetime | None = None
    views_count: int
    reading_minutes: int
    specialist_id: int | None = None
    author_name: str | None = None
    created_by_admin: bool = False
    specialist_name: str | None = None
    specialist_avatar: str | None = None
