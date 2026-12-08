"""Сервис дизайнера комплектации (NEC-616, NEC-640): допуск, проект с позициями, решения по предложениям."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.models.activity import ActivityAction, ActivityEntity
from app.models.procurement import (
    ProcurementMessageCreate,
    ProcurementMessageEdit,
    MAX_FILES_PER_PROJECT,
    CategoryOption,
    ParseRequest,
    RequestsAdd,
    RequestUpdate,
    ProjectCreate,
    ProjectUpdate,
)
from app.services.procurement_designer import PROJECT_CLOSED_DETAIL, ProcurementDesignerService
from app.services.procurement_shared import final_price

SPECIALIST_USER = {"id": 10, "user_type": "specialist"}
VERIFIED = {"id": 3, "user_id": 10, "is_verified": True, "phone_number": "+7 900 000-00-00", "full_name": "Анна"}
NOW = datetime(2026, 10, 1, tzinfo=UTC)

PROJECT = {
    "id": 1, "specialist_id": 3, "title": "Квартира", "status": "active", "contact_mode": "designer",
    "client_note": None, "client_name": None, "client_phone": None, "city_id": None, "city_name": None,
    "created_at": NOW, "updated_at": NOW,
}
REQUEST = {
    "id": 5, "project_id": 1, "text": "Люстра в гостиную", "status": "open",
    "budget_kopecks": None, "deadline": None, "viewed_at": None, "content_updated_at": None,
    "category_id": 260, "live_category_id": 260, "category_name": "Люстры", "category_source": "designer",
    "created_at": NOW, "updated_at": NOW, "sort_order": 0,
}
OFFER = {
    "id": 9, "request_id": 5, "project_id": 1, "company_id": 2, "company_owner_user_id": 20, "status": "sent", "request_status": "open",
    "name": "Свет", "company_name": "Свет", "logo_url": None, "manager_name": "Иван", "manager_phone": "+7 111",
    "created_at": NOW, "updated_at": NOW,
}

_REPO_METHODS = (
    "create_project get_project get_project_id_by_key list_projects update_project set_project_status soft_delete_project "
    "cancel_project_requests lock_project_status list_files attach_files create_request list_project_requests "
    "get_request_project_id update_request request_has_offers touch_viewed close_request reopen_request "
    "count_request_views count_project_views project_reach set_requests_archived lock_request list_request_watchers "
    "replace_request delete_request list_offers_for_request list_offer_items get_offer_for_designer "
    "set_offer_status accept_offer unaccept_offer city_exists list_offer_revisions count_request_companies "
    "count_new_offers_for_specialist inherit_notified request_chat_open get_company_owner_user_id "
    "create_thread_message edit_thread_message"
)

OPTIONS = [CategoryOption(id=260, name="Люстры", path="Свет / Люстры", companies_count=4)]


def configure_repo(r: MagicMock) -> MagicMock:
    """Репозиторий с ответами «всё хорошо»; общий с тестами журнала."""
    for name in _REPO_METHODS.split():
        setattr(r, name, AsyncMock())
    r.get_project.return_value = dict(PROJECT)
    r.lock_project_status.return_value = "active"
    r.create_project.return_value = dict(PROJECT)
    r.update_project.return_value = dict(PROJECT)
    r.list_projects.return_value = ([], 0)
    r.list_files.return_value = []
    r.create_request.return_value = dict(REQUEST)
    r.get_request_project_id.return_value = 1
    r.close_request.return_value = True
    r.reopen_request.return_value = True
    r.count_request_views.return_value = 0
    r.count_project_views.return_value = 0
    r.project_reach.return_value = {}
    r.set_requests_archived.return_value = [5]
    r.list_project_requests.return_value = [dict(REQUEST)]
    r.lock_request.return_value = dict(REQUEST)
    r.list_request_watchers.return_value = {"notified_user_ids": [20]}
    r.update_request.return_value = dict(REQUEST)
    r.set_offer_status.return_value = True
    r.set_project_status.return_value = True
    r.soft_delete_project.return_value = True
    r.cancel_project_requests.return_value = []
    r.list_offers_for_request.return_value = []
    r.list_offer_items.return_value = []
    r.list_offer_revisions.return_value = []
    r.get_offer_for_designer.return_value = dict(OFFER)
    r.accept_offer.return_value = "accepted"
    r.unaccept_offer.return_value = True
    r.city_exists.return_value = True
    r.request_has_offers.return_value = False
    r.count_request_companies.return_value = {}
    return r


def make_pool(conn: MagicMock) -> MagicMock:
    conn.transaction.return_value.__aenter__ = AsyncMock(return_value=None)
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=None)
    pool = MagicMock()
    acquire = MagicMock()
    acquire.__aenter__ = AsyncMock(return_value=conn)
    acquire.__aexit__ = AsyncMock(return_value=None)
    pool.acquire.return_value = acquire
    return pool


@pytest.fixture
def conn():
    return MagicMock()


@pytest.fixture
def pool(conn):
    return make_pool(conn)


@pytest.fixture
def repo():
    return configure_repo(MagicMock())


@pytest.fixture
def specialists():
    s = MagicMock()
    s.get_by_user_id = AsyncMock(return_value=dict(VERIFIED))
    return s


@pytest.fixture
def categorizer():
    return MagicMock()


@pytest.fixture
def notifier():
    n = MagicMock()
    n.notify_new_request = AsyncMock()
    n.notify_new_requests = AsyncMock()
    n.notify_won = AsyncMock()
    n.request_changed = AsyncMock()
    return n


@pytest.fixture
def service(pool, repo, specialists, categorizer):
    return ProcurementDesignerService(pool, repo, specialists, categorizer)


@pytest.fixture
def service_n(pool, repo, specialists, categorizer, notifier):
    return ProcurementDesignerService(pool, repo, specialists, categorizer, notifier)


@pytest.fixture(autouse=True)
def catalog():
    with (
        patch("app.services.procurement_designer.catalog_cache") as c,
        patch("app.services.procurement_designer.category_options") as options,
    ):
        c.get = AsyncMock(return_value=("", frozenset({260, 261})))
        options.get = AsyncMock(return_value=list(OPTIONS))
        yield c


@pytest.fixture(autouse=True)
def journal():
    with patch("app.services.procurement_designer.record_user_activity", new=AsyncMock()) as mock:
        yield mock


async def _raises(coro, status):
    with pytest.raises(HTTPException) as exc:
        await coro
    assert exc.value.status_code == status
    return exc.value.detail


def _create(**over) -> ProjectCreate:
    return ProjectCreate(**({"city_id": 1, "requests": [{"text": "Люстра в гостиную", "category_id": 260}]} | over))


def _signals(notifier):
    return [(c.args, c.kwargs) for c in notifier.request_changed.await_args_list]


# ---------------------------------------------------------------------------
# Допуск
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unverified_specialist_gets_403(service, specialists):
    specialists.get_by_user_id.return_value = {**VERIFIED, "is_verified": False}
    detail = await _raises(service.list_projects(SPECIALIST_USER, "active", 0, 20), 403)
    assert detail == "Комплектация откроется после проверки профиля"


@pytest.mark.asyncio
async def test_missing_card_gets_403(service, specialists):
    specialists.get_by_user_id.return_value = None
    await _raises(service.list_projects(SPECIALIST_USER, "active", 0, 20), 403)


@pytest.mark.asyncio
async def test_company_role_gets_403(service):
    detail = await _raises(service.list_projects({"id": 1, "user_type": "company"}, "active", 0, 20), 403)
    assert detail == "Раздел доступен специалистам"


@pytest.mark.asyncio
async def test_master_cannot_use_the_section(service, specialists):
    specialists.get_by_user_id.return_value = {**VERIFIED, "role": "master"}
    await _raises(service.list_projects({"id": 1, "user_type": "specialist"}, "active", 0, 20), 403)


@pytest.mark.asyncio
async def test_designer_outside_pilot_gets_403(service, specialists, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "PROCUREMENT_PILOT_SPECIALIST_USERNAMES", ["testexpert"])
    await _raises(
        service.list_projects({"id": 1, "user_type": "specialist", "username": "other"}, "active", 0, 20), 403
    )
    specialists.get_by_user_id.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "call",
    [
        lambda s: s.new_count(SPECIALIST_USER),
        lambda s: s.categories(SPECIALIST_USER),
        lambda s: s.parse(SPECIALIST_USER, ParseRequest(text="люстра")),
        lambda s: s.create_project(SPECIALIST_USER, _create()),
        lambda s: s.add_requests(SPECIALIST_USER, 1, RequestsAdd(requests=[{"text": "Бра", "category_id": 261}])),
        lambda s: s.update_request(SPECIALIST_USER, 11, RequestUpdate(closed=True)),
        lambda s: s.delete_request(SPECIALIST_USER, 11),
        lambda s: s.close_project(SPECIALIST_USER, 1),
        lambda s: s.reopen_project(SPECIALIST_USER, 1),
        lambda s: s.accept_offer(SPECIALIST_USER, 9),
        lambda s: s.unaccept_offer(SPECIALIST_USER, 9),
        lambda s: s.project_id_by_request(SPECIALIST_USER, 5),
    ],
)
async def test_every_entry_is_for_verified_designers(service, specialists, repo, call):
    specialists.get_by_user_id.return_value = {**VERIFIED, "is_verified": False}
    await _raises(call(service), 403)
    assert not repo.mock_calls  # до базы дело не дошло


# ---------------------------------------------------------------------------
# Разбор текста
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_parse_fills_category_names_and_company_counts(service, repo, pool):
    parsed = (
        "Свет и мебель",
        [
            {"text": "Люстра", "category_id": 260},
            {"text": "Кресло", "category_id": None},
            {"text": "Ковёр", "category_id": 999},  # в каталоге есть, в списке выбора нет
        ],
        True,
    )
    with patch("app.services.procurement_designer.parse_text", new=AsyncMock(return_value=parsed)) as parse_text:
        resp = await service.parse(SPECIALIST_USER, ParseRequest(text="  нужна люстра  "))
    parse_text.assert_awaited_once_with(pool, "нужна люстра")
    assert resp.title == "Свет и мебель" and resp.recognized is True
    assert [(p.text, p.category_id, p.category_name, p.companies_count) for p in resp.requests] == [
        ("Люстра", 260, "Люстры", 4),
        ("Кресло", None, None, None),
        ("Ковёр", None, None, None),
    ]
    # Разбор ничего не сохраняет: дизайнер ещё не нажал «Отправить».
    assert not repo.mock_calls


@pytest.mark.asyncio
async def test_parse_passes_the_unrecognized_flag(service):
    parsed = ("люстра", [{"text": "люстра", "category_id": None}], False)
    with patch("app.services.procurement_designer.parse_text", new=AsyncMock(return_value=parsed)):
        resp = await service.parse(SPECIALIST_USER, ParseRequest(text="люстра"))
    assert resp.recognized is False and resp.requests[0].category_id is None


# ---------------------------------------------------------------------------
# Создание проекта
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_review_returns_categories_without_publishing(service, repo):
    from app.models.procurement import ReviewRequest

    with patch("app.services.procurement_designer.review_positions", new=AsyncMock(
        return_value=[{"text": "Люстра", "category_id": 260}]
    )):
        response = await service.review(SPECIALIST_USER, ReviewRequest(
            requests=[{"text": "Люстра", "category_id": 260}]
        ))
    assert response.requests[0].category_name == "Люстры"
    repo.create_project.assert_not_awaited()
    repo.create_request.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_review_is_retryable_and_does_not_create_project(service, repo):
    from app.models.procurement import ReviewRequest

    with patch("app.services.procurement_designer.review_positions", new=AsyncMock(
        side_effect=ValueError("missing position")
    )):
        assert "проверить список" in await _raises(service.review(
            SPECIALIST_USER, ReviewRequest(requests=[{"text": "Люстра"}])
        ), 503)
    repo.create_project.assert_not_awaited()


@pytest.mark.asyncio
async def test_client_contact_requires_name_and_phone(service):
    detail = await _raises(
        service.create_project(SPECIALIST_USER, _create(contact_mode="client", client_name="Пётр")), 422
    )
    assert "заказчик" in detail


@pytest.mark.asyncio
@pytest.mark.parametrize("title", [None, "", "   "])
async def test_project_without_title_is_named_after_the_first_position(service, repo, title):
    body = _create(
        title=title,
        requests=[
            {"text": "Люстра латунная на шесть плафонов для высокого потолка в большой гостиной", "category_id": 260},
            {"text": "Кресло", "category_id": 261},
        ],
    )
    await service.create_project(SPECIALIST_USER, body)
    written = repo.create_project.await_args.args[1]["title"]
    assert written == "Люстра латунная на шесть плафонов для высокого потолка в"  # до 60 символов, по слову


@pytest.mark.asyncio
async def test_project_title_from_the_form_is_kept(service, repo):
    await service.create_project(SPECIALIST_USER, _create(title="  Квартира на Соколе "))
    assert repo.create_project.await_args.args[1]["title"] == "Квартира на Соколе"


@pytest.mark.asyncio
async def test_unknown_category_is_422_and_creates_nothing(service, repo, pool, categorizer):
    body = _create(requests=[{"text": "Люстра", "category_id": 260}, {"text": "Ковёр", "category_id": 999999}])
    assert await _raises(service.create_project(SPECIALIST_USER, body), 422) == "Такой категории нет в каталоге"
    pool.acquire.assert_not_called()
    repo.create_project.assert_not_awaited()
    categorizer.schedule.assert_not_called()


@pytest.mark.asyncio
async def test_create_sends_nothing_to_the_categorizer(service, categorizer):
    """Позицию без категории проект не примет, так что фоновому проходу при создании делать нечего."""
    with pytest.raises(ValidationError, match="Выберите категорию"):
        _create(requests=[{"text": "Люстра", "category_id": 260}, {"text": "Кресло"}])
    await service.create_project(SPECIALIST_USER, _create())
    categorizer.schedule.assert_not_called()


@pytest.mark.asyncio
async def test_project_without_files_checks_and_attaches_nothing(service, repo, monkeypatch):
    verify = AsyncMock()
    monkeypatch.setattr("app.services.procurement_designer.verify_uploaded", verify)
    await service.create_project(SPECIALIST_USER, _create())
    verify.assert_not_awaited()
    repo.attach_files.assert_not_awaited()


@pytest.mark.asyncio
async def test_bad_file_creates_nothing(service, repo, pool, monkeypatch):
    monkeypatch.setattr(
        "app.services.procurement_designer.verify_uploaded",
        AsyncMock(side_effect=HTTPException(status_code=422, detail="Файл не найден")),
    )
    body = _create(files=[{"url": "u", "kind": "pdf", "original_name": "a.pdf"}])
    await _raises(service.create_project(SPECIALIST_USER, body), 422)
    pool.acquire.assert_not_called()
    repo.create_project.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("concurrent", [False, True])
async def test_replayed_creation_returns_same_project_without_mailing(service_n, repo, notifier, concurrent):
    body = _create(idempotency_key="7a03bd61-d07f-415d-9b2c-a7d962072027")
    repo.get_project_id_by_key.side_effect = [None, 1] if concurrent else [1]
    repo.create_project.return_value = None

    assert (await service_n.create_project(SPECIALIST_USER, body)).id == 1
    assert repo.create_project.await_count == int(concurrent)
    repo.create_request.assert_not_awaited()
    repo.create_request.assert_not_awaited()
    await asyncio.sleep(0)
    notifier.notify_new_request.assert_not_awaited()


@pytest.mark.asyncio
async def test_mailing_starts_right_after_create(service_n, repo, notifier, categorizer):
    repo.create_request.side_effect = [REQUEST | {"id": 11}, REQUEST | {"id": 12}]
    body = _create(requests=[{"text": "Кресло", "category_id": 261}, {"text": "Люстра", "category_id": 260}])
    await service_n.create_project(SPECIALIST_USER, body)
    await asyncio.sleep(0)
    # Пачка заявок уходит одним вызовом: компания получит 1 письмо и 1 пуш.
    notifier.notify_new_requests.assert_awaited_once_with([11, 12], signal_designer=False)
    notifier.notify_new_request.assert_not_awaited()
    categorizer.schedule.assert_not_called()
    notifier.request_changed.assert_not_awaited()


def test_project_where_every_position_lacks_a_category_is_refused():
    """Раньше такой проект ждал фонового прохода без рассылки; теперь его не примет модель."""
    with pytest.raises(ValidationError, match="Выберите категорию"):
        _create(requests=[{"text": "Кресло"}, {"text": "Ковёр"}])


@pytest.mark.asyncio
async def test_notifier_failure_does_not_break_create(service_n, notifier):
    notifier.notify_new_request.side_effect = RuntimeError("smtp down")
    resp = await service_n.create_project(SPECIALIST_USER, _create())
    await asyncio.sleep(0)
    assert resp.id == 1


@pytest.mark.asyncio
async def test_no_notifier_is_fine(service):
    assert (await service.create_project(SPECIALIST_USER, _create())).requests[0].id == 5


@pytest.mark.asyncio
async def test_create_journals_the_project_with_its_owner(service, journal):
    positions = [{"text": "Люстра", "category_id": 260}, {"text": "Бра", "category_id": 261}]
    await service.create_project(SPECIALIST_USER, _create(requests=positions))
    kwargs = journal.await_args.kwargs
    assert (kwargs["action"], kwargs["entity_type"]) == (ActivityAction.CREATED, ActivityEntity.PROCUREMENT_PROJECT)
    assert kwargs["entity_id"] == 1 and kwargs["specialist_id"] == 3 and kwargs["actor_user_id"] == 10
    assert kwargs["metadata"] == {"status": "active", "requests_count": 2}


@pytest.mark.asyncio
async def test_create_project_with_unknown_city_is_422(service, repo):
    repo.city_exists.return_value = False
    detail = await _raises(service.create_project(SPECIALIST_USER, _create(city_id=999)), 422)
    assert detail == "Такого города нет в справочнике"
    repo.create_project.assert_not_awaited()


@pytest.mark.asyncio
async def test_city_outside_int4_never_reaches_the_query(service, repo):
    with pytest.raises(ValidationError):
        _create(city_id=2**40)
    repo.city_exists.assert_not_awaited()


# ---------------------------------------------------------------------------
# Карточка проекта
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_foreign_project_is_404(service, repo):
    repo.get_project.return_value = None
    await _raises(service.get_project(SPECIALIST_USER, 1), 404)
    repo.get_project.assert_awaited_once_with(1, 3, None)


@pytest.mark.asyncio
async def test_opening_the_project_marks_new_offers_before_touch(service, repo):
    repo.list_project_requests.return_value = [REQUEST | {"viewed_at": NOW}]
    repo.list_offers_for_request.return_value = [
        {**OFFER, "id": 9, "updated_at": NOW + timedelta(hours=1)},
        {**OFFER, "id": 10, "updated_at": NOW - timedelta(hours=1)},
        {**OFFER, "id": 12, "status": "accepted", "updated_at": NOW + timedelta(minutes=5)},
    ]
    resp = await service.get_project(SPECIALIST_USER, 1)
    assert [o.is_new for o in resp.requests[0].offers] == [True, False, False]  # выбранное новым не бывает
    assert (resp.offers_count, resp.new_offers_count) == (3, 1)
    # Отметка — по последнему показанному предложению, а не по времени запроса.
    repo.touch_viewed.assert_awaited_once_with(5, NOW + timedelta(hours=1))


@pytest.mark.asyncio
async def test_opening_project_without_offers_marks_nothing(service, repo):
    await service.get_project(SPECIALIST_USER, 1)
    repo.touch_viewed.assert_not_awaited()
    repo.list_offer_revisions.assert_not_awaited()


@pytest.mark.asyncio
async def test_writes_do_not_mark_offers_seen(service, repo):
    repo.list_offers_for_request.return_value = [dict(OFFER)]
    await service.close_project(SPECIALIST_USER, 1)
    await service.reject_offer(SPECIALIST_USER, 9)
    await service.add_requests(SPECIALIST_USER, 1, RequestsAdd(requests=[{"text": "Бра", "category_id": 261}]))
    repo.touch_viewed.assert_not_awaited()


@pytest.mark.asyncio
async def test_designer_sees_reward_and_rejected_offers(service, repo):
    repo.list_offers_for_request.return_value = [
        {**OFFER, "status": "rejected", "reward_kind": "percent", "reward_value": 5}
    ]
    resp = await service.get_project(SPECIALIST_USER, 1)
    assert resp.requests[0].offers[0].status == "rejected" and resp.requests[0].offers[0].reward_value == 5
    assert (resp.offers_count, resp.new_offers_count) == (0, 0)


@pytest.mark.asyncio
async def test_accepted_offer_carries_its_snapshot_and_later_edits(service, repo):
    snapshot = {"items": [], "company": {"id": 2, "name": "Свет"}}
    accepted_at = NOW + timedelta(hours=1)
    repo.list_offers_for_request.return_value = [
        {**OFFER, "id": 9, "status": "accepted", "accepted_at": accepted_at, "accepted_snapshot": snapshot,
         "updated_at": NOW},
        {**OFFER, "id": 10, "status": "accepted", "accepted_at": accepted_at, "accepted_snapshot": snapshot,
         "updated_at": accepted_at + timedelta(minutes=1)},
        # Выбор сняли: решает статус, а не оставшиеся в строке поля.
        {**OFFER, "id": 12, "status": "sent", "accepted_at": accepted_at, "accepted_snapshot": snapshot},
    ]
    first, second, third = (await service.get_project(SPECIALIST_USER, 1 )).requests[0].offers
    assert (first.accepted_at, first.accepted_snapshot, first.changed_after_accept) == (accepted_at, snapshot, False)
    assert second.changed_after_accept is True
    assert (third.accepted_at, third.accepted_snapshot, third.changed_after_accept) == (None, None, False)


@pytest.mark.asyncio
async def test_designer_contact_carries_specialist(service):
    resp = await service.get_project(SPECIALIST_USER, 1)
    assert resp.contact.mode == "designer" and resp.contact.specialist_id == 3
    assert resp.contact.phone == VERIFIED["phone_number"] and resp.contact.name == "Анна"


@pytest.mark.asyncio
async def test_client_contact_has_no_specialist(service, repo):
    repo.get_project.return_value = {
        **PROJECT, "contact_mode": "client", "client_name": "Пётр", "client_phone": "+7 222"
    }
    resp = await service.get_project(SPECIALIST_USER, 1)
    assert resp.contact.specialist_id is None and resp.contact.phone == "+7 222" and resp.contact.name == "Пётр"


@pytest.mark.asyncio
async def test_blank_client_name_reads_as_null(service, repo):
    repo.get_project.return_value = {**PROJECT, "contact_mode": "client", "client_name": ""}
    assert (await service.get_project(SPECIALIST_USER, 1)).contact.name is None


@pytest.mark.asyncio
async def test_project_card_cover_skips_pdf_and_pending(service, repo):
    file = {"original_name": "a", "size_bytes": 1, "sort_order": 0, "thumbnail_url": None}
    repo.list_files.return_value = [
        {**file, "id": 1, "url": "a.pdf", "kind": "pdf", "status": "ready"},
        {**file, "id": 2, "url": "p.jpg", "kind": "image", "status": "pending"},
        {**file, "id": 3, "url": "c.jpg", "kind": "image", "status": "ready", "thumbnail_url": "c.webp"},
    ]
    resp = await service.get_project(SPECIALIST_USER, 1)
    assert resp.cover_url == "c.webp" and [f.id for f in resp.files] == [1, 2, 3]
    repo.list_files.assert_awaited_once_with(1)  # только общие файлы проекта


@pytest.mark.asyncio
async def test_project_list_passes_search_and_reads_counts(service, repo):
    repo.list_projects.return_value = (
        [
            {**PROJECT, "cover_url": "t.webp", "requests_count": 4, "open_requests_count": 3, "offers_count": 2,
             "new_offers_count": 1, "budget_kopecks": 100_00, "request_id": 5},
            {**PROJECT, "id": 2, "requests_count": None},  # проект без строки заявки: счётчики пусты
        ],
        2,
    )
    resp = await service.list_projects(SPECIALIST_USER, "active", 0, 20, "пётр")
    repo.list_projects.assert_awaited_once_with(3, "active", 0, 20, "пётр")
    first, second = resp.items
    assert (first.cover_url, first.budget_kopecks) == ("t.webp", 100_00)
    assert (first.requests_count, first.open_requests_count, first.offers_count, first.new_offers_count) == (
        4, 3, 2, 1,
    )
    assert (second.requests_count, second.open_requests_count, second.offers_count) == (0, 0, 0)
    assert resp.total == 2


@pytest.mark.asyncio
async def test_new_count_is_the_specialists_own(service, repo):
    repo.count_new_offers_for_specialist.return_value = 4
    assert (await service.new_count(SPECIALIST_USER)).count == 4
    repo.count_new_offers_for_specialist.assert_awaited_once_with(3)


@pytest.mark.asyncio
async def test_categories_come_from_the_cache(service):
    assert await service.categories(SPECIALIST_USER) == OPTIONS


@pytest.mark.asyncio
async def test_project_by_request_id(service, repo):
    assert await service.project_id_by_request(SPECIALIST_USER, 5) == 1
    repo.get_request_project_id.assert_awaited_once_with(5, 3)
    repo.get_request_project_id.return_value = None  # чужая или несуществующая заявка
    await _raises(service.project_id_by_request(SPECIALIST_USER, 5), 404)


# ---------------------------------------------------------------------------
# Правка проекта
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_project_to_client_mode_checks_merged_contact(service, repo):
    await _raises(service.update_project(SPECIALIST_USER, 1, ProjectUpdate(contact_mode="client")), 422)
    repo.update_project.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_project_with_unknown_city_is_422(service, repo):
    repo.city_exists.return_value = False
    await _raises(service.update_project(SPECIALIST_USER, 1, ProjectUpdate(city_id=999)), 422)
    repo.update_project.assert_not_awaited()


@pytest.mark.asyncio
async def test_clearing_city_is_refused(service, repo, conn):
    detail = await _raises(service.update_project(SPECIALIST_USER, 1, ProjectUpdate(city_id=None)), 422)
    assert detail == "Укажите город проекта"
    repo.city_exists.assert_not_awaited()
    repo.update_project.assert_not_awaited()


@pytest.mark.asyncio
async def test_changing_city_dispatches_open_requests_to_new_city_companies(service_n, repo, notifier):
    repo.get_project.return_value = {**PROJECT, "city_id": 1}
    await service_n.update_project(SPECIALIST_USER, 1, ProjectUpdate(city_id=2))
    await asyncio.sleep(0)
    repo.update_project.assert_awaited_once_with(1, 3, {"city_id": 2})
    assert _signals(notifier) == [((5, "request_updated"), {"to": "audience"})]
    notifier.notify_new_request.assert_awaited_once_with(5, signal_designer=False)


@pytest.mark.asyncio
async def test_null_title_and_contact_mode_mean_do_not_touch(service, repo, conn):
    await service.update_project(SPECIALIST_USER, 1, ProjectUpdate(title=None, contact_mode=None, client_note="x"))
    repo.update_project.assert_awaited_once_with(1, 3, {"client_note": "x"})


@pytest.mark.asyncio
async def test_budget_and_deadline_live_on_the_request_row(service_n, repo, conn, notifier):
    body = ProjectUpdate(title="Дом", budget_kopecks=500_00, deadline="2026-12-01")
    await service_n.update_project(SPECIALIST_USER, 1, body)
    await asyncio.sleep(0)
    repo.update_project.assert_awaited_once_with(
        1, 3, {"title": "Дом", "budget_kopecks": 500_00, "deadline": date(2026, 12, 1)}
    )
    repo.update_request.assert_not_awaited()
    # Бюджет и срок компания видит: её экран перечитывает проект.
    assert _signals(notifier) == [((5, "request_updated"), {"to": "audience"})]


@pytest.mark.asyncio
async def test_private_project_fields_signal_nobody(service_n, notifier):
    """Название и заметку заказчика компания не видит: дёргать её экран незачем."""
    await service_n.update_project(SPECIALIST_USER, 1, ProjectUpdate(title="Дом", client_note="тихий заказчик"))
    await asyncio.sleep(0)
    notifier.request_changed.assert_not_awaited()


@pytest.mark.asyncio
async def test_update_of_vanished_project_is_404(service, repo):
    repo.update_project.return_value = None
    await _raises(service.update_project(SPECIALIST_USER, 1, ProjectUpdate(title="Дом", budget_kopecks=1)), 404)
    repo.update_request.assert_not_awaited()


# ---------------------------------------------------------------------------
# Закрыть, открыть, удалить проект
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_close_takes_the_project_row_before_the_request(service_n, repo, conn, notifier, journal):
    writes = MagicMock()
    writes.attach_mock(repo.set_project_status, "project")
    writes.attach_mock(repo.set_requests_archived, "request")
    await service_n.close_project(SPECIALIST_USER, 1)
    await asyncio.sleep(0)
    # Добавление позиций держит строку проекта FOR SHARE: обратный порядок оставил бы открытую заявку.
    assert [c[0] for c in writes.mock_calls] == ["project", "request"]
    repo.set_project_status.assert_awaited_once_with(1, 3, "archived", conn)
    repo.set_requests_archived.assert_awaited_once_with(1, True, conn)
    assert _signals(notifier) == [((5, "request_closed"), {"to": "audience"})]
    assert journal.await_args.kwargs["metadata"]["changes"]["status"] == ["active", "archived"]
    notifier.notify_new_request.assert_not_awaited()


@pytest.mark.asyncio
async def test_closing_a_closed_project_is_409_and_silent(service_n, repo, notifier, journal):
    repo.lock_project_status.return_value = "archived"
    await _raises(service_n.close_project(SPECIALIST_USER, 1), 409)
    await asyncio.sleep(0)
    notifier.request_changed.assert_not_awaited()
    journal.assert_not_awaited()


@pytest.mark.asyncio
async def test_reopen_mails_companies_that_have_not_seen_the_project(service_n, repo, conn, notifier, journal):
    repo.lock_project_status.return_value = "archived"
    await service_n.reopen_project(SPECIALIST_USER, 1)
    await asyncio.sleep(0)
    repo.set_project_status.assert_awaited_once_with(1, 3, "active", conn)
    repo.set_requests_archived.assert_awaited_once_with(1, False, conn)
    notifier.notify_new_request.assert_awaited_once_with(5, signal_designer=False)
    assert journal.await_args.kwargs["metadata"]["changes"]["status"] == ["archived", "active"]


@pytest.mark.asyncio
async def test_reopening_an_open_or_cancelled_project_is_409(service_n, repo, notifier):
    await _raises(service_n.reopen_project(SPECIALIST_USER, 1), 409)
    await asyncio.sleep(0)
    notifier.notify_new_request.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["close_project", "reopen_project", "delete_project"])
async def test_foreign_project_cannot_be_closed_reopened_or_deleted(service, repo, method):
    repo.get_project.return_value = None
    repo.lock_project_status.return_value = None
    await _raises(getattr(service, method)(SPECIALIST_USER, 1), 404)
    repo.set_project_status.assert_not_awaited()
    repo.soft_delete_project.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_project_cancels_its_request_and_signals(service_n, repo, conn, notifier):
    repo.cancel_project_requests.return_value = [5]
    writes = MagicMock()
    writes.attach_mock(repo.soft_delete_project, "project")
    writes.attach_mock(repo.cancel_project_requests, "request")
    await service_n.delete_project(SPECIALIST_USER, 1)
    await asyncio.sleep(0)
    assert [c[0] for c in writes.mock_calls] == ["project", "request"]
    repo.soft_delete_project.assert_awaited_once_with(1, 3, conn)
    repo.cancel_project_requests.assert_awaited_once_with(1, conn)
    assert _signals(notifier) == [((5, "request_cancelled"), {"to": "audience"})]


@pytest.mark.asyncio
async def test_delete_project_that_fails_emits_nothing(service_n, repo, notifier):
    repo.soft_delete_project.return_value = False
    await _raises(service_n.delete_project(SPECIALIST_USER, 1), 404)
    await asyncio.sleep(0)
    repo.cancel_project_requests.assert_not_awaited()
    notifier.request_changed.assert_not_awaited()


# ---------------------------------------------------------------------------
# Позиции
# ---------------------------------------------------------------------------


def _add(*positions) -> RequestsAdd:
    return RequestsAdd(requests=list(positions) or [{"text": "Бра", "category_id": 261}])


@pytest.mark.asyncio
async def test_add_requests_to_a_foreign_project_is_404(service, repo):
    repo.lock_project_status.return_value = None
    await _raises(service.add_requests(SPECIALIST_USER, 1, _add()), 404)
    repo.create_request.assert_not_awaited()


@pytest.mark.asyncio
async def test_add_requests_with_unknown_category_is_422_before_the_transaction(service, repo, pool):
    await _raises(service.add_requests(SPECIALIST_USER, 1, _add({"text": "Ковёр", "category_id": 999999})), 422)
    pool.acquire.assert_not_called()


@pytest.mark.asyncio
async def test_added_requests_are_mailed_as_a_batch(service_n, repo, categorizer, notifier):
    repo.create_request.side_effect = [REQUEST | {"id": 11}, REQUEST | {"id": 12}]
    await service_n.add_requests(
        SPECIALIST_USER, 1, _add({"text": "Бра", "category_id": 261}, {"text": "Пуф", "category_id": 260})
    )
    await asyncio.sleep(0)
    categorizer.schedule.assert_not_called()
    notifier.notify_new_requests.assert_awaited_once_with([11, 12], signal_designer=False)
    notifier.notify_new_request.assert_not_awaited()


def test_added_position_without_category_is_refused():
    with pytest.raises(ValidationError, match="Выберите категорию"):
        _add({"text": "Бра", "category_id": 261}, {"text": "Пуф"})


@pytest.mark.asyncio
async def test_unknown_position_category_is_422(service, repo, pool):
    detail = await _raises(service.update_request(SPECIALIST_USER, 11, RequestUpdate(category_id=999999)), 422)
    assert detail == "Такой категории нет в каталоге"
    repo.update_request.assert_not_awaited()
    pool.acquire.assert_not_called()


@pytest.mark.asyncio
async def test_edited_position_with_a_category_restarts_the_mailing(service_n, notifier):
    """Новая категория и открытая заново позиция — новые адресаты; захват рассылки не даст написать дважды."""
    await service_n.update_request(SPECIALIST_USER, 11, RequestUpdate(category_id=261))
    await asyncio.sleep(0)
    notifier.notify_new_request.assert_awaited_once_with(11, signal_designer=False)


@pytest.mark.asyncio
async def test_editing_request_text_only_does_not_restart_mailing(service_n, notifier):
    """Правка текста без смены категории и без повторного открытия не рассылает «Новую заявку» компаниям."""
    await service_n.update_request(SPECIALIST_USER, 11, RequestUpdate(text="Люстра в спальню"))
    await asyncio.sleep(0)
    notifier.notify_new_request.assert_not_awaited()
    assert _signals(notifier) == [((11, "request_updated"), {"to": "companies"})]



# ---------------------------------------------------------------------------
# Решения по предложениям
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_foreign_offer_is_404(service, repo):
    repo.get_offer_for_designer.return_value = None
    for call in (
        service.accept_offer, service.unaccept_offer, service.reject_offer, service.unreject_offer,
        service.offer_history,
    ):
        await _raises(call(SPECIALIST_USER, 9), 404)
    repo.get_offer_for_designer.assert_awaited_with(9, 3)
    repo.accept_offer.assert_not_awaited()
    repo.unaccept_offer.assert_not_awaited()
    repo.set_offer_status.assert_not_awaited()


@pytest.mark.asyncio
async def test_reject_and_unreject(service, repo, journal):
    await service.reject_offer(SPECIALIST_USER, 9)
    repo.set_offer_status.assert_awaited_once_with(9, "rejected")
    kwargs = journal.await_args.kwargs
    assert (kwargs["action"], kwargs["entity_id"], kwargs["company_id"], kwargs["specialist_id"]) == (
        ActivityAction.OFFER_REJECTED, 9, 2, 3,
    )
    journal.reset_mock()
    await service.unreject_offer(SPECIALIST_USER, 9)
    repo.set_offer_status.assert_awaited_with(9, "sent")
    journal.assert_not_awaited()  # возврат — не решение


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["reject_offer", "unreject_offer"])
async def test_rejecting_an_accepted_offer_is_409(service_n, repo, notifier, journal, method):
    repo.set_offer_status.return_value = False
    repo.get_offer_for_designer.return_value = {**OFFER, "status": "accepted"}
    detail = await _raises(getattr(service_n, method)(SPECIALIST_USER, 9), 409)
    assert detail == "Предложение выбрано. Сначала снимите выбор"
    await asyncio.sleep(0)
    notifier.request_changed.assert_not_awaited()
    journal.assert_not_awaited()


@pytest.mark.asyncio
async def test_rejecting_in_a_closed_project_is_409(service, repo):
    repo.set_offer_status.return_value = False
    assert await _raises(service.reject_offer(SPECIALIST_USER, 9), 409) == PROJECT_CLOSED_DETAIL


@pytest.mark.asyncio
async def test_reject_and_unreject_signal_only_designer(service_n, notifier):
    await service_n.reject_offer(SPECIALIST_USER, 9)
    await service_n.unreject_offer(SPECIALIST_USER, 9)
    await asyncio.sleep(0)
    assert _signals(notifier) == [((5, "offer_status_changed"), {"to": "designer"})] * 2
    # писем и пушей нет: сигнал в сокет и всё
    assert not any(c[0].startswith("notify") for c in notifier.method_calls)


@pytest.mark.asyncio
async def test_accept_keeps_the_project_open_and_notifies_the_company(service_n, repo, notifier, journal):
    resp = await service_n.accept_offer(SPECIALIST_USER, 9)
    await asyncio.sleep(0)
    offer_id, request_id, snapshot, read_at = repo.accept_offer.await_args.args
    assert (offer_id, request_id) == (9, 5)
    assert read_at is repo.get_offer_for_designer.return_value["updated_at"]  # выбираем то, что прочитали
    assert snapshot["company"] == {"id": 2, "name": "Свет"}
    notifier.notify_won.assert_awaited_once_with(9, grace=60)
    # Проект остаётся открытым: ни закрытия, ни архива, ни сигнала о закрытии.
    repo.close_request.assert_not_awaited()
    repo.set_project_status.assert_not_awaited()
    notifier.request_changed.assert_not_awaited()
    kwargs = journal.await_args.kwargs
    assert (kwargs["action"], kwargs["entity_type"], kwargs["entity_id"]) == (
        ActivityAction.OFFER_ACCEPTED, ActivityEntity.PROCUREMENT_OFFER, 9,
    )
    assert kwargs["company_id"] == 2 and kwargs["specialist_id"] == 3 and kwargs["metadata"] == {"request_id": 5}
    assert journal.await_count == 1  # статус проекта не менялся: записи о нём нет
    assert resp.id == 1 and resp.status == "active"


@pytest.mark.asyncio
async def test_several_offers_of_one_request_can_be_selected_and_one_revoked(service_n, repo, notifier):
    offers = {9: dict(OFFER), 10: {**OFFER, "id": 10, "company_id": 4, "company_name": "Мебель", "name": "Мебель"}}
    repo.get_offer_for_designer.side_effect = lambda offer_id, specialist_id: offers[offer_id]
    def accept(offer_id, request_id, snapshot, updated_at):
        assert offers[offer_id]["request_id"] == request_id
        offers[offer_id].update(status="accepted", accepted_at=NOW, accepted_snapshot=snapshot)
        return "accepted"

    def unaccept(offer_id):
        offers[offer_id].update(status="sent", accepted_at=None, accepted_snapshot=None)
        return True

    repo.list_offers_for_request.side_effect = lambda request_id: [
        o for o in offers.values() if o["request_id"] == request_id
    ]
    repo.accept_offer.side_effect = accept
    repo.unaccept_offer.side_effect = unaccept
    await service_n.accept_offer(SPECIALIST_USER, 9)
    resp = await service_n.accept_offer(SPECIALIST_USER, 10)
    await asyncio.sleep(0)
    assert [c.args[:2] for c in repo.accept_offer.await_args_list] == [(9, 5), (10, 5)]
    assert [c.args[2]["company"]["id"] for c in repo.accept_offer.await_args_list] == [2, 4]
    assert [c.args for c in notifier.notify_won.await_args_list] == [(9,), (10,)]
    assert all(c.kwargs == {"grace": 60} for c in notifier.notify_won.await_args_list)
    assert [o.status for o in resp.requests[0].offers] == ["accepted", "accepted"]
    assert resp.requests[0].status == "open" and resp.selected_count == 2
    after = await service_n.unaccept_offer(SPECIALIST_USER, 9)
    assert [o.status for o in after.requests[0].offers] == ["sent", "accepted"]
    assert after.selected_count == 1



@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome,status,detail",
    [
        ("closed", 409, PROJECT_CLOSED_DETAIL),
        ("rejected", 409, "Сначала верните предложение"),
        ("changed", 409, "Предложение обновилось, посмотрите его ещё раз"),
        ("already", 409, "Предложение уже выбрано"),
        ("missing", 404, "Предложение не найдено"),
    ],
)
async def test_refused_accept_notifies_and_journals_nothing(
    service_n, repo, notifier, journal, outcome, status, detail
):
    repo.accept_offer.return_value = outcome
    assert await _raises(service_n.accept_offer(SPECIALIST_USER, 9), status) == detail
    await asyncio.sleep(0)
    notifier.notify_won.assert_not_called()
    journal.assert_not_awaited()


@pytest.mark.asyncio
async def test_accept_snapshot_keeps_terms_manager_and_delivery_date(service, repo):
    repo.get_offer_for_designer.return_value = {
        **OFFER, "terms": "Доставка 3 дня", "delivery_date": date(2026, 12, 1), "reward_kind": "percent",
        "reward_value": 5,
    }
    await service.accept_offer(SPECIALIST_USER, 9)
    snapshot = repo.accept_offer.await_args.args[2]
    assert snapshot["terms"] == "Доставка 3 дня" and snapshot["delivery_date"] == "2026-12-01"
    assert (snapshot["manager_name"], snapshot["manager_phone"]) == ("Иван", "+7 111")
    assert (snapshot["reward_kind"], snapshot["reward_value"]) == ("percent", 5)
    assert datetime.fromisoformat(snapshot["accepted_at"]).tzinfo is not None


@pytest.mark.asyncio
async def test_accept_snapshot_folds_the_old_three_terms_fields(service, repo):
    repo.get_offer_for_designer.return_value = {
        **OFFER, "terms": None, "delivery_terms": "3 дня", "service_terms": "Сборка", "comment": None,
    }
    await service.accept_offer(SPECIALIST_USER, 9)
    snapshot = repo.accept_offer.await_args.args[2]
    assert "3 дня" in snapshot["terms"] and "Сборка" in snapshot["terms"]
    assert snapshot["delivery_date"] is None


@pytest.mark.asyncio
async def test_accept_builds_snapshot_with_final_prices(service, repo):
    repo.list_offer_items.return_value = [
        {"offer_id": 9, "product_id": 1, "name": "Люстра", "price_kopecks": 100_000,
         "discount_kind": "percent", "discount_value": 10, "is_live": True},
        {"offer_id": 9, "product_id": 2, "name": "Лампа", "price_kopecks": None,
         "discount_kind": None, "discount_value": None, "is_live": True},
    ]
    await service.accept_offer(SPECIALIST_USER, 9)
    first, second = repo.accept_offer.await_args.args[2]["items"]
    assert first == {
        "product_id": 1, "name": "Люстра", "price_kopecks": 100_000,
        "discount_kind": "percent", "discount_value": 10, "final_price_kopecks": 90_000,
    }
    assert second["final_price_kopecks"] is None
    assert repo.list_offer_items.await_args_list[0].args == ([9],)  # снимку весь список предложений не нужен
    assert repo.accept_offer.await_count == 1


@pytest.mark.asyncio
async def test_accept_snapshot_of_a_custom_item_does_not_depend_on_the_catalog(service, repo):
    file = {"url": "u.jpg", "thumbnail_url": "t.webp", "kind": "image", "original_name": "a.jpg", "size_bytes": 7}
    repo.list_offer_items.return_value = [
        {"offer_id": 9, "product_id": None, "name": "Стол на заказ", "custom_name": "Стол на заказ",
         "custom_description": "дуб", "custom_files": [file], "price_kopecks": 50_000, "price_from": True,
         "discount_kind": "amount", "discount_value": 5_000},
    ]
    await service.accept_offer(SPECIALIST_USER, 9)
    assert repo.accept_offer.await_args.args[2]["items"] == [
        {
            "product_id": None, "name": "Стол на заказ", "price_kopecks": 50_000,
            "discount_kind": "amount", "discount_value": 5_000, "final_price_kopecks": 45_000,
            "kind": "custom", "description": "дуб", "price_from": True, "image_url": "t.webp", "files": [file],
        }
    ]


@pytest.mark.asyncio
async def test_unaccept_signals_affected_company_and_designer(service_n, repo, notifier):
    repo.get_offer_for_designer.return_value = {**OFFER, "status": "accepted"}
    resp = await service_n.unaccept_offer(SPECIALIST_USER, 9)
    await asyncio.sleep(0)
    repo.unaccept_offer.assert_awaited_once_with(9)
    assert _signals(notifier) == [((5, "offer_status_changed"), {"to": "designer"})]
    assert not any(c[0].startswith("notify") for c in notifier.method_calls)  # без письма и пуша
    assert resp.id == 1
    notifier.signal_users.assert_called_once_with(5, "offer_unaccepted", [20])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,detail",
    [("sent", "Предложение не выбрано"), ("rejected", "Предложение не выбрано"), ("accepted", PROJECT_CLOSED_DETAIL)],
)
async def test_refused_unaccept_is_409_and_silent(service_n, repo, notifier, status, detail):
    repo.unaccept_offer.return_value = False
    repo.get_offer_for_designer.return_value = {**OFFER, "status": status}
    assert await _raises(service_n.unaccept_offer(SPECIALIST_USER, 9), 409) == detail
    await asyncio.sleep(0)
    notifier.request_changed.assert_not_awaited()


@pytest.mark.asyncio
async def test_offer_history_is_read_by_request_and_company(service, repo):
    resp = await service.offer_history(SPECIALIST_USER, 9)
    repo.list_offer_revisions.assert_awaited_once_with(5, 2)
    assert resp.offer_id == 9 and resp.revisions == []


def test_final_price():
    assert final_price(100_000, "percent", 15) == 85_000
    assert final_price(100_000, "amount", 30_000) == 70_000
    assert final_price(1_000, "amount", 5_000) == 0
    assert final_price(None, "percent", 10) is None
    assert final_price(5_000, None, None) == 5_000


@pytest.mark.asyncio
async def test_project_metrics_exclude_replaced_request_offers(service, repo):
    history = REQUEST | {"id": 12, "status": "closed", "replaced_at": NOW}
    repo.list_project_requests.return_value = [REQUEST, history]
    repo.list_offers_for_request.side_effect = lambda request_id: [
        OFFER | {"request_id": request_id, "status": "accepted", "accepted_at": NOW}
    ]
    project = await service.get_project(SPECIALIST_USER, 1)
    assert project.requests_count == project.offers_count == project.selected_count == 1
    assert project.requests[1].is_replaced and len(project.requests[1].offers) == 1


@pytest.mark.asyncio
async def test_optional_project_phone_and_source_are_persisted(service, repo):
    await service.create_project(
        SPECIALIST_USER, _create(designer_phone="  +7 555 123-45-67  ", source_text="Подберите люстру")
    )
    values = repo.create_project.await_args.args[1]
    assert values["designer_phone"] == "+7 555 123-45-67"
    assert values["source_text"] == "Подберите люстру"
    assert values["initial_requests"][0]["text"] == "Люстра в гостиную"


@pytest.mark.asyncio
async def test_message_to_a_closed_request_is_refused(service_n, repo, notifier):
    repo.request_chat_open.return_value = False
    with pytest.raises(HTTPException) as exc:
        await service_n.send_request_message(SPECIALIST_USER, 5, 2, ProcurementMessageCreate(text="Ещё актуально?"))
    assert exc.value.status_code == 409
    repo.create_thread_message.assert_not_awaited()
    notifier.signal_users.assert_not_called()


MESSAGE = {
    "id": 3, "request_id": 5, "company_id": 2, "sender_role": "designer", "text": "Новый текст",
    "quote_text": None, "quote_sender": None, "read_at": None, "created_at": NOW, "edited_at": NOW,
}


@pytest.mark.asyncio
async def test_designer_edits_own_message_and_the_company_rereads(service_n, repo, notifier):
    repo.request_chat_open.return_value = True
    repo.edit_thread_message.return_value = dict(MESSAGE)
    repo.get_company_owner_user_id.return_value = 20
    resp = await service_n.edit_request_message(SPECIALIST_USER, 5, 2, 3, ProcurementMessageEdit(text=" Новый текст "))
    repo.edit_thread_message.assert_awaited_once_with(3, 5, 2, "designer", "Новый текст")
    assert resp.edited_at == NOW
    # Правка — не новое сообщение: своя причина, плашка «Новое сообщение» её не объявит.
    notifier.signal_users.assert_called_once_with(5, "message_edited", [20])


@pytest.mark.asyncio
async def test_designer_cannot_edit_in_a_closed_request_or_someone_elses_message(service_n, repo):
    repo.request_chat_open.return_value = False
    with pytest.raises(HTTPException) as exc:
        await service_n.edit_request_message(SPECIALIST_USER, 5, 2, 3, ProcurementMessageEdit(text="x"))
    assert exc.value.status_code == 409
    repo.request_chat_open.return_value = True
    repo.edit_thread_message.return_value = None  # чужое, или из другой ветки
    with pytest.raises(HTTPException) as exc:
        await service_n.edit_request_message(SPECIALIST_USER, 5, 2, 3, ProcurementMessageEdit(text="x"))
    assert exc.value.status_code == 404
