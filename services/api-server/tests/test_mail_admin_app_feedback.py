from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest

from app.services import mail


def _feedback(**overrides) -> dict:
    feedback = {
        "id": 128,
        "account_id": 4412,
        "email": "user@example.com",
        "body": "Лента не грузится после обновления, крутится спиннер",
        "status": "new",
        "platform": "ios",
        "os_version": "17.4",
        "app_version": "1.4.2",
        "build_number": "412",
        "device_model": "iPhone 14 Pro",
        "device_id": "7f3a",
        "city_id": 7,
        "created_at": datetime(2026, 9, 5, 9, 31, tzinfo=UTC),
    }
    feedback.update(overrides)
    return feedback


def _media(count: int = 2) -> list[dict]:
    return [{"url": f"https://s3/a{i}.jpg", "thumbnail_url": None} for i in range(count)]


@pytest.mark.asyncio
async def test_sends_one_letter_per_recipient():
    """Отдельное письмо каждому: адреса получателей не видны друг другу."""
    with patch.object(mail.settings, "SUPPORT_ADMIN_EMAILS", "a@x.ru, b@x.ru"), \
            patch.object(mail, "send_email", new=AsyncMock()) as send:
        await mail.send_admin_app_feedback(feedback=_feedback(), media=_media())

    assert send.await_count == 2
    assert [call.kwargs["to"] for call in send.await_args_list] == ["a@x.ru", "b@x.ru"]


@pytest.mark.asyncio
async def test_subject_carries_the_beginning_of_the_complaint():
    """В списке входящих «Проблема №128» не даёт выбрать, что открыть первым."""
    with patch.object(mail.settings, "SUPPORT_ADMIN_EMAILS", "a@x.ru"), \
            patch.object(mail, "send_email", new=AsyncMock()) as send:
        await mail.send_admin_app_feedback(feedback=_feedback(), media=[])

    subject = send.await_args.kwargs["subject"]
    assert subject.startswith("Проблема из приложения №128: ")
    assert "Лента не грузится" in subject


@pytest.mark.asyncio
async def test_letter_contains_text_tech_data_and_photo_links():
    """Решение «беру / не беру» принимают в почте, не открывая браузер."""
    with patch.object(mail.settings, "SUPPORT_ADMIN_EMAILS", "a@x.ru"), \
            patch.object(mail, "send_email", new=AsyncMock()) as send:
        await mail.send_admin_app_feedback(feedback=_feedback(), media=_media())

    kwargs = send.await_args.kwargs
    for part in (kwargs["text"], kwargs["html"]):
        assert "Лента не грузится после обновления" in part
    assert "iPhone 14 Pro" in kwargs["text"]
    assert "1.4.2" in kwargs["text"]
    assert "https://s3/a0.jpg" in kwargs["text"]
    assert "https://s3/a1.jpg" in kwargs["html"]
    assert "mailto:user@example.com" in kwargs["html"]


@pytest.mark.asyncio
async def test_long_body_is_truncated():
    with patch.object(mail.settings, "SUPPORT_ADMIN_EMAILS", "a@x.ru"), \
            patch.object(mail, "send_email", new=AsyncMock()) as send:
        await mail.send_admin_app_feedback(feedback=_feedback(body="я" * 5000), media=[])

    text = send.await_args.kwargs["text"]
    assert "…" in text
    assert "я" * mail._FEEDBACK_PREVIEW_LEN in text
    assert "я" * (mail._FEEDBACK_PREVIEW_LEN + 1) not in text


@pytest.mark.asyncio
async def test_missing_email_says_there_is_nothing_to_answer_to():
    with patch.object(mail.settings, "SUPPORT_ADMIN_EMAILS", "a@x.ru"), \
            patch.object(mail, "send_email", new=AsyncMock()) as send:
        await mail.send_admin_app_feedback(
            feedback=_feedback(email=None, account_id=None), media=[]
        )

    kwargs = send.await_args.kwargs
    assert "почты нет" in kwargs["text"]
    assert "mailto:" not in kwargs["html"]
    assert "Без\n                                            входа" in kwargs["html"] \
        or "Без" in kwargs["html"]


@pytest.mark.asyncio
async def test_empty_tech_fields_are_omitted_not_shown_as_unknown():
    """Старая сборка их не шлёт, и «Устройство: не указано» только занимает место."""
    with patch.object(mail.settings, "SUPPORT_ADMIN_EMAILS", "a@x.ru"), \
            patch.object(mail, "send_email", new=AsyncMock()) as send:
        await mail.send_admin_app_feedback(
            feedback=_feedback(
                os_version=None, build_number=None, device_model=None,
                device_id=None, city_id=None,
            ),
            media=[],
        )

    text = send.await_args.kwargs["text"]
    assert "Устройство" not in text
    assert "Версия приложения: 1.4.2" in text


@pytest.mark.asyncio
async def test_no_recipients_configured_sends_nothing():
    with patch.object(mail.settings, "SUPPORT_ADMIN_EMAILS", ""), \
            patch.object(mail, "send_email", new=AsyncMock()) as send:
        await mail.send_admin_app_feedback(feedback=_feedback(), media=[])

    send.assert_not_awaited()


@pytest.mark.asyncio
async def test_failure_for_one_recipient_does_not_block_the_others():
    with patch.object(mail.settings, "SUPPORT_ADMIN_EMAILS", "a@x.ru, b@x.ru"), \
            patch.object(mail, "send_email",
                         new=AsyncMock(side_effect=[RuntimeError("smtp"), None])) as send:
        await mail.send_admin_app_feedback(feedback=_feedback(), media=[])

    assert send.await_count == 2


@pytest.mark.asyncio
async def test_letter_links_to_the_admin_screen():
    """Ссылка на список, а не на карточку: карточки у обращения нет."""
    with patch.object(mail.settings, "SUPPORT_ADMIN_EMAILS", "a@x.ru"), \
            patch.object(mail.settings, "SITE_URL", "https://erablaga.ru"), \
            patch.object(mail, "send_email", new=AsyncMock()) as send:
        await mail.send_admin_app_feedback(feedback=_feedback(), media=[])

    kwargs = send.await_args.kwargs
    assert "https://erablaga.ru/admin/app-feedback" in kwargs["text"]
    assert "https://erablaga.ru/admin/app-feedback" in kwargs["html"]
