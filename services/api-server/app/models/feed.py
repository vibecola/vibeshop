"""DTO ленты проектов и отображение таба (`kind`) на поля БД.

`kind` — закрытый список табов приложения. Какие строки таблицы за ним стоят
(`type`, `is_idea`), решает сервер: клиент больше не знает про filter_by.
`interior` — это идеи (`is_idea = true`) любого типа; три остальных — проекты
(`is_idea = false`) соответствующего типа.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from app.models.mixins import AbsoluteUrlsMixin

PLATFORM_AUTHOR_NAME = "Благоустрой"
PLATFORM_AVATAR_URL = "https://erablaga.ru/static/logo.png"


@dataclass(frozen=True)
class ProjectFacts:
    """Факты о проекте, из которых считается заполненность (services/feed/quality.py)."""

    description_len: int
    image_count: int
    attribute_count: int
    technology_count: int
    plan_count: int
    product_count: int


class FeedKind(str, Enum):  # noqa: UP042
    DESIGN = "design"
    ARCHITECTURE = "architecture"
    LANDSCAPE = "landscape"
    INTERIOR = "interior"


_KIND_TO_TYPE: dict[FeedKind, str] = {
    FeedKind.DESIGN: "design_project",
    FeedKind.ARCHITECTURE: "architectural_solution",
    FeedKind.LANDSCAPE: "landscape_project",
}
_TYPE_TO_KIND = {v: k for k, v in _KIND_TO_TYPE.items()}


def kind_filter(kind: FeedKind) -> tuple[str | None, bool]:
    """(project_type, is_idea) для SQL-фильтра кандидатов."""
    if kind is FeedKind.INTERIOR:
        return None, True
    return _KIND_TO_TYPE[kind], False


def kind_from_row(row: Mapping) -> FeedKind:
    if bool(row.get("is_idea")):
        return FeedKind.INTERIOR
    return _TYPE_TO_KIND.get(str(row.get("type") or ""), FeedKind.DESIGN)


class FeedImage(BaseModel):
    url: str
    thumbnail_url: str


class FeedAuthor(BaseModel):
    type: Literal["specialist", "platform"]
    id: int | None = None
    name: str
    avatar_url: str | None = None
    is_verified: bool = False


class FeedAttribute(BaseModel):
    type_id: int
    type_name: str
    value: str


class FeedProjectItem(AbsoluteUrlsMixin, BaseModel):
    id: int
    kind: FeedKind
    title: str
    description: str | None = None
    images: list[FeedImage] = Field(default_factory=list)
    author: FeedAuthor
    attributes: list[FeedAttribute] = Field(default_factory=list)
    product_count: int = 0
    share_code: str | None = None
    share_url: str | None = None
    position: int


class ProjectsFeedResponse(BaseModel):
    feed_id: str
    algo: str
    items: list[FeedProjectItem]
    next_cursor: str | None = None
