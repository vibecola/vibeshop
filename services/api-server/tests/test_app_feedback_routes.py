from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.routers.app_feedback import get_app_feedback_service
from app.routers.oauth import get_mobile_session_optional
from app.utils.admin_auth import require_admin
from app.utils.hmac_auth import verify_hmac_signature


@pytest.fixture
def service():
    svc = MagicMock()
    app.dependency_overrides[get_app_feedback_service] = lambda: svc
    # Подпись мобильного контура проверяется своими тестами; здесь она только
    # потребовала бы Redis из lifespan.
    app.dependency_overrides[verify_hmac_signature] = lambda: None
    app.dependency_overrides[get_mobile_session_optional] = lambda: None
    yield svc
    app.dependency_overrides.clear()


# Версия и платформа обязательны, поэтому едут в каждом запросе по умолчанию —
# иначе про них пришлось бы помнить в каждом тесте, и первый забывший получил бы
# 400 вместо проверяемого поведения. Тесты самого требования передают headers
# явно и этот набор перекрывают.
_CLIENT_HEADERS = {"X-App-Version": "2.6.64", "X-Platform": "ios"}


async def _post(**kwargs):
    kwargs.setdefault("headers", _CLIENT_HEADERS)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        return await ac.post("/api/mobile/feedback", **kwargs)


@pytest.mark.asyncio
async def test_anonymous_multipart_accepted(service):
    service.create_feedback = AsyncMock(
        return_value={"id": 5, "created_at": "2026-09-05T10:00:00+00:00"}
    )
    resp = await _post(
        data={"body": "не открывается лента"},
        files=[("files", ("a.jpg", b"\xff\xd8\xff", "image/jpeg"))],
    )
    assert resp.status_code == 201
    assert resp.json()["id"] == 5

    kwargs = service.create_feedback.await_args.kwargs
    assert kwargs["session"] is None
    assert kwargs["data"].body == "не открывается лента"
    assert len(kwargs["files"]) == 1


@pytest.mark.asyncio
async def test_accepted_without_any_files(service):
    """Текст без скриншотов — самая частая форма жалобы."""
    service.create_feedback = AsyncMock(
        return_value={"id": 6, "created_at": "2026-09-05T10:00:00+00:00"}
    )
    resp = await _post(data={"body": "падает при оплате"})
    assert resp.status_code == 201
    assert service.create_feedback.await_args.kwargs["files"] == []


@pytest.mark.asyncio
async def test_client_headers_reach_the_service(service):
    """Все технические значения едут заголовками, а не полями формы."""
    service.create_feedback = AsyncMock(
        return_value={"id": 7, "created_at": "2026-09-05T10:00:00+00:00"}
    )
    resp = await _post(
        data={"body": "тормозит"},
        headers={"X-App-Version": "2.6.64", "X-Platform": "android", "X-City-Id": "7",
                 "X-OS-Version": "14", "X-Device-Model": "Pixel 7",
                 "X-Device-Id": "7f3a1c9e"},
    )
    assert resp.status_code == 201
    meta = service.create_feedback.await_args.kwargs["client_meta"]
    assert meta["app_version"] == "2.6.64"
    assert meta["platform"] == "android"
    assert meta["city_id"] == "7"
    assert meta["os_version"] == "14"
    assert meta["device_model"] == "Pixel 7"
    assert meta["device_id"] == "7f3a1c9e"


@pytest.mark.asyncio
async def test_device_form_fields_are_gone(service):
    """Старые поля формы больше не принимаются и в БД не попадают.

    Не 422: лишнее поле multipart FastAPI просто игнорирует. Проверяем именно
    это — что значение не доезжает окольным путём, а обращение принимается.
    """
    service.create_feedback = AsyncMock(
        return_value={"id": 11, "created_at": "2026-09-05T10:00:00+00:00"}
    )
    resp = await _post(
        data={"body": "тормозит"},
    )
    assert resp.status_code == 201
    kwargs = service.create_feedback.await_args.kwargs
    assert not hasattr(kwargs["data"], "device_id")
    assert "device_id" not in kwargs["client_meta"]
    assert "os_version" not in kwargs["client_meta"]


@pytest.mark.asyncio
async def test_device_headers_are_trimmed_to_column_width(service):
    """Заголовок длиннее колонки обрезается, а не роняет INSERT."""
    service.create_feedback = AsyncMock(
        return_value={"id": 12, "created_at": "2026-09-05T10:00:00+00:00"}
    )
    resp = await _post(
        data={"body": "тормозит"},
        headers={**_CLIENT_HEADERS, "X-Device-Model": "M" * 200, "X-OS-Version": "  "},
    )
    assert resp.status_code == 201
    meta = service.create_feedback.await_args.kwargs["client_meta"]
    assert len(meta["device_model"]) == 64
    assert "os_version" not in meta


@pytest.mark.asyncio
async def test_authorized_session_is_passed_through(service):
    app.dependency_overrides[get_mobile_session_optional] = lambda: {"oauth_account_id": 42}
    service.create_feedback = AsyncMock(
        return_value={"id": 8, "created_at": "2026-09-05T10:00:00+00:00"}
    )
    resp = await _post(data={"body": "проблема"})
    assert resp.status_code == 201
    assert service.create_feedback.await_args.kwargs["session"] == {"oauth_account_id": 42}


@pytest.mark.asyncio
async def test_blank_body_is_422(service):
    service.create_feedback = AsyncMock()
    resp = await _post(data={"body": "   "})
    assert resp.status_code == 422
    service.create_feedback.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("headers", [
    {},
    {"X-Platform": "ios"},
    {"X-App-Version": "2.6.64"},
    {"X-App-Version": "  ", "X-Platform": "ios"},
    {"X-App-Version": "2.6.64", "X-Platform": "   "},
])
async def test_missing_client_headers_are_400(service, headers):
    """Без версии или платформы обращение не принимается.

    Пустой и пробельный заголовок равны отсутствующему: `client_meta.read`
    отбрасывает их одинаково, и «прислал, но пусто» не должно проходить там, где
    «не прислал» отклоняется.
    """
    service.create_feedback = AsyncMock()
    resp = await _post(data={"body": "падает"}, headers=headers)
    assert resp.status_code == 400
    assert "X-App-Version" in resp.json()["detail"] or "X-Platform" in resp.json()["detail"]
    service.create_feedback.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_headers_name_both_in_one_answer(service):
    """Оба заголовка перечисляются сразу — иначе клиент чинит их по одному."""
    service.create_feedback = AsyncMock()
    resp = await _post(data={"body": "падает"}, headers={})
    detail = resp.json()["detail"]
    assert "X-App-Version" in detail and "X-Platform" in detail


@pytest.mark.asyncio
async def test_unknown_platform_is_accepted_as_other(service):
    """Незнакомая платформа — не отказ.

    Обязательным сделано присутствие заголовка, а не членство в списке: новая
    платформа не должна ронять единственный канал, по которому о ней сообщат.
    Значение при этом канонизируется в `other`, а исходная строка остаётся в
    `platform_raw`.
    """
    service.create_feedback = AsyncMock(
        return_value={"id": 9, "created_at": "2026-09-05T10:00:00+00:00"}
    )
    resp = await _post(
        data={"body": "падает"},
        headers={"X-App-Version": "2.6.64", "X-Platform": "harmonyos"},
    )
    assert resp.status_code == 201
    meta = service.create_feedback.await_args.kwargs["client_meta"]
    assert meta["platform"] == "other"
    assert meta["platform_raw"] == "harmonyos"


@pytest.mark.asyncio
async def test_city_stays_optional(service):
    """Город на разбор не влияет и обязательным не стал."""
    service.create_feedback = AsyncMock(
        return_value={"id": 10, "created_at": "2026-09-05T10:00:00+00:00"}
    )
    resp = await _post(data={"body": "падает"})
    assert resp.status_code == 201
    assert "city_id" not in service.create_feedback.await_args.kwargs["client_meta"]


@pytest.fixture
def admin_service():
    svc = MagicMock()
    app.dependency_overrides[get_app_feedback_service] = lambda: svc
    app.dependency_overrides[require_admin] = lambda: {"id": 1, "user_type": "admin"}
    yield svc
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_admin_list_passes_status_filter(admin_service):
    admin_service.list_feedback = AsyncMock(
        return_value={"items": [], "total": 0, "limit": 50, "offset": 0}
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.get("/api/admin/app-feedback?status=resolved&limit=10&offset=20")
    assert resp.status_code == 200
    kwargs = admin_service.list_feedback.await_args.kwargs
    assert kwargs["status"].value == "resolved"
    assert kwargs["limit"] == 10
    assert kwargs["offset"] == 20


@pytest.mark.asyncio
async def test_admin_list_unknown_status_is_422(admin_service):
    admin_service.list_feedback = AsyncMock()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.get("/api/admin/app-feedback?status=deleted")
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_admin_patch_marks_resolved(admin_service):
    admin_service.update_status = AsyncMock(return_value={
        "id": 3, "status": "resolved", "body": "b",
        "created_at": "2026-09-05T10:00:00+00:00", "media": [],
    })
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.patch("/api/admin/app-feedback/3", json={"status": "resolved"})
    assert resp.status_code == 200
    assert admin_service.update_status.await_args.kwargs["status"].value == "resolved"
