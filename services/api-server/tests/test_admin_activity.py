"""Чтение журнала действий: курсор, фильтры, подписи, доступ.

Главное, что тут проверяется, — keyset-пагинация и то, что имена подставляются
одним батчем на страницу. Второе не косметика: запрос на строку превратил бы
страницу в полсотни запросов, а удалённый объект лишился бы подписи.
"""
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.routers.admin_activity import get_activity_log_service
from app.services.activity_log import ActivityLogService, decode_cursor, encode_cursor
from app.utils.admin_auth import require_admin

ADMIN = {"id": 7, "user_type": "admin"}


def event_row(**overrides):
    row = {
        "id": 100,
        "created_at": datetime(2026, 9, 12, 10, 30, tzinfo=UTC),
        "actor_user_id": 7,
        "actor_kind": "admin",
        "actor_label": None,
        "company_id": 62,
        "specialist_id": None,
        "action": "unverified",
        "entity_type": "company",
        "entity_id": 62,
        "source": "admin",
        "metadata": {"changes": {"is_verified": [True, False]}},
        "ip": "203.0.113.9",
        "user_agent": "pytest",
    }
    row.update(overrides)
    return row


def make_service(rows, *, titles=None):
    service = ActivityLogService(MagicMock())
    service.repo.list_events = AsyncMock(return_value=rows)
    service.repo.resolve_actor_names = AsyncMock(return_value={7: "admin@example.com"})
    service.repo.resolve_owner_names = AsyncMock(return_value=({62: "Лайттех"}, {31: "Анна"}))
    service.repo.resolve_entity_titles = AsyncMock(return_value=titles or {})
    return service


# --- Курсор ---


def test_cursor_round_trip():
    created_at = datetime(2026, 9, 12, 10, 30, 1, 250000, tzinfo=UTC)
    cursor = encode_cursor(created_at, 4242)
    assert decode_cursor(cursor) == (created_at, 4242)


def test_broken_cursor_opens_the_first_page_instead_of_failing():
    """Сломанная ссылка должна показать первую страницу, а не 500."""
    assert decode_cursor("не-курсор") is None
    assert decode_cursor("") is None


@pytest.mark.asyncio
async def test_next_cursor_appears_only_when_there_is_another_page():
    rows = [event_row(id=i) for i in (103, 102, 101)]
    service = make_service(rows)

    # limit=2 → репозиторий просят о трёх, третья строка и есть признак «ещё есть»
    page = await service.list_events(limit=2)

    assert service.repo.list_events.await_args.kwargs["limit"] == 3
    assert [item.id for item in page.items] == [103, 102]
    assert decode_cursor(page.next_cursor) == (rows[1]["created_at"], 102)


@pytest.mark.asyncio
async def test_last_page_has_no_cursor():
    service = make_service([event_row(id=101)])
    page = await service.list_events(limit=50)
    assert page.next_cursor is None


# --- Сборка ответа ---


@pytest.mark.asyncio
async def test_event_carries_russian_titles_and_resolved_names():
    service = make_service(
        [event_row()], titles={("company", 62): "Лайттех"}
    )
    page = await service.list_events(limit=50)
    item = page.items[0]

    assert item.action_title == "Снята проверка"
    assert item.entity.type_title == "Компания"
    assert item.entity.title == "Лайттех"
    assert item.actor.name == "admin@example.com"
    assert item.company.name == "Лайттех"
    assert item.metadata["changes"] == {"is_verified": [True, False]}


@pytest.mark.asyncio
async def test_unknown_action_is_shown_as_is():
    """Увидеть в ленте «updatedd» полезнее, чем прочерк на месте события."""
    service = make_service([event_row(action="updatedd")])
    page = await service.list_events(limit=50)
    assert page.items[0].action_title == "updatedd"


@pytest.mark.asyncio
async def test_names_are_resolved_in_one_batch_per_page():
    rows = [event_row(id=i, entity_id=100 + i) for i in range(1, 11)]
    service = make_service(rows)
    await service.list_events(limit=50)

    assert service.repo.resolve_actor_names.await_count == 1
    assert service.repo.resolve_owner_names.await_count == 1
    assert service.repo.resolve_entity_titles.await_count == 1
    # Типы собираются в один словарь, id — без повторов
    refs = service.repo.resolve_entity_titles.await_args.args[0]
    assert sorted(refs["company"]) == [101 + i for i in range(10)]


@pytest.mark.asyncio
async def test_metadata_survives_jsonb_arriving_as_text():
    """asyncpg отдаёт jsonb строкой, если кодек не зарегистрирован."""
    service = make_service([event_row(metadata='{"fields": ["price"]}')])
    page = await service.list_events(limit=50)
    assert page.items[0].metadata == {"fields": ["price"]}


# --- Ретеншен ---


@pytest.mark.asyncio
async def test_retention_deletes_in_batches_until_a_short_one():
    """Пачками, а не одним DELETE: один запрос держал бы блокировку на большой
    таблице. Неполная пачка — признак, что старых строк больше нет."""
    from app.repositories.activity_log import ActivityLogRepository

    pool = MagicMock()
    pool.execute = AsyncMock(side_effect=["DELETE 10000", "DELETE 10000", "DELETE 37"])
    removed = await ActivityLogRepository(pool).delete_older_than(730)

    assert removed == 20037
    assert pool.execute.await_count == 3


@pytest.mark.asyncio
async def test_retention_stops_immediately_when_nothing_is_old():
    from app.repositories.activity_log import ActivityLogRepository

    pool = MagicMock()
    pool.execute = AsyncMock(return_value="DELETE 0")
    assert await ActivityLogRepository(pool).delete_older_than(730) == 0
    assert pool.execute.await_count == 1


# --- Доступ ---


@pytest.mark.asyncio
async def test_activity_requires_admin():
    # Сервис подменён, чтобы отказ пришёл именно от проверки прав, а не от
    # отсутствующего пула: без lifespan его в app.state нет.
    app.dependency_overrides[get_activity_log_service] = lambda: make_service([])
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/admin/activity")
    finally:
        app.dependency_overrides.pop(get_activity_log_service, None)
    assert response.status_code in (401, 403)


@pytest.mark.asyncio
async def test_admin_sees_the_feed_with_filters_passed_through():
    service = make_service([event_row()])
    app.dependency_overrides[require_admin] = lambda: ADMIN
    app.dependency_overrides[get_activity_log_service] = lambda: service
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get(
                "/api/admin/activity",
                params={"company_id": 62, "action": "unverified", "limit": 10},
            )
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_activity_log_service, None)

    assert response.status_code == 200
    body = response.json()
    assert body["items"][0]["action_title"] == "Снята проверка"
    kwargs = service.repo.list_events.await_args.kwargs
    assert kwargs["company_id"] == 62
    # Действие приходит списком: ручка принимает и несколько через запятую.
    assert kwargs["action"] == ["unverified"]
