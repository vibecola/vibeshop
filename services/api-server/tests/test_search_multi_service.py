"""MultiSearchService: порядок веток, что уходит в Typesense, отказ одной ветки. Плюс проверка тела."""
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.models.product_search import ProductSearchResponse
from app.models.search_multi import MultiSearchRequest
from app.services.search_multi.service import MultiSearchService

pytestmark = pytest.mark.asyncio

PRODUCTS = ProductSearchResponse(found=3, page=1, per_page=20, hits=[{"document": {"id": "7"}}], facet_counts=[])


class FakeTypesense:
    def __init__(self, fail_collection: str | None = None):
        self.calls: list[dict] = []
        self.fail_collection = fail_collection

    async def __call__(self, searches: list[dict]) -> list[dict]:
        self.calls += searches
        if any(s["collection"] == self.fail_collection for s in searches):
            raise RuntimeError("typesense down")
        return [{"found": 1, "hits": [{"document": {"id": s["collection"]}}]} for s in searches]


def _service(ts, products=None) -> tuple[MultiSearchService, AsyncMock]:
    products = products or AsyncMock()
    products.search = AsyncMock(return_value=PRODUCTS)
    return MultiSearchService(multi_search=ts, product_search=products), products


def _req(*searches: dict) -> MultiSearchRequest:
    return MultiSearchRequest(searches=list(searches))


async def test_results_come_back_in_request_order():
    ts = FakeTypesense()
    service, products = _service(ts)
    result = await service.search(_req(
        {"collection": "products", "q": "стул", "city_id": 1},
        {"collection": "specialists", "preset": "mobile_search_experts", "q": "стул"},
        {"collection": "projects", "preset": "mobile_search_projects", "q": "стул"},
    ))

    first, second, third = result["results"]
    assert first == PRODUCTS.model_dump(exclude={"refinements"})
    # Без уточнений ветка — прежней формы Typesense, без лишнего поля.
    assert "refinements" not in first
    assert second["hits"][0]["document"]["id"] == "specialists"
    assert third["hits"][0]["document"]["id"] == "projects"
    req = products.search.await_args.args[0]
    assert (req.q, req.city_id) == ("стул", 1)


async def test_refinements_reach_the_app_when_there_are_some():
    chips = [{"text": "серый", "kind": "attribute", "filter": {"field": "f_tsvet", "values": ["Серый"]}}]
    products = AsyncMock()
    service = MultiSearchService(multi_search=FakeTypesense(), product_search=products)
    products.search = AsyncMock(return_value=PRODUCTS.model_copy(update={"refinements": chips}))
    (result,) = (await service.search(_req({"collection": "products", "q": "серый диван"})))["results"]
    assert result["refinements"] == chips


async def test_specialists_lose_typos_projects_keep_them():
    ts = FakeTypesense()
    service, _ = _service(ts)
    await service.search(_req(
        {"collection": "specialists", "preset": "mobile_search_experts", "q": "стул",
         "filter_by": "city_ids:=[1]", "facet_by": "role", "max_facet_values": 100, "per_page": 5},
        {"collection": "projects", "q": "стул", "sort_by": "created_at:desc,_text_match:desc", "include_fields": "id"},
    ))

    specialists, projects = ts.calls
    assert specialists == {
        "collection": "specialists", "preset": "mobile_search_experts", "q": "стул", "num_typos": 0,
        "filter_by": "city_ids:=[1]", "facet_by": "role", "max_facet_values": 100, "page": 1, "per_page": 5,
    }
    assert "num_typos" not in projects
    assert projects["sort_by"] == "created_at:desc,_text_match:desc" and projects["include_fields"] == "id"
    # Непереданное не уходит в Typesense пустыми ключами.
    assert "preset" not in projects


async def test_projects_search_leaves_out_masters_and_keeps_client_filter():
    ts = FakeTypesense()
    service, _ = _service(ts)
    await service.search(_req(
        {"collection": "projects", "q": "стул"},
        {"collection": "projects", "q": "стул", "filter_by": "type:=a || type:=b"},
        {"collection": "specialists", "q": "стул"},
    ))

    bare, filtered, specialists = ts.calls
    assert bare["filter_by"] == "specialist_role:!=master"
    # Скобки: иначе `||` клиента вывел бы вторую половину из-под условия.
    assert filtered["filter_by"] == "(type:=a || type:=b) && specialist_role:!=master"
    assert "filter_by" not in specialists


async def test_failed_branch_is_marked_and_the_rest_survive():
    ts = FakeTypesense(fail_collection="projects")
    service, _ = _service(ts)
    result = await service.search(_req(
        {"collection": "projects", "q": "стул"},
        {"collection": "specialists", "q": "стул"},
    ))

    failed, ok = result["results"]
    assert failed == {"code": 503, "error": "Поиск временно недоступен"}
    assert ok["found"] == 1


async def test_failed_products_branch_is_marked_too():
    from app.services.product_search.service import ProductSearchUnavailable

    service, products = _service(FakeTypesense())
    products.search = AsyncMock(side_effect=ProductSearchUnavailable)
    result = await service.search(_req({"collection": "products", "q": "стул"}))
    assert result["results"] == [{"code": 503, "error": "Поиск временно недоступен"}]


async def test_typesense_error_result_is_passed_as_unavailable():
    async def ts(searches):
        return [{"code": 404, "error": "Could not find a preset"} for _ in searches]

    service, _ = _service(ts)
    result = await service.search(_req({"collection": "projects", "q": "стул"}))
    assert result["results"] == [{"code": 503, "error": "Поиск временно недоступен"}]


async def test_companies_branch_goes_through_company_search():
    ts = FakeTypesense()
    service, _ = _service(ts)
    await service.search(_req({"collection": "companies", "preset": "mobile_search_companies", "q": "стул"}))
    assert [c["collection"] for c in ts.calls[:2]] == ["companies", "products"]


# ─── Тело запроса ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("branch", [
    {"collection": "video_posts", "q": "x"},
    {"collection": "companies", "q": "x", "preset": "mobile_search_products"},
    {"collection": "specialists", "q": "x", "preset": "mobile_company_products"},
    {"collection": "projects", "q": "x", "x-typesense-api-key": "k"},
    {"collection": "projects", "q": "x", "group_by": "specialist_id"},
    {"collection": "companies", "q": "x", "sort_by": "created_at:desc"},
    {"collection": "products", "q": "x", "filter_by": "is_public:false"},
    {"collection": "projects", "q": "x", "per_page": 251},
    {"collection": "projects", "q": "x", "page": 501},
    {"q": "x"},
])
async def test_bad_branch_is_rejected(branch):
    with pytest.raises(ValidationError):
        _req(branch)


async def test_branch_count_is_bounded():
    with pytest.raises(ValidationError):
        MultiSearchRequest(searches=[])
    with pytest.raises(ValidationError):
        MultiSearchRequest(searches=[{"collection": "projects", "q": "x"}] * 9)


async def test_numbers_sent_as_strings_are_accepted():
    """Приложение местами приводит параметры к строкам (`value.toString()`)."""
    req = _req({"collection": "projects", "q": "x", "per_page": "20", "page": "2", "max_facet_values": "100"})
    branch = req.searches[0]
    assert (branch.per_page, branch.page, branch.max_facet_values) == (20, 2, 100)
