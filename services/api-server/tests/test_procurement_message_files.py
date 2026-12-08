"""Вложения в обсуждении заявки: фото и PDF у сообщения (скрепка у поля ввода)."""
# ruff: noqa: F811 — фикстуры сервиса дизайнера импортированы из его тестов

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.models.procurement import MAX_MESSAGE_FILES, ProcurementMessageCreate, ProcurementMessageResponse
from app.repositories.account_content import _REFERENCED_ELSEWHERE_SQL
from app.repositories.procurement import ProcurementRepository
from tests.test_procurement_designer_service import (  # noqa: F401 — фикстуры сервиса дизайнера
    NOW,
    SPECIALIST_USER,
    catalog,
    categorizer,
    conn,
    notifier,
    pool,
    repo,
    service_n,
    specialists,
)

ROOT = Path(__file__).resolve().parents[1]
PHOTO = {"url": "https://s3/b/images/a.jpg", "thumbnail_url": "https://s3/b/images/a_thumb512.webp",
         "kind": "image", "original_name": "диван.jpg"}
VERIFIED = PHOTO | {"size_bytes": 0, "status": "ready"}
MESSAGE = {
    "id": 3, "request_id": 5, "company_id": 2, "sender_role": "designer", "text": "",
    "quote_text": None, "quote_sender": None, "read_at": None, "created_at": NOW, "edited_at": None,
    "files": [{k: VERIFIED[k] for k in ("url", "thumbnail_url", "kind", "original_name", "size_bytes")}],
}


def test_message_needs_text_or_a_file():
    with pytest.raises(ValidationError):
        ProcurementMessageCreate(text="   ")
    assert ProcurementMessageCreate(files=[PHOTO]).text == ""
    assert ProcurementMessageCreate(text="Вот фото", files=[PHOTO]).files[0].kind == "image"


def test_message_files_are_limited():
    many = [
        PHOTO | {"url": f"https://s3/b/images/{i}.jpg", "thumbnail_url": None} for i in range(MAX_MESSAGE_FILES + 1)
    ]
    with pytest.raises(ValidationError):
        ProcurementMessageCreate(files=many)


def test_response_without_files_reads_as_empty_list():
    assert ProcurementMessageResponse(**(MESSAGE | {"text": "Привет", "files": []})).files == []
    legacy = {k: v for k, v in MESSAGE.items() if k != "files"} | {"text": "Привет"}
    assert ProcurementMessageResponse(**legacy).files == []


@pytest.mark.asyncio
async def test_designer_sends_a_photo_checked_against_the_bucket(service_n, repo, notifier):
    repo.request_chat_open.return_value = True
    repo.create_thread_message.return_value = dict(MESSAGE)
    repo.get_company_owner_user_id.return_value = 20
    verify = AsyncMock(return_value=[VERIFIED])
    with patch("app.services.procurement_designer.verify_uploaded", verify):
        resp = await service_n.send_request_message(SPECIALIST_USER, 5, 2, ProcurementMessageCreate(files=[PHOTO]))
    # Адрес пишет клиент: без сверки в обсуждение можно было бы вписать чужой файл.
    assert verify.await_args.args[0][0].url == PHOTO["url"]
    assert repo.create_thread_message.await_args.kwargs["files"] == [VERIFIED]
    assert resp.files[0].original_name == "диван.jpg"


@pytest.mark.asyncio
async def test_bad_file_is_refused_before_writing(service_n, repo, notifier):
    repo.request_chat_open.return_value = True
    verify = AsyncMock(side_effect=HTTPException(422, "Файл нужно загрузить заново: адрес не наш"))
    with patch("app.services.procurement_designer.verify_uploaded", verify), pytest.raises(HTTPException):
        await service_n.send_request_message(SPECIALIST_USER, 5, 2, ProcurementMessageCreate(files=[PHOTO]))
    repo.create_thread_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_text_message_does_not_touch_the_bucket(service_n, repo, notifier):
    repo.request_chat_open.return_value = True
    repo.create_thread_message.return_value = dict(MESSAGE, text="Привет", files=[])
    verify = AsyncMock()
    with patch("app.services.procurement_designer.verify_uploaded", verify):
        await service_n.send_request_message(SPECIALIST_USER, 5, 2, ProcurementMessageCreate(text="Привет"))
    verify.assert_not_awaited()
    assert repo.create_thread_message.await_args.kwargs["files"] == []


@pytest.mark.asyncio
async def test_repository_stores_only_file_fields(pool):
    pool.fetchrow = AsyncMock(return_value=dict(MESSAGE))
    await ProcurementRepository(pool).create_thread_message(5, 2, "designer", "", files=[VERIFIED])
    sql, *args = pool.fetchrow.await_args.args
    assert "files" in sql and "$7::jsonb" in sql
    # Служебное `status` из сверки в сообщение не попадает.
    assert args[-1] == [{k: VERIFIED[k] for k in ("url", "thumbnail_url", "kind", "original_name", "size_bytes")}]


def test_thread_preview_names_an_attachment_without_text():
    from app.repositories.procurement import _MESSAGE_PREVIEW_SQL

    assert "'Фото'" in _MESSAGE_PREVIEW_SQL and "'Файл'" in _MESSAGE_PREVIEW_SQL


def test_message_files_count_as_referenced():
    """Удаление аккаунта не стирает фото, которое осталось в переписке у собеседника."""
    assert "procurement_request_messages" in _REFERENCED_ELSEWHERE_SQL
    assert "jsonb_array_elements(prm.files)" in _REFERENCED_ELSEWHERE_SQL


def test_migration_allows_empty_text_only_with_a_file():
    sql = (ROOT / "migrations" / "225_procurement_message_files.sql").read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS files jsonb NOT NULL DEFAULT '[]'::jsonb" in sql
    assert "DROP CONSTRAINT IF EXISTS procurement_request_messages_text_check" in sql
    assert "char_length(text) >= 1 OR jsonb_array_length(files) BETWEEN 1 AND 10" in sql
