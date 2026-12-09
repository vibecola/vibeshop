"""Направления компании в комплектации (миграция 236): разбор описания, подбор заявок, API.

Главное здесь — что направление и правда подбирает заявки: ветка направлений стоит в той же
формуле видимости, что и каталог, в рассылке и в счёте «видят N компаний».
"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import app
from app.models.company_directions import (
    DirectionInput,
    DirectionsParseResponse,
    DirectionsPreview,
    DirectionsReach,
    DirectionsResponse,
    DirectionsSave,
)
from app.repositories.procurement import (
    _MATCH_REASON_LATERAL_SQL,
    _REQUEST_SELLERS_LATERAL_SQL,
    REQUEST_SELLER_SQL,
    VISIBLE_TO_COMPANY_SQL,
)
from app.routers.procurement_company import get_directions_service
from app.services import company_directions as module
from app.services.company_directions import CompanyDirectionsService, parse_directions_answer
from app.services.procurement_categorizer import build_category_options
from app.services.procurement_company import _match
from app.utils import security
from app.utils.rate_limit import limiter

COMPANY_USER = {"id": 20, "user_type": "company", "company_id": 5}
VALID = frozenset({10, 11, 12})


# ---------------------------------------------------------------------------
# Формула: направление — вторая ветка «продаёт»
# ---------------------------------------------------------------------------
def test_seller_formula_has_the_direction_branch():
    assert "company_direction_tags" in REQUEST_SELLER_SQL
    assert "d.company_id = {company}" in REQUEST_SELLER_SQL
    # Ветка смотрит и поддерево, и предков категории заявки.
    assert "SELECT id FROM tree UNION SELECT id FROM up" in REQUEST_SELLER_SQL
    assert "company_direction_tags" in VISIBLE_TO_COMPANY_SQL.format(company="$1")


def test_mailing_and_counts_see_direction_companies_too():
    assert "SELECT d.company_id" in _REQUEST_SELLERS_LATERAL_SQL
    assert "company_direction_tags" in _REQUEST_SELLERS_LATERAL_SQL


def test_match_reason_reads_catalog_and_direction_for_the_same_company():
    sql = _MATCH_REASON_LATERAL_SQL.format(company="$1")
    assert "vpg.company_id = $1" in sql and "d.company_id = $1" in sql
    assert "{company}" not in sql


# ---------------------------------------------------------------------------
# Причина в ленте
# ---------------------------------------------------------------------------
def test_catalog_wins_over_direction():
    match = _match({"match_catalog_products": 5, "match_direction_title": "Освещение"})
    assert match.kind == "catalog" and match.catalog_products == 5 and match.direction is None


def test_direction_when_catalog_has_nothing():
    match = _match({"match_catalog_products": 0, "match_direction_title": "Текстиль и карнизы"})
    assert match.kind == "direction" and match.direction == "Текстиль и карнизы"


def test_no_match_when_request_is_kept_by_own_offer_only():
    assert _match({"match_catalog_products": 0, "match_direction_title": None}) is None
    assert _match({}) is None


# ---------------------------------------------------------------------------
# Разбор ответа нейросети
# ---------------------------------------------------------------------------
def test_parse_answer_in_code_fence():
    answer = """```json
    {"directions": [
      {"title": "Освещение", "kind": "product", "quote": "люстры, бра",
       "tags": [{"label": "Бра", "category_id": 10}, {"label": "Люстры", "category_id": "11"}]},
      {"title": "Монтаж", "kind": "service", "tags": [{"label": "Монтаж света", "category_id": 12}]}
    ], "service_area": "Москва", "delivery_area": null}
    ```"""
    parsed = parse_directions_answer(answer, VALID)
    assert [d["title"] for d in parsed["directions"]] == ["Освещение", "Монтаж"]
    assert parsed["directions"][0]["tags"] == [
        {"label": "Бра", "category_id": 10},
        {"label": "Люстры", "category_id": 11},
    ]
    assert parsed["directions"][1]["kind"] == "service"
    assert parsed["service_area"] == "Москва" and parsed["delivery_area"] is None


def test_parse_drops_tags_outside_catalog_and_repeats():
    answer = (
        '{"directions": [{"title": "Свет", "kind": "weird", "tags": ['
        '{"label": "Бра", "category_id": 10}, {"label": "Бра ещё", "category_id": 10},'
        '{"label": "Нет такой", "category_id": 999}, {"label": "", "category_id": 11},'
        '{"label": "Булево", "category_id": true}]},'
        '{"title": "свет", "kind": "product", "tags": []}]}'
    )
    parsed = parse_directions_answer(answer, VALID)
    assert len(parsed["directions"]) == 1  # повтор названия без учёта регистра выброшен
    direction = parsed["directions"][0]
    assert direction["kind"] == "product"  # незнакомый вид читается как товар
    assert direction["tags"] == [{"label": "Бра", "category_id": 10}]


@pytest.mark.parametrize("answer", [None, "", "не знаю", "{не json}", '{"directions": "x"}', '{"directions": []}'])
def test_parse_rejects_unusable_answers(answer):
    assert parse_directions_answer(answer, VALID) is None


# ---------------------------------------------------------------------------
# «Видят N компаний»: направление считается в категории тега, предках и потомках
# ---------------------------------------------------------------------------
def test_category_options_count_direction_companies_up_and_down():
    rows = [
        {"id": 1, "name": "Освещение", "parent_id": None, "is_verified": True},
        {"id": 2, "name": "Бра", "parent_id": 1, "is_verified": True},
        {"id": 3, "name": "Текстиль", "parent_id": None, "is_verified": True},
    ]
    options = build_category_options(rows, sellers=[], direction_sellers=[{"category_id": 1, "company_id": 7}])
    counts = {o.id: o.companies_count for o in options}
    assert counts == {1: 1, 2: 1, 3: 0}


# ---------------------------------------------------------------------------
# Сервис
# ---------------------------------------------------------------------------
@pytest.fixture
def repo():
    return MagicMock(
        get=AsyncMock(return_value=None),
        replace=AsyncMock(),
        category_names=AsyncMock(return_value={10: "Бра", 11: "Люстры"}),
        catalog_counts=AsyncMock(side_effect=lambda company_id, groups: [len(g) for g in groups]),
        open_requests_reach=AsyncMock(return_value=(7, 2)),
    )


@pytest.fixture
def service(repo, monkeypatch):
    monkeypatch.setattr(module.catalog_cache, "get", AsyncMock(return_value=("10 | Свет › Бра", VALID)))
    monkeypatch.setattr(module, "record_user_activity", AsyncMock())
    return CompanyDirectionsService(MagicMock(), repo=repo, companies=MagicMock(), ask=AsyncMock())


@pytest.mark.asyncio
async def test_get_is_empty_before_first_save(service):
    response = await service.get(COMPANY_USER)
    assert response.about_text is None and response.directions == []


@pytest.mark.asyncio
async def test_parse_builds_directions_with_counts_and_reach(service, repo):
    service.ask.return_value = (
        '{"directions": [{"title": "Освещение", "kind": "product", "quote": "бра",'
        ' "tags": [{"label": "Бра", "category_id": 10}, {"label": "Люстры", "category_id": 11}]}]}'
    )
    result = await service.parse(COMPANY_USER, "Продаём бра и люстры")
    assert result.recognized is True
    assert result.directions[0].catalog_products == 2
    assert [t.category_name for t in result.directions[0].tags] == ["Бра", "Люстры"]
    assert result.reach == DirectionsReach(will_see=7, sees_now=2)
    repo.open_requests_reach.assert_awaited_once_with(5, [10, 11])
    # Описание компании уходит отдельным сообщением, каталог — в системный промпт.
    messages = service.ask.await_args.args[0]
    assert messages[1] == {"role": "user", "content": "Продаём бра и люстры"}
    assert "10 | Свет › Бра" in messages[0]["content"]


@pytest.mark.asyncio
async def test_parse_without_model_is_not_an_error(service):
    service.ask.side_effect = RuntimeError("timeout")
    result = await service.parse(COMPANY_USER, "Продаём бра")
    assert result.recognized is False and result.directions == []


@pytest.mark.asyncio
async def test_save_refuses_category_outside_catalog(service, repo):
    body = DirectionsSave(
        about_text="Свет",
        directions=[DirectionInput(title="Свет", kind="product", tags=[{"category_id": 999, "label": "Что-то"}])],
    )
    with pytest.raises(HTTPException) as exc:
        await service.save(COMPANY_USER, body)
    assert exc.value.status_code == 422
    repo.replace.assert_not_awaited()


@pytest.mark.asyncio
async def test_save_writes_the_whole_set_and_journals_it(service, repo):
    body = DirectionsSave(
        about_text="  Продаём бра  ",
        service_area=" Москва ",
        directions=[DirectionInput(title=" Освещение ", kind="product", tags=[{"category_id": 10, "label": "Бра"}])],
    )
    await service.save(COMPANY_USER, body)
    company_id, about, service_area, delivery_area, directions = repo.replace.await_args.args
    assert (company_id, about, service_area, delivery_area) == (5, "Продаём бра", "Москва", None)
    assert directions[0]["title"] == "Освещение"
    assert directions[0]["tags"] == [{"category_id": 10, "label": "Бра"}]
    module.record_user_activity.assert_awaited_once()


@pytest.mark.asyncio
async def test_specialist_is_refused(service):
    with pytest.raises(HTTPException) as exc:
        await service.get({"id": 1, "user_type": "specialist"})
    assert exc.value.status_code == 403


# ---------------------------------------------------------------------------
# Роутер
# ---------------------------------------------------------------------------
@pytest.fixture
def client():
    mock = MagicMock(
        get=AsyncMock(return_value=DirectionsResponse()),
        parse=AsyncMock(
            return_value=DirectionsParseResponse(
                directions=[], reach=DirectionsReach(will_see=0, sees_now=0), recognized=False
            )
        ),
        preview=AsyncMock(return_value=DirectionsPreview(directions=[], reach=DirectionsReach(will_see=1, sees_now=0))),
        save=AsyncMock(return_value=DirectionsResponse(about_text="x")),
        categories=AsyncMock(return_value=[{"id": 1, "name": "Свет", "path": "Свет", "companies_count": 2}]),
    )
    app.dependency_overrides[security.get_current_user] = lambda: COMPANY_USER
    app.dependency_overrides[get_directions_service] = lambda: mock
    limiter.reset()
    with TestClient(app) as c:
        c.mock = mock
        yield c
    app.dependency_overrides.clear()


def test_router_get_and_parse(client):
    assert client.get("/api/procurement/company/directions").json()["directions"] == []
    assert client.post("/api/procurement/company/directions/parse", json={"text": "Свет"}).status_code == 200
    client.mock.parse.assert_awaited_once_with(COMPANY_USER, "Свет")


def test_router_categories_is_not_shadowed(client):
    # «/directions/categories» не должен уйти ни в чей другой маршрут.
    assert client.get("/api/procurement/company/directions/categories").json()[0]["path"] == "Свет"
    client.mock.categories.assert_awaited_once_with(COMPANY_USER)


def test_router_parse_refuses_blank_text(client):
    assert client.post("/api/procurement/company/directions/parse", json={"text": "   "}).status_code == 422


def test_router_save_and_preview(client):
    body = {"about_text": "Свет", "directions": [{"title": "Свет", "kind": "product", "tags": []}]}
    assert client.put("/api/procurement/company/directions", json=body).status_code == 200
    assert client.post("/api/procurement/company/directions/preview", json={"directions": []}).json()["reach"] == {
        "will_see": 1,
        "sees_now": 0,
    }


def test_router_refuses_unknown_kind(client):
    body = {"about_text": "Свет", "directions": [{"title": "Свет", "kind": "магазин", "tags": []}]}
    assert client.put("/api/procurement/company/directions", json=body).status_code == 422


def test_router_is_web_only():
    from tests.route_list import flat_routes

    paths = {r.path for r in flat_routes(app.routes)}
    assert "/api/procurement/company/directions" in paths
    assert "/api/v1/procurement/company/directions" not in paths
