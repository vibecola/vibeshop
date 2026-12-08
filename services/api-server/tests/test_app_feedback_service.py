import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.models.app_feedback import MAX_IMAGES, FeedbackCreate, FeedbackStatus
from app.services.app_feedback import AppFeedbackService


def _service(repo=None, oauth_repo=None):
    repo = repo or MagicMock()
    if oauth_repo is None:
        oauth_repo = MagicMock()
        oauth_repo.get_by_id = AsyncMock(return_value=None)
    return AppFeedbackService(repo, oauth_repo)


def _upload(name="a.jpg", content_type="image/jpeg"):
    file = MagicMock()
    file.filename = name
    file.content_type = content_type
    return file


def _created_row(**over):
    row = {"id": 1, "created_at": "2026-09-05T00:00:00+00:00"}
    row.update(over)
    return row


# --- Адрес для ответа ---

@pytest.mark.asyncio
async def test_form_email_wins_over_account_email():
    """Вписанный вручную адрес важнее того, о котором человек мог забыть."""
    oauth_repo = MagicMock()
    oauth_repo.get_by_id = AsyncMock(return_value={"email": "old@e.com"})
    service = _service(oauth_repo=oauth_repo)
    assert await service._resolve_email("new@e.com", 42) == "new@e.com"
    oauth_repo.get_by_id.assert_not_awaited()


@pytest.mark.asyncio
async def test_account_email_used_when_form_empty():
    oauth_repo = MagicMock()
    oauth_repo.get_by_id = AsyncMock(return_value={"email": "acc@e.com"})
    service = _service(oauth_repo=oauth_repo)
    assert await service._resolve_email(None, 42) == "acc@e.com"


@pytest.mark.asyncio
async def test_anonymous_without_email_is_allowed():
    """Отсутствие адреса — законный исход, а не ошибка приёма."""
    service = _service()
    assert await service._resolve_email(None, None) is None


# --- Приём ---

@pytest.mark.asyncio
async def test_create_takes_account_from_session_not_from_body():
    repo = MagicMock()
    repo.create = AsyncMock(return_value=_created_row())
    service = _service(repo=repo)

    await service.create_feedback(
        data=FeedbackCreate(body="ошибка"),
        files=[],
        session={"oauth_account_id": 77},
        client_meta={"platform": "ios", "app_version": "1.4.2", "city_id": "7"},
    )

    fields = repo.create.await_args.kwargs["fields"]
    assert fields["account_id"] == 77
    assert fields["platform"] == "ios"
    assert fields["app_version"] == "1.4.2"
    assert fields["city_id"] == 7  # заголовок приезжает строкой


@pytest.mark.asyncio
async def test_create_without_session_stores_null_account():
    repo = MagicMock()
    repo.create = AsyncMock(return_value=_created_row())
    service = _service(repo=repo)

    await service.create_feedback(
        data=FeedbackCreate(body="не могу войти", email="u@e.com"),
        files=[], session=None, client_meta={},
    )

    fields = repo.create.await_args.kwargs["fields"]
    assert fields["account_id"] is None
    assert fields["email"] == "u@e.com"


@pytest.mark.asyncio
async def test_more_than_max_images_rejected():
    service = _service()
    with pytest.raises(HTTPException) as exc:
        await service._upload_images([_upload() for _ in range(MAX_IMAGES + 1)])
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_disallowed_content_type_rejected_before_upload():
    service = _service()
    with pytest.raises(HTTPException) as exc:
        await service._upload_images([_upload("v.mp4", "video/mp4")])
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_images_keep_their_order():
    """sort_order обязан остаться авторским: скриншоты — это последовательность."""
    service = _service()
    with patch(
        "app.services.app_feedback.upload_image_stream",
        new=AsyncMock(side_effect=[
            {"public_url": "u1", "variants": {"thumbnail": "t1"}},
            {"public_url": "u2", "variants": {}},
        ]),
    ):
        media = await service._upload_images([_upload("1.jpg"), _upload("2.jpg")])
    assert media == [
        {"url": "u1", "thumbnail_url": "t1"},
        {"url": "u2", "thumbnail_url": None},
    ]


@pytest.mark.asyncio
async def test_empty_file_slots_are_ignored():
    """Клиент, приславший поле files без файла, не должен получать 400."""
    service = _service()
    assert await service._upload_images([_upload(name="")]) == []


# --- Разбор ---

@pytest.mark.asyncio
async def test_list_requires_admin():
    service = _service()
    with pytest.raises(HTTPException) as exc:
        await service.list_feedback(
            status=None, limit=50, offset=0,
            current_user={"id": 1, "user_type": "company"},
        )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_list_passes_status_value_and_clamps_limit():
    repo = MagicMock()
    repo.list_feedback = AsyncMock(return_value=([], 0))
    service = _service(repo=repo)

    result = await service.list_feedback(
        status=FeedbackStatus.RESOLVED, limit=5000, offset=-1,
        current_user={"id": 1, "user_type": "admin"},
    )

    kwargs = repo.list_feedback.await_args.kwargs
    assert kwargs["status"] == "resolved"
    assert kwargs["limit"] == 100
    assert kwargs["offset"] == 0
    assert result.total == 0


@pytest.mark.asyncio
async def test_list_without_filter_asks_for_all():
    repo = MagicMock()
    repo.list_feedback = AsyncMock(return_value=([], 0))
    service = _service(repo=repo)
    await service.list_feedback(
        status=None, limit=50, offset=0, current_user={"id": 1, "user_type": "admin"},
    )
    assert repo.list_feedback.await_args.kwargs["status"] is None


@pytest.mark.asyncio
async def test_update_status_missing_row_is_404():
    repo = MagicMock()
    repo.set_status = AsyncMock(return_value=None)
    service = _service(repo=repo)
    with pytest.raises(HTTPException) as exc:
        await service.update_status(
            9, status=FeedbackStatus.RESOLVED, current_user={"id": 3, "user_type": "admin"},
        )
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_update_status_records_the_admin():
    repo = MagicMock()
    repo.set_status = AsyncMock(return_value={
        "id": 9, "status": "resolved", "body": "b", "created_at": "2026-09-05T00:00:00+00:00",
        "media": [],
    })
    service = _service(repo=repo)
    item = await service.update_status(
        9, status=FeedbackStatus.RESOLVED, current_user={"id": 3, "user_type": "admin"},
    )
    assert repo.set_status.await_args.kwargs["admin_id"] == 3
    assert item.status == FeedbackStatus.RESOLVED


# --- Письмо команде поддержки ---

@pytest.mark.asyncio
async def test_create_sends_admin_email_with_the_saved_row():
    """Письмо получает вставленную строку целиком — перечитывать её незачем."""
    row = _created_row(body="ошибка", platform="ios", email="u@e.com")
    repo = MagicMock()
    repo.create = AsyncMock(return_value=row)
    service = _service(repo=repo)

    with patch("app.services.app_feedback.mail.send_admin_app_feedback",
               new=AsyncMock()) as send:
        await service.create_feedback(
            data=FeedbackCreate(body="ошибка"), files=[], session=None,
            client_meta={"platform": "ios"},
        )
        await asyncio.sleep(0)  # даём отработать fire-and-forget таску

    send.assert_awaited_once()
    assert send.await_args.kwargs["feedback"] is row


@pytest.mark.asyncio
async def test_dead_smtp_does_not_break_the_intake():
    """Обращение уже принято; недоступная почта не должна стать ошибкой у клиента."""
    repo = MagicMock()
    repo.create = AsyncMock(return_value=_created_row())
    service = _service(repo=repo)

    with patch("app.services.app_feedback.mail.send_admin_app_feedback",
               new=AsyncMock(side_effect=RuntimeError("smtp down"))):
        result = await service.create_feedback(
            data=FeedbackCreate(body="ошибка"), files=[], session=None, client_meta={},
        )
        await asyncio.sleep(0)

    assert result.id == 1


@pytest.mark.asyncio
async def test_heic_from_iphone_is_accepted():
    """Айфон снимает в HEIC; перекодирует его сервер, а не приложение."""
    service = _service()
    with patch(
        "app.services.app_feedback.upload_image_stream",
        new=AsyncMock(return_value={"public_url": "u", "variants": {}}),
    ):
        media = await service._upload_images([_upload("IMG_0001.HEIC", "image/heic")])
    assert media == [{"url": "u", "thumbnail_url": None}]


@pytest.mark.asyncio
async def test_service_token_admin_writes_null_instead_of_user_zero():
    """`require_admin` даёт сервисному токену id 0, а resolved_by смотрит в mydb.users."""
    repo = MagicMock()
    repo.set_status = AsyncMock(return_value={
        "id": 4, "status": "resolved", "body": "b",
        "created_at": "2026-09-05T00:00:00+00:00", "media": [],
    })
    service = _service(repo=repo)

    await service.update_status(
        4, status=FeedbackStatus.RESOLVED,
        current_user={"id": 0, "user_type": "admin", "service": True},
    )

    assert repo.set_status.await_args.kwargs["admin_id"] is None
