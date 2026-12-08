"""Экран журнала: поиск «кого смотреть», несколько действий сразу, сводка.

Поиск идёт по Postgres, а не по Typesense: в индексе нет администраторов и
удалённых профилей, а журнал про них спрашивают чаще всего.
"""
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models.activity import ACTION_GROUP_ORDER, ACTION_GROUPS, ActivityAction
from app.repositories.activity_log import ActivityLogRepository, escape_like
from app.routers.admin_activity import get_activity_log_service
from app.services.activity_log import ActivityLogService
from app.utils.admin_auth import require_admin

ADMIN = {"id": 7, "user_type": "admin"}
LAST = datetime(2026, 9, 16, 11, 2, tzinfo=UTC)


def _pool():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])
    pool.fetchrow = AsyncMock(return_value={"total": 0, "last_event_at": None})
    return pool


# --- Словарь групп ------------------------------------------------------------


def test_every_action_belongs_to_a_known_group():
    """Новое действие без группы пропало бы из фильтра: список собирается по
    группам, и строке без группы на экране негде стоять."""
    assert set(ACTION_GROUPS) == {str(a) for a in ActivityAction}
    assert set(ACTION_GROUPS.values()) <= set(ACTION_GROUP_ORDER)


# --- Репозиторий --------------------------------------------------------------


def test_like_pattern_is_escaped():
    assert escape_like("100%_a\\b") == "100\\%\\_a\\\\b"


@pytest.mark.asyncio
async def test_several_actions_filter_with_any():
    pool = _pool()

    await ActivityLogRepository(pool).list_events(action=["created", "updated"], limit=5)

    sql, *args = pool.fetch.await_args.args
    assert "action = ANY($1::text[])" in sql
    assert args[0] == ["created", "updated"]


@pytest.mark.asyncio
async def test_single_action_string_still_works():
    pool = _pool()

    await ActivityLogRepository(pool).list_events(action="updated", limit=5)

    sql, *args = pool.fetch.await_args.args
    assert "action = ANY($1::text[])" in sql
    assert args[0] == ["updated"]


@pytest.mark.asyncio
async def test_search_looks_in_three_tables_with_an_escaped_pattern():
    pool = _pool()

    await ActivityLogRepository(pool).search_subjects("пане_ли", limit=5)

    sqls = [call.args[0] for call in pool.fetch.await_args_list]
    assert any("FROM mydb.companies" in sql for sql in sqls)
    assert any("FROM mydb.specialists" in sql for sql in sqls)
    admins = next(sql for sql in sqls if "FROM mydb.users" in sql)
    assert "user_type::text = 'admin'" in admins
    patterns = {call.args[1] for call in pool.fetch.await_args_list}
    assert patterns == {"%пане\\_ли%"}


@pytest.mark.asyncio
async def test_action_counts_ignore_the_action_filter():
    """Иначе, отметив одно действие, человек увидел бы нули у всех остальных и
    не смог бы понять, что ещё есть в этом отборе."""
    pool = _pool()
    repo = ActivityLogRepository(pool)

    await repo.summary(company_id=62, action=["updated"], date_from=LAST)

    action_sql, *action_args = next(
        call.args for call in pool.fetch.await_args_list if "GROUP BY action" in call.args[0]
    )
    assert "ANY(" not in action_sql
    assert action_args == [62, LAST]
    total_sql, *total_args = pool.fetchrow.await_args.args
    assert "ANY(" in total_sql
    assert total_args == [62, ["updated"], LAST]


# --- Сервис -------------------------------------------------------------------


def _subject_rows():
    return {
        "companies": [
            {"id": 62, "name": "Панели123", "deleted": False, "events_30d": 148, "last_event_at": LAST},
        ],
        "specialists": [],
        "admins": [
            {"id": 7, "name": "paneli-support@erablaga.ru", "deleted": False,
             "events_30d": 0, "last_event_at": None},
        ],
    }


@pytest.mark.asyncio
async def test_search_groups_results_by_kind():
    service = ActivityLogService(MagicMock())
    service.repo.search_subjects = AsyncMock(return_value=_subject_rows())

    result = await service.search_subjects("панели")

    assert [s.id for s in result.companies] == [62]
    assert result.companies[0].kind == "company"
    assert result.companies[0].events_30d == 148
    assert result.specialists == []
    assert result.admins[0].kind == "admin"
    assert result.admins[0].last_event_at is None


@pytest.mark.asyncio
async def test_summary_titles_groups_and_keeps_selected_empty_actions():
    service = ActivityLogService(MagicMock())
    service.repo.summary = AsyncMock(return_value={
        "total": 3,
        "last_event_at": LAST,
        "actions": [{"action": "updated", "n": 2}, {"action": "created", "n": 1}],
        "actors": [
            {"actor_user_id": None, "actor_kind": "service", "actor_label": "catalog-importer",
             "events": 2, "last_event_at": LAST, "name": None},
        ],
        "entities": [{"entity_type": "product", "n": 3}],
    })
    service.repo.resolve_owner_names = AsyncMock(return_value=({62: "Панели123"}, {}))

    summary = await service.summary(company_id=62, action=["updated", "deleted"])

    actions = {a.action: a for a in summary.actions}
    assert actions["updated"].title == "Изменено"
    assert actions["updated"].group == "Объект"
    assert actions["updated"].count == 2
    # Отмеченное, но пустое действие остаётся в списке — иначе его галочку не снять.
    assert actions["deleted"].count == 0
    # Порядок как в словаре действий, а не по числу: список не должен прыгать.
    assert [a.action for a in summary.actions] == ["created", "updated", "deleted"]
    assert summary.entities[0].title == "Товар"
    assert summary.actors[0].actor.label == "catalog-importer"
    assert summary.owner.kind == "company"
    assert summary.owner.name == "Панели123"


@pytest.mark.asyncio
async def test_summary_names_the_admin_when_filtered_by_author():
    service = ActivityLogService(MagicMock())
    service.repo.summary = AsyncMock(return_value={
        "total": 0, "last_event_at": None, "actions": [], "actors": [], "entities": [],
    })
    service.repo.resolve_actor_names = AsyncMock(return_value={7: "admin@example.com"})

    summary = await service.summary(actor_user_id=7)

    assert summary.owner.kind == "actor"
    assert summary.owner.name == "admin@example.com"


# --- Ручки --------------------------------------------------------------------


@pytest.fixture
def client_with(request):
    service = request.param
    app.dependency_overrides[get_activity_log_service] = lambda: service
    app.dependency_overrides[require_admin] = lambda: ADMIN
    yield service
    app.dependency_overrides.clear()


def _service():
    service = MagicMock()
    service.list_events = AsyncMock(return_value={"items": [], "next_cursor": None})
    service.search_subjects = AsyncMock(
        return_value={"companies": [], "specialists": [], "admins": []}
    )
    service.summary = AsyncMock(return_value={
        "total": 0, "last_event_at": None, "actions": [], "actors": [], "entities": [],
        "owner": None,
    })
    return service


@pytest.mark.asyncio
@pytest.mark.parametrize("client_with", [_service()], indirect=True)
async def test_feed_route_splits_the_action_list(client_with):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        resp = await client.get("/api/admin/activity?action=created,updated,")

    assert resp.status_code == 200
    assert client_with.list_events.await_args.kwargs["action"] == ["created", "updated"]


@pytest.mark.asyncio
@pytest.mark.parametrize("client_with", [_service()], indirect=True)
async def test_subjects_route(client_with):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        resp = await client.get("/api/admin/activity/subjects?q=панели")

    assert resp.status_code == 200
    client_with.search_subjects.assert_awaited_once_with("панели")


@pytest.mark.asyncio
@pytest.mark.parametrize("client_with", [_service()], indirect=True)
async def test_subjects_route_needs_two_letters(client_with):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        resp = await client.get("/api/admin/activity/subjects?q=п")

    assert resp.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("client_with", [_service()], indirect=True)
async def test_summary_route_takes_the_feed_filters(client_with):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        resp = await client.get(
            "/api/admin/activity/summary?company_id=62&action=updated&job_id=abc"
        )

    assert resp.status_code == 200
    kwargs = client_with.summary.await_args.kwargs
    assert kwargs["company_id"] == 62
    assert kwargs["action"] == ["updated"]
    assert kwargs["job_id"] == "abc"
