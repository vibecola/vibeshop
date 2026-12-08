"""Файлы комплектации (NEC-616): загрузка в бакет без строк, привязка с проверкой адресов, рипер pending."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from botocore.exceptions import ClientError
from fastapi import HTTPException

from app.clients import s3
from app.config import settings
from app.models.procurement import FileInitRequest, FileOrder, UploadedFile
from app.services.procurement_files import ProcurementFilesService

pytestmark = pytest.mark.asyncio

USER = {"id": 10, "user_type": "specialist"}
SPECIALIST = {"id": 3}
PROJECT = {"id": 1, "specialist_id": 3, "status": "active"}
REQUEST = {"id": 5, "project_id": 1, "status": "open"}


def _row(**kw):
    base = {
        "id": 7, "project_id": 1, "url": "https://s3/a.pdf", "thumbnail_url": None, "kind": "pdf",
        "status": "pending", "original_name": "план.pdf", "size_bytes": 10, "sort_order": 0,
    }
    return {**base, **kw}


@pytest.fixture
def repo():
    r = MagicMock()
    r.attach_files = AsyncMock(side_effect=lambda project_id, request_id, rows, **kw: rows)
    r.delete_file = AsyncMock(return_value={"url": "https://s3/a.webp", "thumbnail_url": "https://s3/a_thumb512.webp"})
    r.reorder_files = AsyncMock()
    r.list_files = AsyncMock(return_value=[])
    r.list_stale_pending_files = AsyncMock(return_value=[])
    r.delete_pending_file = AsyncMock(return_value=True)
    r.list_project_requests = AsyncMock(return_value=[dict(REQUEST)])
    return r


@pytest.fixture
def designer():
    d = MagicMock()
    d._specialist = AsyncMock(return_value=SPECIALIST)
    d._own_project = AsyncMock(return_value=PROJECT)
    d._signal = MagicMock()
    return d


@pytest.fixture
def service(repo, designer):
    return ProcurementFilesService(MagicMock(), repo, designer)


@pytest.fixture
def s3_post(monkeypatch):
    m = AsyncMock(return_value={"url": "https://s3/bucket", "fields": {"key": "k", "Content-Type": "application/pdf"}})
    monkeypatch.setattr("app.clients.s3.generate_upload_post", m)
    return m


@pytest.fixture
def s3_info(monkeypatch):
    m = AsyncMock(return_value={"size": 12345, "content_type": "application/pdf"})
    monkeypatch.setattr("app.clients.s3.head_file", m)
    return m


@pytest.fixture
def s3_delete(monkeypatch):
    m = AsyncMock(return_value=True)
    monkeypatch.setattr("app.clients.s3.delete_file", m)
    return m


@pytest.fixture
def s3_stream(monkeypatch):
    m = AsyncMock(return_value={
        "public_url": "https://s3/procurement/a.webp",
        "variants": {"thumbnail": "https://s3/procurement/a_thumb512.webp"},
    })
    monkeypatch.setattr("app.clients.s3.upload_image_stream", m)
    return m


def _upload(content_type="image/jpeg", name="фото.jpg"):
    f = MagicMock()
    f.content_type = content_type
    f.filename = name
    return f


BASE = settings.S3_PUBLIC_BASE
IMG = {"url": f"{BASE}/procurement/abc.webp", "thumbnail_url": f"{BASE}/procurement/abc_thumb512.webp",
       "kind": "image", "original_name": "фото.jpg"}
PDF = {"url": f"{BASE}/procurement/pdf/u1.pdf", "kind": "pdf", "original_name": "план.pdf"}


def _up(**kw):
    return UploadedFile(**kw)


@pytest.fixture
def no_missing(monkeypatch):
    m = AsyncMock(return_value=[])
    monkeypatch.setattr("app.services.procurement_uploads.missing_files", m)
    return m


async def test_upload_image_goes_to_bucket_without_a_row(service, repo, s3_stream):
    resp = await service.upload_image(USER, _upload())
    kwargs = s3_stream.await_args.kwargs
    assert kwargs["generate_thumbnail"] is True and kwargs["max_size"] == 20 * 1024 * 1024
    assert kwargs["bucket"] == "procurement"
    assert resp.url == "https://s3/procurement/a.webp"
    assert resp.thumbnail_url == "https://s3/procurement/a_thumb512.webp"
    assert resp.kind == "image" and resp.original_name == "фото.jpg"
    repo.attach_files.assert_not_awaited()


async def test_upload_image_rejects_other_type_415(service, s3_stream):
    with pytest.raises(HTTPException) as exc:
        await service.upload_image(USER, _upload("application/pdf", "a.pdf"))
    assert exc.value.status_code == 415
    s3_stream.assert_not_awaited()


async def test_upload_needs_a_designer(service, designer, s3_stream):
    designer._specialist.side_effect = HTTPException(status_code=403, detail="нет")
    with pytest.raises(HTTPException):
        await service.upload_image(USER, _upload())
    s3_stream.assert_not_awaited()


async def test_pdf_init_signs_a_key_under_the_pdf_folder(service, repo, s3_post):
    resp = await service.init_pdf(USER, FileInitRequest(original_name="план.pdf", size_bytes=10))
    key = s3_post.await_args.kwargs["key"]
    assert key.startswith("procurement/pdf/") and key.endswith(".pdf")
    assert s3_post.await_args.kwargs["max_size"] == 50 * 1024 * 1024
    assert s3_post.await_args.kwargs["content_type"] == "application/pdf"
    assert resp.file_url == f"{BASE}/{key}" and resp.url == "https://s3/bucket"
    repo.attach_files.assert_not_awaited()


async def test_attach_to_project_checks_and_inserts_common_files(service, repo, s3_info, no_missing):
    await service.attach_to_project(USER, 1, [_up(**IMG), _up(**PDF)])
    args = repo.attach_files.await_args
    assert args.args[:2] == (1, None) and args.kwargs["max_files"] == 20
    rows = args.args[2]
    assert [r["kind"] for r in rows] == ["image", "pdf"]
    assert rows[1]["size_bytes"] == 12345  # размер PDF — из HEAD, не от клиента
    no_missing.assert_awaited_once()
    repo.list_files.assert_awaited_with(1, None)  # ответ — общие файлы проекта


async def test_attach_over_the_limit_is_422(service, repo, s3_info, no_missing):
    repo.attach_files.side_effect = None
    repo.attach_files.return_value = None
    with pytest.raises(HTTPException) as exc:
        await service.attach_to_project(USER, 1, [_up(**IMG)])
    assert exc.value.status_code == 422 and exc.value.detail == "Не больше 20 файлов в проекте"


async def test_attach_to_archived_project_is_409(service, designer, repo, no_missing):
    designer._own_project.return_value = {**PROJECT, "status": "archived"}
    with pytest.raises(HTTPException) as exc:
        await service.attach_to_project(USER, 1, [_up(**IMG)])
    assert exc.value.status_code == 409
    repo.attach_files.assert_not_awaited()


@pytest.mark.parametrize(
    "file",
    [
        {**IMG, "url": "https://evil.example/x.jpg"},
        {**IMG, "url": f"{BASE}/projects/abc.webp"},  # чужая папка бакета
        {**IMG, "thumbnail_url": f"{BASE}/procurement/other_thumb512.webp"},
        {**PDF, "url": f"{BASE}/procurement/abc.pdf"},  # PDF не из своей папки
        {**IMG, "url": f"{BASE}/procurement/pdf/u1.pdf"},  # PDF под видом картинки
    ],
)
async def test_attach_refuses_foreign_addresses(service, repo, no_missing, file):
    with pytest.raises(HTTPException) as exc:
        await service.attach_to_project(USER, 1, [_up(**file)])
    assert exc.value.status_code == 422
    repo.attach_files.assert_not_awaited()


async def test_attach_refuses_the_same_file_twice(service, repo, no_missing):
    with pytest.raises(HTTPException) as exc:
        await service.attach_to_project(USER, 1, [_up(**IMG), _up(**IMG)])
    assert exc.value.detail == "Один файл добавлен дважды"


async def test_attach_refuses_a_photo_gone_from_the_bucket(service, repo, no_missing):
    no_missing.return_value = [IMG["url"]]
    with pytest.raises(HTTPException) as exc:
        await service.attach_to_project(USER, 1, [_up(**IMG)])
    assert exc.value.detail == "Фото нужно загрузить заново: файл не найден"
    repo.attach_files.assert_not_awaited()


@pytest.mark.parametrize(
    "info,detail",
    [
        (None, "«план.pdf» не загрузился, добавьте его ещё раз"),
        ({"size": 10, "content_type": "application/zip"}, "«план.pdf» не прошёл проверку"),
        ({"size": 50 * 1024 * 1024 + 1, "content_type": "application/pdf"}, "«план.pdf» не прошёл проверку"),
    ],
)
async def test_attach_checks_the_pdf_object(service, repo, s3_info, no_missing, info, detail):
    s3_info.return_value = info
    with pytest.raises(HTTPException) as exc:
        await service.attach_to_project(USER, 1, [_up(**PDF)])
    assert exc.value.status_code == 422 and exc.value.detail == detail
    repo.attach_files.assert_not_awaited()


async def test_attach_with_storage_down_is_503(service, repo, s3_info, no_missing):
    s3_info.side_effect = s3.StorageUnavailable("timeout")
    with pytest.raises(HTTPException) as exc:
        await service.attach_to_project(USER, 1, [_up(**PDF)])
    assert exc.value.status_code == 503
    repo.attach_files.assert_not_awaited()


async def test_files_are_part_of_what_companies_answer(service, repo, designer, no_missing, released):
    """Привязка и удаление файла — правка проекта: компании, которым он виден, перечитывают его."""
    await service.attach_to_project(USER, 1, [_up(**IMG)])
    repo.list_project_requests.assert_awaited_with(1)
    designer._signal.assert_called_once_with(5, "request_updated", to="audience")
    await service.delete(USER, 1, 7)
    assert designer._signal.call_count == 2


@pytest.mark.parametrize("request_row", [{**REQUEST, "status": "closed"}, {**REQUEST, "status": "cancelled"}, None])
async def test_closed_project_file_changes_signal_nobody(service, repo, designer, released, request_row):
    """Файл закрытого проекта убрать можно, но сообщать некому: новых ответов проект не принимает."""
    repo.list_project_requests.return_value = [request_row] if request_row else []
    await service.delete(USER, 1, 7)
    repo.delete_file.assert_awaited_once_with(7, 1, None)
    designer._signal.assert_not_called()


async def test_refused_attach_signals_nobody(service, repo, designer, no_missing):
    repo.attach_files.side_effect = None
    repo.attach_files.return_value = None
    with pytest.raises(HTTPException):
        await service.attach_to_project(USER, 1, [_up(**IMG)])
    designer._signal.assert_not_called()


async def test_request_files_are_gone(service):
    """Отдельных файлов заявки нет (NEC-640): всё, что приложил дизайнер, — общие файлы проекта."""
    for name in ("attach_to_request", "delete_from_request", "reorder_request"):
        assert not hasattr(ProcurementFilesService, name)
    from app.models import procurement

    assert not hasattr(procurement, "MAX_FILES_PER_REQUEST")


async def test_delete_releases_both_urls(service, repo, released):
    await service.delete(USER, 1, 7)
    repo.delete_file.assert_awaited_once_with(7, 1, None)
    assert released[-1] == ["https://s3/a.webp", "https://s3/a_thumb512.webp"]


async def test_delete_unknown_is_404(service, repo, released):
    repo.delete_file.return_value = None
    with pytest.raises(HTTPException) as exc:
        await service.delete(USER, 1, 7)
    assert exc.value.status_code == 404
    assert released == []
    service.designer._signal.assert_not_called()


async def test_reorder_foreign_ids_is_422(service, repo):
    repo.list_files.return_value = [_row(id=1), _row(id=2)]
    with pytest.raises(HTTPException) as exc:
        await service.reorder(USER, 1, FileOrder(file_ids=[2, 99]))
    assert exc.value.status_code == 422
    repo.reorder_files.assert_not_awaited()


async def test_reorder_applies_order(service, repo):
    repo.list_files.return_value = [_row(id=1), _row(id=2)]
    await service.reorder(USER, 1, FileOrder(file_ids=[2, 1]))
    repo.reorder_files.assert_awaited_once_with(1, [2, 1], None)
    repo.list_files.assert_awaited_with(1, None)  # порядок — только среди общих файлов проекта


STALE = {"id": 5, "project_id": 1, "url": "https://s3/x.pdf", "thumbnail_url": None}


async def test_reaper_removes_row_before_object(service, repo, s3_delete):
    repo.list_stale_pending_files.return_value = [STALE]
    order = []

    async def row(fid):
        order.append("row")
        return True

    repo.delete_pending_file.side_effect = row
    s3_delete.side_effect = lambda url: order.append("s3") or True
    assert await service.reap_pending() == 1
    assert order == ["row", "s3"]
    repo.list_stale_pending_files.assert_awaited_once_with(3600)


async def test_reaper_leaves_the_file_of_a_late_confirm(service, repo, s3_delete):
    repo.list_stale_pending_files.return_value = [STALE]
    repo.delete_pending_file.return_value = False  # строку успели подтвердить
    assert await service.reap_pending() == 0
    s3_delete.assert_not_awaited()


@pytest.mark.parametrize("failure", [{"side_effect": RuntimeError("s3 down")}, {"return_value": False}])
async def test_reaper_survives_object_that_stayed(service, repo, s3_delete, failure):
    repo.list_stale_pending_files.return_value = [STALE, {**STALE, "id": 6}]
    s3_delete.configure_mock(**failure)
    await service.reap_pending()
    assert repo.delete_pending_file.await_count == 2


class _HeadClient:
    def __init__(self, error=None):
        self.error = error

    async def head_object(self, **kw):
        if self.error:
            raise self.error
        return {"ContentLength": 5, "ContentType": "application/pdf"}


def _client_error(code):
    return ClientError({"Error": {"Code": code}}, "HeadObject")


@pytest.mark.parametrize("code", ["404", "NoSuchKey", "NotFound"])
async def test_head_file_missing_object_is_none(monkeypatch, code):
    monkeypatch.setattr(s3, "_get_client", lambda: _HeadClient(_client_error(code)))
    assert await s3.head_file("https://s3/x.pdf") is None


@pytest.mark.parametrize("error", [_client_error("500"), _client_error("SlowDown"), TimeoutError("net")])
async def test_head_file_tells_outage_from_absence_get_file_info_does_not(monkeypatch, error):
    monkeypatch.setattr(s3, "_get_client", lambda: _HeadClient(error))
    with pytest.raises(s3.StorageUnavailable):
        await s3.head_file("https://s3/x.pdf")
    assert await s3.get_file_info("https://s3/x.pdf") is None  # видео живёт на прежнем ответе


async def test_get_file_info_returns_the_same_shape(monkeypatch):
    monkeypatch.setattr(s3, "_get_client", lambda: _HeadClient())
    info = await s3.get_file_info("https://s3/x.pdf")
    assert info["size"] == 5 and info["content_type"] == "application/pdf"


class _FakeS3:
    def __init__(self):
        self.generate_presigned_post = MagicMock(return_value={"url": "u", "fields": {}})


async def test_generate_upload_post_signs_length_and_type(monkeypatch):
    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    await s3.generate_upload_post(key="procurement/1/a.pdf", content_type="application/pdf", max_size=77)
    kw = fake.generate_presigned_post.call_args.kwargs
    assert kw["Key"] == "procurement/1/a.pdf"
    assert ["content-length-range", 1, 77] in kw["Conditions"]
    assert {"Content-Type": "application/pdf"} in kw["Conditions"]
    assert kw["ExpiresIn"] == 900


async def test_video_wrapper_delegates_with_video_conditions(monkeypatch):
    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    await s3.generate_video_upload_post(key="video-posts/1/o.mp4", content_type="video/mp4", max_size=500)
    kw = fake.generate_presigned_post.call_args.kwargs
    assert ["content-length-range", 1, 500] in kw["Conditions"]
    assert kw["Key"] == "video-posts/1/o.mp4"

