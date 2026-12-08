"""Роутер дизайнера комплектации (NEC-616, NEC-640): монтирование и тонкая обвязка над сервисом."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import app
from app.models.procurement import (
    MAX_REQUESTS_PER_CALL,
    CategoryOption,
    DesignerNewCount,
    OfferHistoryResponse,
    ParsedRequest,
    ParseResponse,
    PdfUploadResponse,
    ProjectFileResponse,
    ProjectListResponse,
    ProjectResponse,
    RequestContact,
    UploadedFileResponse,
)
from app.routers.procurement_designer import get_designer_service, get_files_service
from app.utils import security
from app.utils.rate_limit import limiter
from tests.route_list import flat_routes

SPECIALIST_USER = {"id": 10, "user_type": "specialist"}
NOW = datetime(2026, 10, 1, tzinfo=UTC)
POSITIONS = [{"text": "Люстра в гостиную", "category_id": 260}]


def _project() -> ProjectResponse:
    return ProjectResponse(
        id=1, title="Квартира", status="active", contact_mode="designer", request_id=5, requests_count=1,
        open_requests_count=1, offers_count=0, new_offers_count=0, created_at=NOW, updated_at=NOW,
        contact=RequestContact(mode="designer", name="Анна", phone="+7", specialist_id=3),
    )


# Всё, что отвечает проектом целиком.
_PROJECT_METHODS = (
    "create_project get_project update_project close_project reopen_project add_requests update_request "
    "delete_request reject_offer unreject_offer accept_offer unaccept_offer"
)


@pytest.fixture
def service_mock():
    mock = MagicMock(
        list_projects=AsyncMock(return_value=ProjectListResponse(items=[], total=0, offset=0, limit=20)),
        delete_project=AsyncMock(return_value=None),
        project_id_by_request=AsyncMock(return_value=1),
        offer_history=AsyncMock(return_value=OfferHistoryResponse(offer_id=9, revisions=[])),
        parse=AsyncMock(
            return_value=ParseResponse(
                title="Свет",
                recognized=True,
                requests=[ParsedRequest(text="Люстра", category_id=260, category_name="Люстры", companies_count=4)],
            )
        ),
    )
    for name in _PROJECT_METHODS.split():
        setattr(mock, name, AsyncMock(return_value=_project()))
    return mock


def _file() -> ProjectFileResponse:
    return ProjectFileResponse(
        id=7, url="https://s3/a.pdf", kind="pdf", original_name="план.pdf", size_bytes=10, sort_order=0, status="ready"
    )


@pytest.fixture
def files_mock():
    return MagicMock(
        upload_image=AsyncMock(return_value=UploadedFileResponse(
            url="https://s3/procurement/a.webp", kind="image", original_name="a.jpg", size_bytes=1
        )),
        init_pdf=AsyncMock(return_value=PdfUploadResponse(
            url="https://s3", fields={"key": "k"}, file_url="https://s3/procurement/pdf/x.pdf"
        )),
        attach_to_project=AsyncMock(return_value=[_file()]),
        reorder=AsyncMock(return_value=[_file()]),
        delete=AsyncMock(return_value=None),
    )


@pytest.fixture
def client(service_mock, files_mock):
    limiter.reset()
    app.dependency_overrides[security.get_current_user] = lambda: SPECIALIST_USER
    app.dependency_overrides[get_designer_service] = lambda: service_mock
    app.dependency_overrides[get_files_service] = lambda: files_mock
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    limiter.reset()


def _routes() -> set[tuple[str, str]]:
    return {(m, r.path) for r in flat_routes(app.routes) for m in (getattr(r, "methods", None) or ())}


def test_routes_are_mounted_under_api_only_and_not_v1():
    paths = {path for _, path in _routes()}
    assert "/api/procurement/projects" in paths
    assert "/api/v1/procurement/projects" not in paths


def test_request_screens_and_request_files_are_gone():
    """Заявки как сущности для человека нет (NEC-640): остался только переход со старой ссылки."""
    routes = _routes()
    for gone in (
        ("GET", "/api/procurement/requests/{request_id}"),
        ("POST", "/api/procurement/requests/{request_id}/cancel"),
        ("POST", "/api/procurement/requests/{request_id}/files"),
        ("PUT", "/api/procurement/requests/{request_id}/files/order"),
        ("DELETE", "/api/procurement/requests/{request_id}/files/{file_id}"),
        ("POST", "/api/procurement/projects/{project_id}/archive"),
    ):
        assert gone not in routes
    assert ("GET", "/api/procurement/requests/{request_id}/project") in routes


def test_list_projects_passes_paging(client, service_mock):
    resp = client.get("/api/procurement/projects?status=archived&offset=5&limit=10")
    assert resp.status_code == 200
    service_mock.list_projects.assert_awaited_once_with(SPECIALIST_USER, "archived", 5, 10, None)


def test_list_projects_rejects_bad_limit(client):
    assert client.get("/api/procurement/projects?limit=500").status_code == 422


def test_project_search_reaches_service(client, service_mock):
    assert client.get("/api/procurement/projects?q=дом").status_code == 200
    service_mock.list_projects.assert_awaited_once_with(SPECIALIST_USER, "active", 0, 20, "дом")


def test_create_project_returns_201_with_positions_in_the_body(client, service_mock):
    resp = client.post("/api/procurement/projects", json={"city_id": 1, "requests": POSITIONS})
    assert resp.status_code == 201
    assert resp.json()["id"] == 1
    user, body = service_mock.create_project.await_args.args
    assert user == SPECIALIST_USER and body.title is None and body.city_id == 1
    assert [(p.text, p.category_id, p.category_source) for p in body.requests] == [("Люстра в гостиную", 260, None)]


@pytest.mark.parametrize(
    "body",
    [
        {"title": "Квартира"},  # проект без позиций не создаётся
        {"city_id": 1, "requests": []},
        {"requests": POSITIONS},  # город обязателен
        {"city_id": None, "requests": POSITIONS},
        {"city_id": 0, "requests": POSITIONS},
        {"city_id": 2**31, "requests": POSITIONS},
        {"city_id": 1, "requests": [{"text": "   ", "category_id": 260}]},
        {"city_id": 1, "requests": [{"text": "я" * 501, "category_id": 260}]},
        {"city_id": 1, "requests": [{"text": "Люстра"}]},  # без категории позиция не принимается
        {"city_id": 1, "requests": [{"text": "Люстра", "category_id": None}]},
        {"city_id": 1, "requests": [{"text": "Люстра", "category_id": 0}]},
        {"city_id": 1, "requests": [{"text": "Люстра", "category_id": 2**31}]},
        {"city_id": 1, "requests": [{"text": "Люстра", "category_id": 260, "category_source": "pending"}]},
        {"city_id": 1, "requests": POSITIONS * (MAX_REQUESTS_PER_CALL + 1)},
        {"city_id": 1, "requests": POSITIONS, "budget_kopecks": 2**63},
        {"city_id": 1, "requests": POSITIONS, "title": "я" * 121},
    ],
)
def test_create_project_validates_the_body(client, service_mock, body):
    assert client.post("/api/procurement/projects", json=body).status_code == 422
    service_mock.create_project.assert_not_awaited()


def test_parse_route(client, service_mock):
    resp = client.post("/api/procurement/parse", json={"text": "нужна люстра"})
    assert resp.status_code == 200
    assert resp.json() == {
        "title": "Свет",
        "recognized": True,
        "requests": [{"text": "Люстра", "category_id": 260, "category_name": "Люстры", "companies_count": 4}],
    }
    assert service_mock.parse.await_args.args[1].text == "нужна люстра"


def test_review_route_returns_preview_without_creating_project(client, service_mock):
    service_mock.review = AsyncMock(return_value={"requests": [
        {"text": "Шкаф", "category_id": 6, "category_name": "Мебель", "companies_count": 2},
        {"text": "Бра", "category_id": 7, "category_name": "Освещение", "companies_count": 3},
    ]})
    response = client.post("/api/procurement/review", json={"requests": [
        {"text": "Шкаф и бра", "category_id": 6, "category_source": "designer"},
    ]})
    assert response.status_code == 200
    assert [p["category_id"] for p in response.json()["requests"]] == [6, 7]
    service_mock.create_project.assert_not_awaited()


@pytest.mark.parametrize("positions", [[], [{"text": " "}], [{"text": "x" * 501}]])
def test_review_validates_positions_before_model_call(client, service_mock, positions):
    service_mock.review = AsyncMock()
    assert client.post("/api/procurement/review", json={"requests": positions}).status_code == 422
    service_mock.review.assert_not_awaited()


@pytest.mark.parametrize("text", ["", "   ", "я" * 2001])
def test_parse_validates_text(client, service_mock, text):
    assert client.post("/api/procurement/parse", json={"text": text}).status_code == 422
    service_mock.parse.assert_not_awaited()


def test_parse_is_rate_limited(client, service_mock):
    """Каждый разбор — платный запрос к нейросети."""
    codes = [client.post("/api/procurement/parse", json={"text": "люстра"}).status_code for _ in range(21)]
    assert codes[0] == 200 and codes[-1] == 429
    assert service_mock.parse.await_count == 20


def test_delete_project_returns_204(client, service_mock):
    resp = client.delete("/api/procurement/projects/1")
    assert resp.status_code == 204 and resp.content == b""
    service_mock.delete_project.assert_awaited_once_with(SPECIALIST_USER, 1)


@pytest.mark.parametrize(
    "method,url,name,expected,status",
    [
        ("get", "/api/procurement/projects/1", "get_project", (1,), 200),
        ("post", "/api/procurement/projects/1/close", "close_project", (1,), 200),
        ("post", "/api/procurement/projects/1/reopen", "reopen_project", (1,), 200),
        ("delete", "/api/procurement/requests/11", "delete_request", (11,), 200),
        ("post", "/api/procurement/offers/9/reject", "reject_offer", (9,), 200),
        ("post", "/api/procurement/offers/9/unreject", "unreject_offer", (9,), 200),
        ("post", "/api/procurement/offers/9/accept", "accept_offer", (9,), 200),
        ("post", "/api/procurement/offers/9/unaccept", "unaccept_offer", (9,), 200),
    ],
)
def test_routes_answer_with_the_whole_project(client, service_mock, method, url, name, expected, status):
    resp = getattr(client, method)(url)
    assert resp.status_code == status
    assert resp.json()["id"] == 1
    getattr(service_mock, name).assert_awaited_once_with(SPECIALIST_USER, *expected)


def test_update_project_route(client, service_mock):
    assert client.patch("/api/procurement/projects/1", json={"budget_kopecks": 100}).status_code == 200
    user, project_id, body = service_mock.update_project.await_args.args
    assert (user, project_id) == (SPECIALIST_USER, 1)
    assert body.model_dump(exclude_unset=True) == {"budget_kopecks": 100}


def test_add_requests_route(client, service_mock):
    resp = client.post(
        "/api/procurement/projects/1/requests", json={"requests": [{"text": " Бра ", "category_id": 261}]}
    )
    assert resp.status_code == 201 and resp.json()["id"] == 1
    user, project_id, body = service_mock.add_requests.await_args.args
    assert (user, project_id) == (SPECIALIST_USER, 1)
    assert body.requests[0].text == "Бра" and body.requests[0].category_id == 261


def test_add_requests_refuses_a_position_without_category(client, service_mock):
    resp = client.post("/api/procurement/projects/1/requests", json={"requests": [{"text": "Бра"}]})
    assert resp.status_code == 422
    assert "Выберите категорию" in resp.text
    service_mock.add_requests.assert_not_awaited()


def test_add_requests_needs_at_least_one(client, service_mock):
    assert client.post("/api/procurement/projects/1/requests", json={"requests": []}).status_code == 422
    service_mock.add_requests.assert_not_awaited()


def test_update_request_route_keeps_unset_fields_unset(client, service_mock):
    assert client.patch("/api/procurement/requests/11", json={"closed": True}).status_code == 200
    user, position_id, body = service_mock.update_request.await_args.args
    assert (user, position_id) == (SPECIALIST_USER, 11)
    assert body.model_dump(exclude_unset=True) == {"closed": True}


def test_request_link_resolves_to_its_project(client, service_mock):
    """Ссылки из старых писем вели на экран заявки: по её id отдаётся проект."""
    resp = client.get("/api/procurement/requests/5/project")
    assert resp.status_code == 200 and resp.json() == {"project_id": 1}
    service_mock.project_id_by_request.assert_awaited_once_with(SPECIALIST_USER, 5)


def test_offer_history_route(client, service_mock):
    resp = client.get("/api/procurement/offers/9/history")
    assert resp.status_code == 200 and resp.json() == {"offer_id": 9, "revisions": []}
    service_mock.offer_history.assert_awaited_once_with(SPECIALIST_USER, 9)


def test_requires_login():
    app.dependency_overrides.clear()
    with TestClient(app) as c:
        assert c.get("/api/procurement/projects").status_code == 401


@pytest.mark.parametrize(
    "method,url",
    [
        ("get", "/api/procurement/projects/99999999999999999999"),
        ("get", "/api/procurement/projects/0"),
        ("post", "/api/procurement/projects/99999999999999999999/close"),
        ("get", "/api/procurement/requests/99999999999999999999/project"),
        ("delete", "/api/procurement/requests/99999999999999999999"),
        ("post", "/api/procurement/offers/99999999999999999999/accept"),
        ("post", "/api/procurement/offers/99999999999999999999/unaccept"),
        ("delete", "/api/procurement/projects/1/files/99999999999999999999"),
    ],
)
def test_ids_out_of_int4_are_422(client, method, url):
    assert getattr(client, method)(url).status_code == 422


@pytest.mark.parametrize("status,detail", [(403, "Комплектация откроется после проверки профиля"), (404, "Нет")])
@pytest.mark.parametrize(
    "method,url,name",
    [
        ("get", "/api/procurement/projects/1", "get_project"),
        ("post", "/api/procurement/projects/1/close", "close_project"),
        ("delete", "/api/procurement/requests/11", "delete_request"),
        ("get", "/api/procurement/requests/5/project", "project_id_by_request"),
        ("post", "/api/procurement/offers/9/reject", "reject_offer"),
        ("post", "/api/procurement/offers/9/unreject", "unreject_offer"),
        ("post", "/api/procurement/offers/9/accept", "accept_offer"),
        ("post", "/api/procurement/offers/9/unaccept", "unaccept_offer"),
    ],
)
def test_service_refusals_reach_the_client_unchanged(client, service_mock, method, url, name, status, detail):
    getattr(service_mock, name).side_effect = HTTPException(status_code=status, detail=detail)
    resp = getattr(client, method)(url)
    assert resp.status_code == status and resp.json()["detail"] == detail


def test_upload_image_route_writes_nothing_to_a_project(client, files_mock):
    resp = client.post("/api/procurement/files/images", files={"file": ("a.jpg", b"x", "image/jpeg")})
    assert resp.status_code == 201 and resp.json()["url"].endswith("a.webp")
    assert files_mock.upload_image.await_args.args[0] == SPECIALIST_USER


def test_pdf_init_route_validates_size(client, files_mock):
    url = "/api/procurement/files/pdf"
    assert client.post(url, json={"original_name": "a.pdf", "size_bytes": 52_428_801}).status_code == 422
    resp = client.post(url, json={"original_name": "a.pdf", "size_bytes": 10})
    assert resp.status_code == 201 and resp.json()["file_url"].endswith(".pdf")
    files_mock.init_pdf.assert_awaited_once()


_UPLOADED = {"url": "https://s3/procurement/a.webp", "kind": "image", "original_name": "a.jpg"}


def test_attach_project_files_route(client, files_mock):
    resp = client.post("/api/procurement/projects/1/files", json={"files": [_UPLOADED]})
    assert resp.status_code == 201 and resp.json()[0]["id"] == 7
    args = files_mock.attach_to_project.await_args.args
    assert args[:2] == (SPECIALIST_USER, 1) and args[2][0].url == _UPLOADED["url"]


def test_attach_needs_at_least_one_file(client):
    assert client.post("/api/procurement/projects/1/files", json={"files": []}).status_code == 422


def test_file_order_route_is_not_parsed_as_file_id(client, files_mock):
    assert client.put("/api/procurement/projects/1/files/order", json={"file_ids": [7]}).status_code == 200
    assert files_mock.reorder.await_args.args[1] == 1


def test_delete_file_route(client, files_mock):
    resp = client.delete("/api/procurement/projects/1/files/7")
    assert resp.status_code == 204 and resp.content == b""
    files_mock.delete.assert_awaited_once_with(SPECIALIST_USER, 1, 7)


def test_new_count_route(client, service_mock):
    service_mock.new_count = AsyncMock(return_value=DesignerNewCount(count=3))
    response = client.get("/api/procurement/new-count")
    assert response.status_code == 200 and response.json() == {"count": 3}


def test_categories_route(client, service_mock):
    option = CategoryOption(id=7, name="Свет", path="Свет", companies_count=2)
    service_mock.categories = AsyncMock(return_value=[option])
    response = client.get("/api/procurement/categories")
    assert response.status_code == 200 and response.json() == [option.model_dump()]
