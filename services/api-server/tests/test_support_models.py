import pytest
from pydantic import ValidationError

from app.models.support import (
    TicketCreate, MessageCreate, MessageEdit,
    TicketStatus, AuthorRole, NoteUpdate,
)


def test_ticket_status_values():
    assert TicketStatus.NEW == "new"
    assert TicketStatus.IN_PROGRESS == "in_progress"
    assert TicketStatus.CLOSED == "closed"


def test_ticket_create_requires_title():
    with pytest.raises(ValidationError):
        TicketCreate(title="", body="hi")


def test_ticket_create_trims_and_limits_title():
    t = TicketCreate(title="  Проблема  ", body="текст", image_urls=[])
    assert t.title == "Проблема"


def test_message_create_allows_empty_body_with_images():
    m = MessageCreate(body="", image_urls=["https://x/y.jpg"])
    assert m.image_urls == ["https://x/y.jpg"]


def test_message_create_rejects_empty_body_and_no_images():
    with pytest.raises(ValidationError):
        MessageCreate(body="   ", image_urls=[])


def test_message_edit_requires_nonempty_body():
    with pytest.raises(ValidationError):
        MessageEdit(body="   ")
