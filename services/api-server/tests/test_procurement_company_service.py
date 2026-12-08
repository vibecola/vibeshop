"""Сервис компании комплектации (NEC-617, NEC-640): допуск, изоляция, позиции проекта, предложение."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.exceptions import CompanyNotFound
from app.models.procurement import OfferInput
from app.repositories.procurement import RequestClosed
from app.services import procurement_company
from app.services.procurement_company import ProcurementCompanyService

pytestmark = pytest.mark.asyncio

COMPANY_USER = {"id": 20, "user_type": "company", "company_id": 5}
NOW = datetime(2026, 10, 1, tzinfo=UTC)

# Проект глазами компании: строка его технической заявки. Позиции читаются отдельно.
REQUEST = {
    "id": 7, "project_id": 1, "text": "Люстра в гостиную", "category_id": 260, "category_name": "Люстры", "budget_kopecks": None,
    "deadline": None, "status": "open", "created_at": NOW, "closed_at": None,
    "city_name": "Москва", "files_count": 1, "specialist_id": 3,
    "designer_name": "Анна", "designer_avatar_url": "a.jpg", "contact_mode": "designer",
    "designer_phone": "+7 900", "my_offer_id": None, "my_offer_status": None, "my_offer_updated_at": None,
    "my_viewed_at": None, "content_at": NOW, "changed_since_offer": False, "is_unread": True,
    # поля, которых компания видеть не должна, на случай если репозиторий их вернёт
    "project_title": "СЕКРЕТ-ПРОЕКТ", "client_note": "СЕКРЕТ-ЗАМЕТКА",
    "requests": [{"id": 8, "text": "СЕКРЕТ-СОСЕДНЯЯ-ЗАЯВКА"}],
}
PRODUCT = {
    "id": 1, "name": "Люстра", "price": Decimal("1000.00"), "is_published": True, "deleted_at": None,
    "group_deleted_at": None, "category_id": 260,
}
OFFER_ROW = {
    "id": 9, "request_id": 7, "company_id": 5, "status": "sent", "delivery_terms": None, "service_terms": None,
    "comment": None, "manager_name": "Иван", "manager_phone": "+7 1", "reward_kind": None, "reward_value": None,
    "created_at": NOW, "updated_at": NOW,
}
_METHODS = (
    "list_requests_for_company count_new_for_company get_request_for_company get_company_offer upsert_offer "
    "delete_offer fetch_company_products list_company_categories list_files list_offer_items "
    "count_tabs_for_company mark_viewed_by_company company_can_answer request_chat_open create_thread_message edit_thread_message"
)


def _body(**over) -> OfferInput:
    data = {"items": [{"product_id": 1}], "manager_name": "Иван", "manager_phone": "+7 1"}
    data.update(over)
    return OfferInput(**data)


@pytest.fixture
def repo():
    r = MagicMock()
    for name in _METHODS.split():
        setattr(r, name, AsyncMock())
    r.list_requests_for_company.return_value = ([], 0)
    r.get_request_for_company.return_value = dict(REQUEST)
    r.get_company_offer.return_value = None
    r.fetch_company_products.return_value = [dict(PRODUCT)]
    r.upsert_offer.return_value = (dict(OFFER_ROW), None)
    r.delete_offer.return_value = "deleted"
    r.list_files.return_value = []
    r.list_offer_items.return_value = []
    r.mark_viewed_by_company.return_value = False
    return r


@pytest.fixture
def notifier():
    return MagicMock(notify_new_offer=AsyncMock(), request_changed=AsyncMock(), signal_users=MagicMock())


@pytest.fixture
def companies():
    return MagicMock(get_id_by_user_id=AsyncMock(return_value=5))


@pytest.fixture
def service(repo, notifier, companies):
    return ProcurementCompanyService(MagicMock(), repo, notifier, companies)


async def _drain():
    await asyncio.sleep(0)
    await asyncio.sleep(0)


async def test_specialist_role_gets_403(service):
    with pytest.raises(HTTPException) as exc:
        await service.new_count({"id": 1, "user_type": "specialist"})
    assert exc.value.status_code == 403


async def test_company_without_company_id_is_resolved_by_user_id(service, repo, companies):
    await service.new_count({"id": 20, "user_type": "company"})
    companies.get_id_by_user_id.assert_awaited_once_with(20)
    repo.count_new_for_company.assert_awaited_once_with(5)


async def test_tab_counts(service, repo):
    repo.count_tabs_for_company.return_value = {"new": 2, "mine": 1, "won": 0, "closed": 4}
    counts = await service.tab_counts(COMPANY_USER)
    assert counts.model_dump() == {
        "new": 2, "mine": 1, "won": 0, "closed": 4, "unread_chats": {}, "unread_chat_count": 0,
    }
    repo.count_tabs_for_company.assert_awaited_once_with(5)


async def test_company_role_without_company_row_gets_403(service, companies):
    companies.get_id_by_user_id.side_effect = CompanyNotFound("нет")
    with pytest.raises(HTTPException) as exc:
        await service.new_count({"id": 1, "user_type": "company"})
    assert exc.value.status_code == 403 and exc.value.detail == "Раздел доступен компаниям"


async def test_invisible_request_is_404_not_403(service, repo):
    repo.get_request_for_company.return_value = None
    with pytest.raises(HTTPException) as exc:
        await service.get_request(COMPANY_USER, 7)
    assert exc.value.status_code == 404


async def test_card_carries_no_project_secrets_and_only_ready_files(service, repo):
    resp = await service.get_request(COMPANY_USER, 7)
    # Файлы только общие проектные и только готовые: отдельных файлов заявки больше нет.
    repo.list_files.assert_awaited_once_with(1, ready_only=True)
    dumped = resp.model_dump_json()
    assert "СЕКРЕТ" not in dumped
    assert "project_id" not in resp.model_dump()
    assert resp.specialist.avatar_url == "a.jpg" and resp.specialist.id == 3
    assert resp.contact.phone is None and resp.reward_allowed is True  # предложение не выбрано


async def test_contact_name_is_given_for_closed_request_too(service, repo):
    repo.get_request_for_company.return_value = {**REQUEST, "status": "closed"}
    resp = await service.get_request(COMPANY_USER, 7)
    assert resp.contact.name == "Анна" and resp.contact.phone is None


@pytest.mark.parametrize("status", [None, "sent", "rejected"])
async def test_designer_phone_hidden_until_the_offer_is_chosen(service, repo, status):
    # Номер дизайнера — только выбранной компании: иначе ему звонила бы каждая компания категории.
    repo.get_request_for_company.return_value = {**REQUEST, "my_offer_status": status}
    resp = await service.get_request(COMPANY_USER, 7)
    assert resp.contact.phone is None and resp.contact.name == "Анна"
    assert "+7 900" not in resp.model_dump_json()


async def test_designer_phone_given_once_the_offer_is_chosen(service, repo):
    repo.get_request_for_company.return_value = {**REQUEST, "my_offer_status": "accepted"}
    repo.get_company_offer.return_value = OFFER_ROW | {"status": "accepted"}
    assert (await service.get_request(COMPANY_USER, 7)).contact.phone == "+7 900"
    repo.get_company_offer.return_value = OFFER_ROW | {"status": "sent"}
    assert (await service.get_request(COMPANY_USER, 7)).contact.phone is None
    repo.get_request_for_company.return_value = {**REQUEST, "status": "closed", "my_offer_status": "accepted"}
    resp = await service.get_request(COMPANY_USER, 7)
    assert resp.contact.phone is None and resp.outcome == "lost"


async def test_client_contact_never_exposed(service, repo):
    repo.get_request_for_company.return_value = {
        **REQUEST, "contact_mode": "client", "contact_client_name": "Пётр", "contact_client_phone": "+7 222",
        "contact_phone": "+7 222", "my_offer_status": "sent",
    }
    resp = await service.get_request(COMPANY_USER, 7)
    assert resp.contact.name == "Анна" and resp.contact.phone is None and resp.contact.mode == "designer"
    assert "Пётр" not in resp.model_dump_json() and "+7 222" not in resp.model_dump_json()
    repo.get_request_for_company.return_value = {
        **REQUEST, "contact_mode": "client", "contact_client_name": "Пётр", "contact_phone": "+7 222",
        "status": "closed", "my_offer_status": "accepted",
    }
    resp = await service.get_request(COMPANY_USER, 7)
    assert resp.contact.phone is None
    assert "Пётр" not in resp.model_dump_json() and "+7 222" not in resp.model_dump_json()


async def test_reward_always_allowed(service, repo):
    repo.get_request_for_company.return_value = {**REQUEST, "contact_mode": "client"}
    assert (await service.get_request(COMPANY_USER, 7)).reward_allowed is True


async def test_cancelled_request_outcome(service, repo):
    repo.get_company_offer.return_value = dict(OFFER_ROW)
    repo.get_request_for_company.return_value = {**REQUEST, "status": "cancelled", "my_offer_status": "sent"}
    resp = await service.get_request(COMPANY_USER, 7)
    assert resp.outcome == "cancelled"


async def test_rejected_offer_is_reported_as_sent(service, repo):
    repo.get_request_for_company.return_value = {**REQUEST, "my_offer_status": "rejected"}
    repo.get_company_offer.return_value = {**OFFER_ROW, "status": "rejected"}
    resp = await service.get_request(COMPANY_USER, 7)
    assert resp.my_offer.status == "sent"
    assert resp.my_offer_status == "sent" and resp.outcome is None


async def test_unrejected_offer_back_to_sent(service, repo):
    repo.get_company_offer.return_value = dict(OFFER_ROW)
    repo.get_request_for_company.return_value = {**REQUEST, "my_offer_status": "sent"}
    resp = await service.get_request(COMPANY_USER, 7)
    assert resp.my_offer_status == "sent" and resp.outcome is None


async def test_list_hides_rejected_status_and_outcome(service, repo):
    repo.list_requests_for_company.return_value = ([{**REQUEST, "my_offer_status": "rejected"}], 1)
    resp = await service.list_requests(COMPANY_USER, "mine", None, "new", 0, 20)
    assert resp.items[0].my_offer_status == "sent" and resp.items[0].outcome is None


async def test_closed_tab_passes_through(service, repo):
    await service.list_requests(COMPANY_USER, "closed", "q", "budget", 10, 5)
    repo.list_requests_for_company.assert_awaited_once_with(5, "closed", "q", "budget", 10, 5)


async def test_new_count(service, repo):
    repo.count_new_for_company.return_value = 3
    assert (await service.new_count(COMPANY_USER)).count == 3
    repo.count_new_for_company.assert_awaited_once_with(5)


async def test_put_offer_on_invisible_request_is_404(service, repo):
    repo.get_request_for_company.return_value = None
    with pytest.raises(HTTPException) as exc:
        await service.put_offer(COMPANY_USER, 7, _body())
    assert exc.value.status_code == 404
    repo.upsert_offer.assert_not_awaited()


async def test_put_offer_rejects_unpublished_product(service, repo):
    repo.fetch_company_products.return_value = [{**PRODUCT, "is_published": False}]
    with pytest.raises(HTTPException) as exc:
        await service.put_offer(COMPANY_USER, 7, _body())
    assert exc.value.status_code == 422 and "Люстра" in exc.value.detail
    repo.upsert_offer.assert_not_awaited()


@pytest.mark.parametrize("field", ["deleted_at", "group_deleted_at"])
async def test_put_offer_rejects_deleted_product(service, repo, field):
    repo.fetch_company_products.return_value = [{**PRODUCT, field: NOW}]
    with pytest.raises(HTTPException) as exc:
        await service.put_offer(COMPANY_USER, 7, _body())
    assert exc.value.status_code == 422


async def test_put_offer_rejects_product_without_category(service, repo):
    repo.fetch_company_products.return_value = [{**PRODUCT, "category_id": None}]
    with pytest.raises(HTTPException) as exc:
        await service.put_offer(COMPANY_USER, 7, _body())
    assert exc.value.status_code == 422


async def test_put_offer_rejects_foreign_product(service, repo):
    repo.fetch_company_products.return_value = []
    with pytest.raises(HTTPException) as exc:
        await service.put_offer(COMPANY_USER, 7, _body())
    assert exc.value.status_code == 422 and exc.value.detail == "Товар не найден в вашем каталоге"
    repo.upsert_offer.assert_not_awaited()


async def test_put_offer_freezes_catalog_price_in_kopecks(service, repo):
    repo.fetch_company_products.return_value = [{**PRODUCT, "price": Decimal("1234.56")}]
    await service.put_offer(COMPANY_USER, 7, _body())
    assert repo.upsert_offer.await_args.args[3][0]["price_kopecks"] == 123456


async def test_put_offer_null_price_stays_null(service, repo):
    repo.fetch_company_products.return_value = [{**PRODUCT, "price": None}]
    await service.put_offer(COMPANY_USER, 7, _body())
    assert repo.upsert_offer.await_args.args[3][0]["price_kopecks"] is None


async def test_put_offer_reward_allowed_for_client_contact(service, repo):
    repo.get_request_for_company.return_value = {**REQUEST, "contact_mode": "client"}
    await service.put_offer(COMPANY_USER, 7, _body(reward_kind="percent", reward_value=5))
    repo.upsert_offer.assert_awaited_once()


async def test_put_offer_on_closed_request_is_409(service, repo):
    repo.upsert_offer.side_effect = RequestClosed()
    with pytest.raises(HTTPException) as exc:
        await service.put_offer(COMPANY_USER, 7, _body())
    assert exc.value.status_code == 409


@pytest.mark.parametrize("status", ["closed", "cancelled"])
async def test_closed_request_is_409_before_any_product_check(service, repo, status):
    repo.get_request_for_company.return_value = {**REQUEST, "status": status}
    repo.fetch_company_products.return_value = []  # товар чужой, но ответ всё равно про заявку
    with pytest.raises(HTTPException) as exc:
        await service.put_offer(COMPANY_USER, 7, _body())
    assert exc.value.status_code == 409
    repo.fetch_company_products.assert_not_awaited()
    repo.upsert_offer.assert_not_awaited()


async def test_company_service_uses_no_private_designer_helpers():
    source = Path(procurement_company.__file__).read_text(encoding="utf-8")
    assert "procurement_designer" not in source


async def test_new_offer_notifies_designer(service, repo, notifier):
    await service.put_offer(COMPANY_USER, 7, _body())
    await _drain()
    notifier.notify_new_offer.assert_awaited_once_with(9)


async def test_edit_over_rejected_notifies_again(service, repo, notifier):
    repo.upsert_offer.return_value = (dict(OFFER_ROW), "rejected")
    await service.put_offer(COMPANY_USER, 7, _body())
    await _drain()
    notifier.notify_new_offer.assert_awaited_once_with(9, reason="offer_updated")


async def test_edit_over_sent_is_silent(service, repo, notifier):
    repo.upsert_offer.return_value = (dict(OFFER_ROW), "sent")
    await service.put_offer(COMPANY_USER, 7, _body())
    await _drain()
    notifier.notify_new_offer.assert_not_awaited()
    notifier.request_changed.assert_awaited_once_with(7, "offer_updated", to="designer")


async def test_withdraw_emits_to_designer_only(service, notifier):
    await service.withdraw_offer(COMPANY_USER, 7)
    await _drain()
    notifier.request_changed.assert_awaited_once_with(7, "offer_withdrawn", to="designer")


async def test_failed_withdraw_emits_nothing(service, repo, notifier):
    repo.delete_offer.return_value = "closed"
    with pytest.raises(HTTPException):
        await service.withdraw_offer(COMPANY_USER, 7)
    await _drain()
    notifier.request_changed.assert_not_awaited()


async def test_notifier_failure_does_not_break_request(repo, notifier):
    notifier.notify_new_offer.side_effect = RuntimeError("boom")
    service = ProcurementCompanyService(MagicMock(), repo, notifier)
    resp = await service.put_offer(COMPANY_USER, 7, _body())
    await _drain()
    assert resp.id == 9


async def test_works_without_notifier(repo):
    service = ProcurementCompanyService(MagicMock(), repo)
    assert (await service.put_offer(COMPANY_USER, 7, _body())).id == 9


async def test_put_offer_response_hides_rejected(service, repo):
    repo.upsert_offer.return_value = ({**OFFER_ROW, "status": "rejected"}, "sent")
    assert (await service.put_offer(COMPANY_USER, 7, _body())).status == "sent"


async def test_withdraw_on_invisible_request_is_404(service, repo):
    repo.get_request_for_company.return_value = None
    with pytest.raises(HTTPException) as exc:
        await service.withdraw_offer(COMPANY_USER, 7)
    assert exc.value.status_code == 404
    repo.delete_offer.assert_not_awaited()


async def test_withdrawing_an_accepted_offer_is_409(service, repo, notifier, monkeypatch):
    """Дизайнер на выбранное уже рассчитывает: его не снять, файлы не освобождаются, никто не уведомлён."""
    release = MagicMock()
    record = AsyncMock()
    monkeypatch.setattr(procurement_company, "schedule_release", release)
    monkeypatch.setattr(procurement_company, "record_user_activity", record)
    repo.get_company_offer.return_value = {**OFFER_ROW, "status": "accepted"}
    repo.list_offer_items.return_value = [
        {"offer_id": 9, "product_id": None, "custom_files": [{"url": "u.jpg", "thumbnail_url": "t.webp"}]}
    ]
    repo.delete_offer.return_value = "accepted"
    with pytest.raises(HTTPException) as exc:
        await service.withdraw_offer(COMPANY_USER, 7)
    await _drain()
    assert exc.value.status_code == 409
    assert exc.value.detail == "Дизайнер выбрал это предложение, снять его нельзя"
    release.assert_not_called()
    record.assert_not_awaited()
    notifier.signal_users.assert_not_called()
    notifier.request_changed.assert_not_awaited()


async def test_withdraw_missing_is_404_closed_is_409(service, repo):
    repo.delete_offer.return_value = "missing"
    with pytest.raises(HTTPException) as e1:
        await service.withdraw_offer(COMPANY_USER, 7)
    repo.delete_offer.return_value = "closed"
    with pytest.raises(HTTPException) as e2:
        await service.withdraw_offer(COMPANY_USER, 7)
    assert (e1.value.status_code, e2.value.status_code) == (404, 409)


async def test_withdraw_deleted_returns_none(service, repo):
    assert await service.withdraw_offer(COMPANY_USER, 7) is None
    repo.delete_offer.assert_awaited_once_with(7, 5)


async def test_my_categories(service, repo):
    repo.list_company_categories.return_value = [{"id": 1, "name": "Свет", "parent_id": None, "has_products": True}]
    result = await service.my_categories(COMPANY_USER)
    assert result[0].name == "Свет"


async def test_list_carries_changed_since_offer(service, repo):
    repo.list_requests_for_company.return_value = ([{**REQUEST, "changed_since_offer": True}, dict(REQUEST)], 2)
    resp = await service.list_requests(COMPANY_USER, "mine", None, "new", 0, 20)
    assert [i.changed_since_offer for i in resp.items] == [True, False]


async def test_amount_discount_not_below_price(service, repo):
    repo.fetch_company_products.return_value = [{**PRODUCT, "price": Decimal("15000.00")}]
    body = _body(items=[{"product_id": 1, "discount_kind": "amount", "discount_value": 1500001}])
    with pytest.raises(HTTPException) as exc:
        await service.put_offer(COMPANY_USER, 7, body)
    assert exc.value.status_code == 422
    assert exc.value.detail == "Скидка больше цены товара «Люстра»"
    repo.upsert_offer.assert_not_awaited()


async def test_terms_replaces_legacy_fields(service, repo):
    await service.put_offer(
        COMPANY_USER, 7, _body(terms="Доставка 3 дня", delivery_terms="old", service_terms="s", comment="c")
    )
    data = repo.upsert_offer.await_args.args[2]
    assert data["terms"] == "Доставка 3 дня"
    assert data["delivery_terms"] is None and data["service_terms"] is None and data["comment"] is None


async def test_legacy_fields_still_accepted_without_terms(service, repo):
    await service.put_offer(COMPANY_USER, 7, _body(delivery_terms="old", service_terms="s", comment="c", terms="  "))
    data = repo.upsert_offer.await_args.args[2]
    assert data["terms"] is None
    assert (data["delivery_terms"], data["service_terms"], data["comment"]) == ("old", "s", "c")


async def test_closed_at_reaches_card_and_list(service, repo):
    repo.get_company_offer.return_value = dict(OFFER_ROW)
    closed = datetime(2026, 11, 5, 9, 30, tzinfo=UTC)
    row = {**REQUEST, "status": "closed", "closed_at": closed, "my_offer_status": "sent"}
    repo.get_request_for_company.return_value = dict(row)
    repo.list_requests_for_company.return_value = ([dict(row)], 1)

    card = await service.get_request(COMPANY_USER, 7)
    listed = await service.list_requests(COMPANY_USER, "closed", None, "new", 0, 20)

    assert card.closed_at == closed and card.outcome == "lost"
    assert listed.items[0].closed_at == closed


# ---------------------------------------------------------------------------
# Позиции проекта глазами компании (NEC-640)
# ---------------------------------------------------------------------------


def _list_row(**over):
    return {
        **REQUEST, "my_positions": ["Люстра в гостиную", "Бра", "Торшер", "Спот"], "first_position": "Диван угловой",
        "positions_count": 7, **over,
    }


async def test_first_visit_marks_nothing_new(service, repo):
    """Компания проект ещё не открывала и не отвечала: «новое» было бы всё, пометка ничего бы не значила."""
    resp = await service.get_request(COMPANY_USER, 7)
    assert resp.is_unread is False


async def test_card_marks_the_version_it_read(service, repo):
    content_at = NOW + timedelta(hours=2)
    repo.get_request_for_company.return_value = {**REQUEST, "content_at": content_at}
    await service.get_request(COMPANY_USER, 7, "push")
    repo.mark_viewed_by_company.assert_awaited_once_with(7, 5, content_at, "push")


async def test_won_offer_in_an_open_project(service, repo):
    """Выбор больше не закрывает проект: итог «выбрали вас» при открытой заявке."""
    repo.get_request_for_company.return_value = {**REQUEST, "my_offer_status": "accepted"}
    repo.get_company_offer.return_value = {**OFFER_ROW, "status": "accepted"}
    resp = await service.get_request(COMPANY_USER, 7)
    assert (resp.status, resp.outcome, resp.my_offer.status, resp.closed_at) == ("open", "won", "accepted", None)


async def test_added_items_notify_the_designer_as_extended(service, repo, notifier):
    """Компания дополнила ответ товарами: дизайнеру письмо и пуш, а не тихая правка."""
    repo.upsert_offer.return_value = ({**OFFER_ROW, "added_items": True, "replaced_items": []}, "sent")
    resp = await service.put_offer(COMPANY_USER, 7, _body())
    await _drain()
    notifier.notify_new_offer.assert_awaited_once_with(9, reason="offer_extended")
    notifier.request_changed.assert_not_awaited()
    notifier.signal_users.assert_called_once_with(7, "offer_updated", [20])
    # Служебные поля репозитория в ответ не уходят.
    assert "added_items" not in resp.model_dump() and "replaced_items" not in resp.model_dump()


async def test_extending_an_accepted_offer_also_notifies(service, repo, notifier):
    repo.upsert_offer.return_value = ({**OFFER_ROW, "status": "accepted", "added_items": True}, "accepted")
    resp = await service.put_offer(COMPANY_USER, 7, _body())
    await _drain()
    notifier.notify_new_offer.assert_awaited_once_with(9, reason="offer_extended")
    assert resp.status == "accepted"  # выбранное остаётся выбранным


@pytest.mark.parametrize("prev_status", ["sent", "accepted"])
async def test_edit_without_new_items_is_only_a_signal(service, repo, notifier, prev_status):
    repo.upsert_offer.return_value = ({**OFFER_ROW, "added_items": False}, prev_status)
    await service.put_offer(COMPANY_USER, 7, _body())
    await _drain()
    notifier.notify_new_offer.assert_not_awaited()
    notifier.request_changed.assert_awaited_once_with(7, "offer_updated", to="designer")


@pytest.mark.parametrize("prev_status,expected", [(None, {}), ("rejected", {"reason": "offer_updated"})])
async def test_first_answer_and_return_after_rejection_are_not_extensions(
    service, repo, notifier, prev_status, expected
):
    """У первого ответа и ответа поверх отказа свои письма: `added_items` их не перебивает."""
    repo.upsert_offer.return_value = ({**OFFER_ROW, "added_items": True}, prev_status)
    await service.put_offer(COMPANY_USER, 7, _body())
    await _drain()
    notifier.notify_new_offer.assert_awaited_once_with(9, **expected)


async def test_category_picker_uses_company_scope_and_current_search(service, repo):
    repo.list_company_request_categories = AsyncMock(return_value=[{"id": 9, "name": "Люстры"}])
    assert await service.request_categories(COMPANY_USER, "mine", "Анна") == [{"id": 9, "name": "Люстры"}]
    repo.list_company_request_categories.assert_awaited_once_with(5, "mine", "Анна")


async def test_designer_phone_is_scoped_to_the_selected_request(service, repo):
    other = REQUEST | {"id": 8, "text": "Торшер", "my_offer_status": "sent", "designer_phone": None}
    selected = REQUEST | {"my_offer_status": "accepted"}
    cards = {7: selected, 8: other}
    repo.get_request_for_company.side_effect = lambda request_id, _: cards.get(request_id)
    repo.get_company_offer.side_effect = lambda request_id, _: OFFER_ROW | {
        "status": cards[request_id]["my_offer_status"]
    }

    assert (await service.get_request(COMPANY_USER, 7)).contact.phone == "+7 900"
    assert "+7 900" not in (await service.get_request(COMPANY_USER, 8)).model_dump_json()
    cards[7] = selected | {"my_offer_status": "sent"}
    assert "+7 900" not in (await service.get_request(COMPANY_USER, 7)).model_dump_json()


@pytest.mark.asyncio
async def test_company_cannot_write_into_a_closed_request(service, repo, notifier):
    from app.models.procurement import ProcurementMessageCreate

    repo.company_can_answer.return_value = True
    repo.request_chat_open.return_value = False
    with pytest.raises(HTTPException) as exc:
        await service.send_request_message(COMPANY_USER, 1, ProcurementMessageCreate(text="Ещё актуально?"))
    assert exc.value.status_code == 409
    repo.create_thread_message.assert_not_awaited()
    notifier.signal_users.assert_not_called()


@pytest.mark.asyncio
async def test_company_edits_only_its_own_message_in_an_open_request(service, repo, notifier):
    from datetime import UTC, datetime

    from app.models.procurement import ProcurementMessageEdit

    now = datetime(2026, 11, 28, tzinfo=UTC)
    repo.request_chat_open.return_value = True
    repo.edit_thread_message.return_value = {
        "id": 4, "request_id": 1, "company_id": 5, "sender_role": "company", "text": "Уточнили",
        "quote_text": None, "quote_sender": None, "read_at": None, "created_at": now, "edited_at": now,
    }
    resp = await service.edit_request_message(COMPANY_USER, 1, 4, ProcurementMessageEdit(text="Уточнили"))
    repo.edit_thread_message.assert_awaited_once_with(4, 1, 5, "company", "Уточнили")
    assert resp.edited_at == now
    await _drain()
    notifier.request_changed.assert_awaited_with(1, "message_edited", to="designer")

    repo.edit_thread_message.return_value = None
    with pytest.raises(HTTPException) as exc:
        await service.edit_request_message(COMPANY_USER, 1, 4, ProcurementMessageEdit(text="x"))
    assert exc.value.status_code == 404

    repo.request_chat_open.return_value = False
    with pytest.raises(HTTPException) as exc:
        await service.edit_request_message(COMPANY_USER, 1, 4, ProcurementMessageEdit(text="x"))
    assert exc.value.status_code == 409
