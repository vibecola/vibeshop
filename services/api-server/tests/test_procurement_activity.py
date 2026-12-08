"""Журнал активности комплектации (NEC-619): словари и вызовы из сервисов."""

from unittest.mock import ANY, AsyncMock, MagicMock

import pytest

from app.models.activity import (
    ACTION_GROUPS,
    ACTION_TITLES,
    ENTITY_TITLES,
    ActivityAction,
    ActivityActorKind,
    ActivityEntity,
    ActivitySource,
)
from app.models.procurement import RequestsAdd, RequestUpdate, ProjectCreate
from app.services import procurement_categorizer, procurement_company, procurement_designer
from app.services.procurement_categorizer import RequestCategorizer
from app.services.procurement_company import ProcurementCompanyService
from app.services.procurement_designer import ProcurementDesignerService
from tests import test_procurement_company_service as company_tests
from tests import test_procurement_designer_service as designer_tests

pytestmark = pytest.mark.asyncio

NEW_ACTIONS = (
    ActivityAction.CANCELLED,
    ActivityAction.OFFER_SENT,
    ActivityAction.OFFER_WITHDRAWN,
    ActivityAction.OFFER_REJECTED,
    ActivityAction.OFFER_ACCEPTED,
    ActivityAction.CATEGORY_SET,
)
NEW_ENTITIES = (
    ActivityEntity.PROCUREMENT_PROJECT,
    ActivityEntity.PROCUREMENT_REQUEST,
    ActivityEntity.PROCUREMENT_OFFER,
)


async def test_new_entities_and_actions_have_titles_and_groups():
    for a in NEW_ACTIONS:
        assert a in ACTION_TITLES
        assert ACTION_GROUPS[a] == "Объект"
    for e in NEW_ENTITIES:
        assert e in ENTITY_TITLES
    assert ACTION_TITLES[ActivityAction.OFFER_SENT] == "Предложение отправлено"
    assert ENTITY_TITLES[ActivityEntity.PROCUREMENT_OFFER] == "Предложение по заявке"


@pytest.fixture
def record(monkeypatch):
    mock = AsyncMock()
    for module in (procurement_designer, procurement_company, procurement_categorizer):
        monkeypatch.setattr(module, "record_user_activity", mock)
    return mock


@pytest.fixture
def repo_d():
    r = designer_tests.configure_repo(MagicMock())
    r.get_offer_for_designer.return_value = {
        **designer_tests.OFFER, "company_id": 5, "request_id": 7,
        "delivery_terms": None, "service_terms": None, "comment": None,
    }
    return r


@pytest.fixture
def dsvc(repo_d, record, monkeypatch):
    monkeypatch.setattr(procurement_designer.catalog_cache, "get", AsyncMock(return_value=("", frozenset({260}))))
    monkeypatch.setattr(procurement_designer.category_options, "get", AsyncMock(return_value=[]))
    specialists = MagicMock(get_by_user_id=AsyncMock(return_value=dict(designer_tests.VERIFIED)))
    return ProcurementDesignerService(designer_tests.make_pool(MagicMock()), repo_d, specialists, MagicMock(), None)


async def test_accept_offer_journals_with_company_owner(dsvc, repo_d, record):
    await dsvc.accept_offer(designer_tests.SPECIALIST_USER, 9)
    # Выбор не закрывает проект: запись одна, о предложении, смены статуса заявки в журнале нет.
    record.assert_awaited_once_with(
        ANY, actor_user_id=10, action=ActivityAction.OFFER_ACCEPTED, entity_type=ActivityEntity.PROCUREMENT_OFFER,
        entity_id=9, company_id=5, specialist_id=3, metadata={"request_id": 7},
    )


async def test_reject_offer_journals(dsvc, repo_d, record):
    await dsvc.reject_offer(designer_tests.SPECIALIST_USER, 9)
    record.assert_any_await(
        ANY, actor_user_id=10, action=ActivityAction.OFFER_REJECTED, entity_type=ActivityEntity.PROCUREMENT_OFFER,
        entity_id=9, company_id=5, specialist_id=3, metadata={"request_id": 7},
    )


async def test_unaccept_and_unreject_are_not_decisions(dsvc, repo_d, record):
    """Снятие выбора и возврат отклонённого решения не несут: в журнал не идут."""
    await dsvc.unaccept_offer(designer_tests.SPECIALIST_USER, 9)
    await dsvc.unreject_offer(designer_tests.SPECIALIST_USER, 9)
    record.assert_not_awaited()


async def test_project_lifecycle_journaled_with_owner(dsvc, repo_d, record):
    user = designer_tests.SPECIALIST_USER
    await dsvc.create_project(
        user, ProjectCreate(city_id=1, title="Квартира", requests=[{"text": "Люстра", "category_id": 260}])
    )
    await dsvc.add_requests(user, 1, RequestsAdd(requests=[{"text": "Бра", "category_id": 260}]))
    await dsvc.close_project(user, 1)
    repo_d.lock_project_status.return_value = "archived"
    await dsvc.reopen_project(user, 1)
    await dsvc.delete_project(user, 1)
    seen = [(c.kwargs["action"], c.kwargs["entity_type"]) for c in record.await_args_list]
    assert seen == [
        (ActivityAction.CREATED, ActivityEntity.PROCUREMENT_PROJECT),
        (ActivityAction.UPDATED, ActivityEntity.PROCUREMENT_PROJECT),  # позиции добавлены
        (ActivityAction.UPDATED, ActivityEntity.PROCUREMENT_PROJECT),  # закрыт
        (ActivityAction.UPDATED, ActivityEntity.PROCUREMENT_PROJECT),  # открыт снова
        (ActivityAction.DELETED, ActivityEntity.PROCUREMENT_PROJECT),
    ]
    assert all(c.kwargs["specialist_id"] == 3 and c.kwargs["entity_id"] == 1 for c in record.await_args_list)
    assert all(c.kwargs["actor_user_id"] == 10 for c in record.await_args_list)
    assert record.await_args_list[1].kwargs["metadata"] == {"requests_added": 1}


async def test_designer_category_choice_journals_category_set(dsvc, record):
    await dsvc.update_request(designer_tests.SPECIALIST_USER, 11, RequestUpdate(category_id=260))
    # Событие про заявку проекта (её id), позиция — в метаданных.
    record.assert_awaited_once_with(
        ANY, actor_user_id=10, action=ActivityAction.CATEGORY_SET, entity_type=ActivityEntity.PROCUREMENT_REQUEST,
        entity_id=11, specialist_id=3, metadata={"category_id": 260, "source": "designer"},
    )


@pytest.fixture
def csvc(record):
    repo = MagicMock()
    for name in company_tests._METHODS.split():
        setattr(repo, name, AsyncMock())
    repo.get_request_for_company.return_value = dict(company_tests.REQUEST)
    repo.get_company_offer.return_value = dict(company_tests.OFFER_ROW)
    repo.fetch_company_products.return_value = [dict(company_tests.PRODUCT)]
    repo.upsert_offer.return_value = (dict(company_tests.OFFER_ROW), None)
    repo.delete_offer.return_value = "deleted"
    repo.list_offer_items.return_value = []
    return ProcurementCompanyService(MagicMock(), repo, None, MagicMock())


async def test_put_offer_journals_offer_sent(csvc, record):
    await csvc.put_offer(company_tests.COMPANY_USER, 7, company_tests._body())
    record.assert_any_await(
        ANY, action=ActivityAction.OFFER_SENT, entity_type=ActivityEntity.PROCUREMENT_OFFER,
        entity_id=9, company_id=5, metadata={"request_id": 7, "items": 1, "custom_items": 0},
    )


async def test_withdraw_offer_journals(csvc, record):
    await csvc.withdraw_offer(company_tests.COMPANY_USER, 7)
    record.assert_any_await(
        ANY, action=ActivityAction.OFFER_WITHDRAWN, entity_type=ActivityEntity.PROCUREMENT_OFFER,
        entity_id=9, company_id=5, metadata={"request_id": 7},
    )


async def test_categorizer_journals_as_system(record):
    repo = MagicMock(
        get_request_for_categorization=AsyncMock(
            return_value={"category_source": "pending", "text": "t", "request_id": 5, "specialist_id": 3}
        ),
        set_request_category=AsyncMock(return_value=True),
    )
    procurement_categorizer.catalog_cache._value = ("260 | Свет", frozenset({260}))
    procurement_categorizer.catalog_cache._expires = 1e18
    cat = RequestCategorizer(MagicMock(), repo, ask=AsyncMock(return_value="260"))
    try:
        assert await cat.categorize(11) == "ai"
    finally:
        procurement_categorizer.catalog_cache._value = None
        procurement_categorizer.catalog_cache._expires = 0.0
    # Владелец — дизайнер проекта, объект — заявка проекта, позиция — в метаданных.
    record.assert_awaited_once_with(
        ANY, action=ActivityAction.CATEGORY_SET, entity_type=ActivityEntity.PROCUREMENT_REQUEST, entity_id=11,
        specialist_id=3, actor_kind=ActivityActorKind.SYSTEM, actor_label="procurement-categorizer",
        source=ActivitySource.SYSTEM, metadata={"category_id": 260, "source": "ai"},
    )
