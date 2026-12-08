"""Комплектация в админке: только чтение, клиента дизайнера нет нигде."""

import inspect
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models import admin_procurement as models
from app.repositories import admin_procurement as repo_module
from app.repositories.admin_procurement import AdminProcurementRepository
from app.routers.admin_procurement import get_admin_procurement_service
from app.services.admin_procurement import AdminProcurementService
from app.utils.admin_auth import require_admin
from tests.route_list import flat_routes

ADMIN = {"id": 7, "user_type": "admin"}
NOW = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)


def _request_row(**extra) -> dict:
    return {
        "id": 11, "project_id": 3, "title": "Люстра", "text": "Люстра в гостиную, латунь",
        "budget_kopecks": 6_000_000, "deadline": None, "status": "open", "category_source": "ai",
        "created_at": NOW, "updated_at": NOW, "closed_at": None,
        "content_updated_at": None, "project_status": "active", "city_name": "Казань",
        "live_category_id": 42, "category_name": "Освещение",
        "specialist_id": 5, "designer_name": "Анна Смирнова", "designer_phone": "+79171234567",
        "designer_avatar_url": None, "offers_count": 1, "accepted_company_name": None,
    } | extra


def _offer_row() -> dict:
    return {
        "id": 90, "request_id": 11, "company_id": 8, "name": "Свет-Дом", "logo_url": None,
        "status": "sent", "delivery_terms": None, "service_terms": None, "comment": None,
        "terms": "Доставка 3 дня", "delivery_date": None, "manager_name": "Олег",
        "manager_phone": "+78432001010", "reward_kind": "percent", "reward_value": 7,
        "created_at": NOW, "updated_at": NOW,
    }


# --- Клиент дизайнера ---


def test_no_model_carries_the_designers_client():
    """Имя и телефон клиента не видит ни одна компания; админке они тоже не отдаются."""
    for _, model in inspect.getmembers(models, inspect.isclass):
        fields = getattr(model, "model_fields", {})
        assert not any(name.startswith("client_") for name in fields), model.__name__
        assert "project_title" not in fields
    assert "title" not in models.AdminProcurementProject.model_fields
    assert "title" not in models.AdminProcurementProjectRow.model_fields


def test_queries_never_select_the_client():
    source = inspect.getsource(repo_module)
    assert "client_name" not in source.replace("`client_name`", "")
    assert "client_phone" not in source.replace("`client_phone`", "")
    assert "pp.*" not in source and "r.*" not in source
    assert "pp.title" not in source


# --- Поиск ---


@pytest.mark.asyncio
async def test_request_search_covers_designer_request_and_company():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])
    pool.fetchval = AsyncMock(return_value=0)
    await AdminProcurementRepository(pool).list_requests(q="Свет_", status="open", offset=0, limit=30)

    sql, *params = pool.fetch.await_args.args
    assert "sp.full_name ILIKE" in sql and "r.text ILIKE" in sql
    assert "sc.name ILIKE" in sql
    assert params[:2] == ["open", "%Свет\\_%"]
    # Удалённые проекты и аккаунты в ленту не попадают.
    assert "pp.deleted_at IS NULL" in sql and "su.deleted_at IS NULL" in sql


@pytest.mark.asyncio
async def test_project_search_reaches_into_its_requests_and_offers():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])
    pool.fetchval = AsyncMock(return_value=0)
    await AdminProcurementRepository(pool).list_projects(q="Керамика", status=None, offset=0, limit=30)

    sql = pool.fetch.await_args.args[0]
    assert "r.text ILIKE" in sql and "sc.name ILIKE" in sql and "sp.full_name ILIKE" in sql


@pytest.mark.asyncio
async def test_project_counts_exclude_replaced_requests_but_detail_list_keeps_them():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])
    pool.fetchval = AsyncMock(return_value=0)
    repo = AdminProcurementRepository(pool)

    await repo.list_projects(q=None, status=None, offset=0, limit=30)
    sql = " ".join(pool.fetch.await_args.args[0].split())
    assert "r.project_id = pp.id AND r.replaced_at IS NULL) AS requests_count" in sql
    assert "r.project_id = pp.id AND r.replaced_at IS NULL)) AS offers_count" in sql

    await repo.list_requests(project_id=3)
    assert "r.replaced_at" not in pool.fetch.await_args.args[0]


# --- Карточка заявки ---


@pytest.mark.asyncio
async def test_request_card_is_built_from_the_designers_offer_queries():
    admin_repo = MagicMock()
    admin_repo.get_request = AsyncMock(return_value=_request_row())
    admin_repo.list_request_recipients = AsyncMock(return_value=[])
    repo = MagicMock()
    repo.list_offers_for_request = AsyncMock(return_value=[_offer_row()])
    repo.list_offer_items = AsyncMock(return_value=[{
        "offer_id": 90, "product_id": 300, "name": "Люстра Arte Lamp", "image_url": None,
        "price_kopecks": 5_680_000, "discount_kind": "percent", "discount_value": 5,
        "catalog_price_kopecks": 5_680_000, "is_live": True, "custom_name": None,
    }])
    repo.list_offer_revisions = AsyncMock(return_value=[])
    repo.count_request_companies = AsyncMock(return_value={11: 12})
    repo.list_files = AsyncMock(return_value=[])

    card = await AdminProcurementService(admin_repo, repo).get_request(11)

    assert card.designer.name == "Анна Смирнова"
    assert card.companies_count == 12
    repo.count_request_companies.assert_awaited_once_with([11])
    assert card.text == "Люстра в гостиную, латунь"
    assert card.category_name == "Освещение"
    repo.list_files.assert_awaited_once_with(3, ready_only=True)
    assert [o.company.name for o in card.offers] == ["Свет-Дом"]
    assert card.offers[0].reward_value == 7
    assert card.offers[0].items[0].final_price_kopecks == 5_396_000
    # Файлы — только готовые: незавершённая загрузка смотреть нечего.
    assert all(call.kwargs.get("ready_only") for call in repo.list_files.await_args_list)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "request_fields",
    [{"live_category_id": None, "category_name": None}, {"status": "closed", "closed_at": NOW}],
)
async def test_request_without_an_open_category_has_no_audience_count(request_fields):
    admin_repo = MagicMock()
    admin_repo.get_request = AsyncMock(return_value=_request_row(**request_fields))
    admin_repo.list_request_recipients = AsyncMock(return_value=[])
    repo = MagicMock()
    repo.list_offers_for_request = AsyncMock(return_value=[])
    repo.list_offer_items = AsyncMock(return_value=[])
    repo.count_request_companies = AsyncMock()
    repo.list_files = AsyncMock(return_value=[])

    card = await AdminProcurementService(admin_repo, repo).get_request(11)

    assert card.companies_count is None
    repo.count_request_companies.assert_not_awaited()


# --- Ручки ---


async def call(path: str, service, **params):
    app.dependency_overrides[require_admin] = lambda: ADMIN
    app.dependency_overrides[get_admin_procurement_service] = lambda: service
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.get(path, params=params)
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_admin_procurement_service, None)


@pytest.mark.asyncio
async def test_list_passes_search_status_and_page():
    service = MagicMock()
    service.list_requests = AsyncMock(return_value={"items": [], "total": 0, "offset": 30, "limit": 30})
    response = await call("/api/admin/procurement/requests", service, q="Анна", status="closed", offset=30)

    assert response.status_code == 200
    assert service.list_requests.await_args.kwargs == {"q": "Анна", "status": "closed", "offset": 30, "limit": 30}


@pytest.mark.asyncio
async def test_unknown_status_is_refused_before_the_database():
    service = MagicMock()
    service.list_projects = AsyncMock()
    response = await call("/api/admin/procurement/projects", service, status="deleted")

    assert response.status_code == 422
    service.list_projects.assert_not_awaited()


@pytest.mark.asyncio
async def test_the_section_is_admin_only():
    service = MagicMock()
    service.list_requests = AsyncMock()
    app.dependency_overrides[get_admin_procurement_service] = lambda: service
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/api/admin/procurement/requests")
    finally:
        app.dependency_overrides.pop(get_admin_procurement_service, None)
    assert response.status_code in (401, 403)
    service.list_requests.assert_not_awaited()


def test_the_section_does_not_write():
    """Заявку ведёт дизайнер, предложение — компания; правки от админа здесь нет."""
    routes = [r for r in flat_routes(app.routes) if r.path.startswith("/api/admin/procurement")]
    assert routes, "раздел не найден: проверять было нечего"
    assert {m for r in routes for m in r.methods} <= {"GET", "HEAD", "OPTIONS"}
    # Только под /api: кабинетный раздел не обещает контракт установленным сборкам.
    assert not [r for r in flat_routes(app.routes) if r.path.startswith("/api/v1/admin/procurement")]


# --- Воронка писем ---


def _recipient(**overrides) -> dict:
    row = {
        "company_id": 5, "company_name": "Свет", "notified_at": datetime(2026, 11, 13, tzinfo=UTC),
        "email_status": "sent", "email_error": None, "email_at": datetime(2026, 11, 13, tzinfo=UTC),
        "viewed": False, "first_viewed_at": None, "first_source": None, "offer_status": None, "offer_at": None,
    }
    return {**row, **overrides}


@pytest.mark.asyncio
async def test_request_card_carries_recipients():
    admin_repo = MagicMock()
    admin_repo.get_request = AsyncMock(return_value=_request_row(live_category_id=None, category_name=None))
    admin_repo.list_request_recipients = AsyncMock(return_value=[
        _recipient(viewed=True, first_source="email", offer_status="accepted"),
        _recipient(company_id=6, company_name="Лампы", email_status="bounced", email_error="такого ящика нет"),
        _recipient(company_id=7, company_name="Мебель", email_status="disabled", viewed=True, first_source="push"),
        _recipient(company_id=8, company_name="Сама нашла", notified_at=None, email_status=None, email_at=None,
                   viewed=True, first_source="cabinet", offer_status="sent"),
    ])
    repo = MagicMock()
    repo.list_offers_for_request = AsyncMock(return_value=[])
    repo.list_offer_items = AsyncMock(return_value=[])
    repo.list_files = AsyncMock(return_value=[])

    card = await AdminProcurementService(admin_repo, repo).get_request(11)

    assert [r.company_name for r in card.recipients] == ["Свет", "Лампы", "Мебель", "Сама нашла"]
    assert card.recipients[1].email_status == "bounced"


@pytest.mark.asyncio
async def test_email_problems_name_the_cabinet_and_translate_the_reason():
    bounces = MagicMock(list_problems=AsyncMock(return_value=[{
        "user_id": 3, "user_type": "company", "company_id": 5, "company_name": "Свет",
        "specialist_id": None, "specialist_name": None, "recipient": "shop@example.ru",
        "status": "5.1.1", "diagnostic": "550 User unknown", "bounced_at": datetime(2026, 11, 13, tzinfo=UTC),
        "dismissed_at": None, "bounces_count": 2,
    }]))
    [problem] = await AdminProcurementService(MagicMock(), MagicMock(), bounces).email_problems()
    assert problem.name == "Свет" and problem.reason == "такого почтового ящика нет"
    assert problem.bounces_count == 2


@pytest.mark.asyncio
async def test_request_card_shows_every_accepted_offer():
    """Админка показывает снимок каждого выбранного предложения по заявке."""
    admin_repo = MagicMock()
    admin_repo.get_request = AsyncMock(return_value=_request_row(accepted_company_name="Свет-Дом, Мебель"))
    admin_repo.list_request_recipients = AsyncMock(return_value=[])
    snapshot = {"company": {"id": 8, "name": "Свет-Дом"}, "items": []}
    repo = MagicMock()
    repo.list_offers_for_request = AsyncMock(return_value=[
        _offer_row() | {"status": "accepted", "accepted_at": NOW, "accepted_snapshot": snapshot},
        _offer_row() | {"id": 91, "company_id": 9, "name": "Мебель", "status": "accepted", "accepted_at": NOW,
                        "accepted_snapshot": {**snapshot, "company": {"id": 9, "name": "Мебель"}}},
    ])
    repo.list_offer_items = AsyncMock(return_value=[])
    repo.list_offer_revisions = AsyncMock(return_value=[])
    repo.list_files = AsyncMock(return_value=[])
    repo.count_request_companies = AsyncMock(return_value={11: 12})

    card = await AdminProcurementService(admin_repo, repo).get_request(11)

    assert card.status == "open" and card.accepted_company_name == "Свет-Дом, Мебель"
    assert [(o.status, o.accepted_snapshot["company"]["name"]) for o in card.offers] == [
        ("accepted", "Свет-Дом"), ("accepted", "Мебель"),
    ]
    assert all(o.accepted_at == NOW and o.is_new is False for o in card.offers)
