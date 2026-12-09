from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from catalog_importer.api.schemas import (
    CancelImagesResponse,
    CompanyImportersResponse,
    FeedSourceCreate,
    FeedSourceListResponse,
    FeedSourceResponse,
    FeedSourceUpdate,
    JobAcceptedResponse,
    JobDeleteResponse,
    JobStatusResponse,
    SetCompanyCustomImporterRequest,
)


def test_job_accepted_response_fields() -> None:
    response = JobAcceptedResponse(
        job_id="abc",
        phase="validate",
        status="queued",
        importer_slug="xlsx",
        queue_position=1,
    )

    assert response.model_dump() == {
        "job_id": "abc",
        "phase": "validate",
        "status": "queued",
        "importer_slug": "xlsx",
        "queue_position": 1,
        "validate_job_id": None,
    }


def test_job_status_response_includes_links() -> None:
    response = JobStatusResponse(
        job_id="A",
        company_id=1,
        phase="apply",
        status="running",
        importer_slug="xlsx",
        progress=33,
        queue_position=None,
        stats=None,
        image_tasks={
            "total": 10,
            "uploaded": 7,
            "remaining": 2,
            "pending": 1,
            "running": 1,
            "failed": 1,
            "cancelled": 0,
        },
        error_text=None,
        source_filename="x.xlsx",
        delete_missing=True,
        validate_job_id="V",
        apply_job_id=None,
        created_at="2026-04-24T00:00:00Z",
        started_at=None,
        finished_at=None,
        archived_at=None,
    )

    assert response.validate_job_id == "V"
    assert response.image_tasks == {
        "total": 10,
        "uploaded": 7,
        "remaining": 2,
        "pending": 1,
        "running": 1,
        "failed": 1,
        "cancelled": 0,
    }


def test_job_status_response_allows_null_delete_missing() -> None:
    response = JobStatusResponse(
        job_id="A",
        company_id=1,
        phase="validate",
        status="awaiting_apply",
        importer_slug="xlsx",
        progress=100,
        queue_position=None,
        stats=None,
        image_tasks=None,
        error_text=None,
        source_filename="x.xlsx",
        delete_missing=None,
        validate_job_id=None,
        apply_job_id=None,
        created_at="2026-04-24T00:00:00Z",
        started_at=None,
        finished_at=None,
        archived_at=None,
    )

    assert response.delete_missing is None


def test_job_delete_response_fields() -> None:
    response = JobDeleteResponse(
        job_id="abc",
        deleted_from_db=True,
        deleted_stream_entries=1,
        deleted_file=False,
    )

    assert response.model_dump() == {
        "job_id": "abc",
        "status": "cancelled",
        "deleted_from_db": True,
        "deleted_stream_entries": 1,
        "deleted_file": False,
    }


def test_cancel_images_response_fields() -> None:
    response = CancelImagesResponse(
        job_id="abc",
        status="images_cancelled",
        cancelled=5,
        deleted_stream_entries=5,
        image_tasks={
            "total": 10,
            "uploaded": 3,
            "remaining": 0,
            "pending": 0,
            "running": 0,
            "failed": 2,
            "cancelled": 5,
        },
    )

    assert response.status == "images_cancelled"
    assert response.image_tasks["cancelled"] == 5


def test_company_importers_response_fields() -> None:
    """Форматы компании едут объектами, а не слагами (NEC-544).

    Расширения нужны экрану загрузки: по ним строится `accept` у поля выбора
    файла. Пока список был из строк, мастер держал собственный перечень
    расширений, и тот разошёлся с сервером сразу в двух местах.
    """
    response = CompanyImportersResponse(
        company_id=42,
        importers=[
            {
                "slug": "mtmltd",
                "extensions": [".txt"],
                "upload_extensions": [".txt"],
                "is_default": False,
            }
        ],
    )

    assert response.model_dump() == {
        "company_id": 42,
        "importers": [
            {
                "slug": "mtmltd",
                "extensions": [".txt"],
                "upload_extensions": [".txt"],
                "is_default": False,
            }
        ],
    }


def test_set_company_custom_importer_request_fields() -> None:
    request = SetCompanyCustomImporterRequest(importer_slug="lighttech")

    assert request.importer_slug == "lighttech"


def test_feed_source_create_defaults() -> None:
    req = FeedSourceCreate(url="https://supplier.test/feed.yml", interval_hours=6)
    # None — парсер выбирается по URL в intake._resolve_feed_slug
    assert req.importer_slug is None
    assert req.delete_missing is True
    assert str(req.url).startswith("https://")


def test_feed_source_create_rejects_low_interval() -> None:
    with pytest.raises(ValidationError):
        FeedSourceCreate(url="https://x/feed.yml", interval_hours=0)


def test_feed_source_create_rejects_non_http_url() -> None:
    with pytest.raises(ValidationError):
        FeedSourceCreate(url="ftp://x/feed.yml", interval_hours=6)


def test_feed_source_update_all_optional() -> None:
    upd = FeedSourceUpdate()
    assert upd.url is None
    assert upd.interval_hours is None
    assert upd.enabled is None
    assert upd.delete_missing is None


def test_feed_source_update_rejects_low_interval() -> None:
    with pytest.raises(ValidationError):
        FeedSourceUpdate(interval_hours=0)


def test_feed_source_response_serializes_state() -> None:
    now = datetime.now(UTC)
    resp = FeedSourceResponse(
        id=uuid4(),
        company_id=7,
        url="https://x/feed.yml",
        importer_slug="yml",
        interval_hours=6,
        enabled=True,
        delete_missing=True,
        last_sync_at=now,
        next_sync_at=now,
        last_sync_status="ok",
        last_sync_error=None,
        last_job_id=uuid4(),
        created_at=now,
        updated_at=now,
    )
    assert resp.last_sync_status == "ok"

    listing = FeedSourceListResponse(company_id=7, feeds=[resp])
    assert listing.company_id == 7
    assert len(listing.feeds) == 1


def test_job_status_response_says_which_source_the_import_came_from() -> None:
    """Без `feed_source_id` историю импортов не подписать (NEC-543).

    У задачи, скачавшей фид по ссылке, `source_filename` тоже заполнен — именем
    ВРЕМЕННОГО файла (`getproductslist.json`, `drive-manifest.json`). Компания
    видела в истории служебные имена и не понимала, какой из её источников
    сработал. В таблице `jobs` связь есть с самого начала, теряла её схема.
    """
    feed_source_id = uuid4()
    response = JobStatusResponse(
        job_id="abc",
        company_id=22,
        phase="apply",
        status="done",
        importer_slug="tilda",
        progress=100,
        queue_position=None,
        stats=None,
        error_text=None,
        source_filename="getproductslist.json",
        delete_missing=True,
        feed_source_id=feed_source_id,
        validate_job_id=None,
        apply_job_id=None,
        created_at="2026-04-24T00:00:00Z",
        started_at=None,
        finished_at=None,
        archived_at=None,
    )

    assert response.feed_source_id == feed_source_id
    assert "feed_source_id" in response.model_dump()


def test_a_hand_uploaded_file_has_no_source() -> None:
    """Ручная загрузка ленте не принадлежит, и поля у неё нет."""
    response = JobStatusResponse(
        job_id="abc",
        company_id=22,
        phase="validate",
        status="queued",
        importer_slug="xlsx",
        progress=0,
        queue_position=None,
        stats=None,
        error_text=None,
        source_filename="Прайс.xlsx",
        delete_missing=None,
        validate_job_id=None,
        apply_job_id=None,
        created_at="2026-04-24T00:00:00Z",
        started_at=None,
        finished_at=None,
        archived_at=None,
    )

    assert response.feed_source_id is None
