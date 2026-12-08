from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator, model_validator


class TicketStatus(StrEnum):
    NEW = "new"
    IN_PROGRESS = "in_progress"
    CLOSED = "closed"


class AuthorRole(StrEnum):
    USER = "user"
    ADMIN = "admin"
    SYSTEM = "system"


class TicketCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=10000)
    image_urls: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("title", "body")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Поле не может быть пустым")
        return v


class MessageCreate(BaseModel):
    body: str = Field(default="", max_length=10000)
    image_urls: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _body_or_images(self):
        if not self.body.strip() and not self.image_urls:
            raise ValueError("Сообщение должно содержать текст или изображение")
        self.body = self.body.strip()
        return self


class MessageEdit(BaseModel):
    body: str = Field(min_length=1, max_length=10000)

    @field_validator("body")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Текст не может быть пустым")
        return v


class NoteUpdate(BaseModel):
    note: str = Field(default="", max_length=5000)


class MarkReadRequest(BaseModel):
    """Явная отметка «дочитал до сообщения N».

    Раньше отметку ставил любой GET карточки или опроса, из-за чего её ставила
    и фоновая вкладка, и догоняющий запрос после разрыва связи. Теперь это
    отдельное действие клиента, а он шлёт его только когда тикет действительно
    открыт и виден.
    """

    last_message_id: int = Field(ge=0)


class MarkReadResponse(BaseModel):
    """Позиция, которая реально записалась.

    Может быть меньше запрошенной: сервер не даёт «прочитать» сообщение,
    которого ещё нет, и не откатывает позицию назад.
    """

    last_read_id: int


class MediaResponse(BaseModel):
    url: str
    thumbnail_url: str | None = None


class MessageResponse(BaseModel):
    id: int
    author_role: AuthorRole
    author_id: int
    body: str
    is_mine: bool
    is_edited: bool
    is_deleted: bool
    created_at: datetime
    media: list[MediaResponse] = Field(default_factory=list)


class TicketListItem(BaseModel):
    id: int
    title: str
    status: TicketStatus
    last_message_at: datetime
    unread_count: int = 0
    # Вторая строка в списке обращений: начало последнего не удалённого
    # сообщения и чья это реплика. Без них строка знает только заголовок,
    # заведённый один раз при создании, и список перестаёт отвечать на вопрос
    # «что там нового» — ради которого его и открывают.
    #
    # Пустой текст при заполненной роли — сообщение было только из фотографий;
    # отдельного признака для этого нет намеренно, пары достаточно.
    last_message_preview: str = ""
    last_message_author_role: AuthorRole | None = None


class TicketDetailResponse(BaseModel):
    id: int
    title: str
    status: TicketStatus
    assigned_to: int | None = None
    created_at: datetime
    messages: list[MessageResponse] = Field(default_factory=list)
    unread_count: int = 0
    # Докуда дочитал собеседник: клиент рисует ✓✓ на своих сообщениях с id не
    # больше этого. None — читать пока некому (тикет не назначен) либо он ещё
    # не открывал переписку.
    peer_last_read_id: int | None = None


class AdminTicketListItem(TicketListItem):
    """Элемент очереди администратора: к базовому добавляются автор и исполнитель."""

    assigned_to: int | None = None
    author_id: int = 0
    author_name: str = ""
    author_kind: str = "user"  # company | expert | master | admin | user


class AdminTicketDetailResponse(TicketDetailResponse):
    """Карточка обращения для админки: автор, исполнитель, внутренняя заметка."""

    author_id: int = 0
    author_name: str = ""
    author_kind: str = "user"
    assignee_name: str | None = None
    internal_note: str = ""


class AdminInfo(BaseModel):
    id: int
    name: str


class UnreadCountResponse(BaseModel):
    count: int


class AdminUnreadResponse(UnreadCountResponse):
    """Бейдж администратора с разбивкой.

    `count` — то же число, что и раньше, чтобы старый фронт не менять. Разбивка
    нужна очереди: «новые обращения» и «непрочитанные ответы» — разные поводы
    открыть раздел, а суммой они неразличимы.
    """

    new_tickets: int = 0
    unread_messages: int = 0


class RevisionResponse(BaseModel):
    previous_body: str
    edited_at: datetime


class AiSummaryResponse(BaseModel):
    """Выжимка переписки. Нигде не хранится: живёт только в ответе."""

    summary: str


class AiRewriteRequest(BaseModel):
    text: str


class AiRewriteResponse(BaseModel):
    text: str
