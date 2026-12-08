"""SQL репозитория комплектации (NEC-614, NEC-640). Главное здесь — формула видимости:
ошибка в ней показывает компании проект, который ей видеть нельзя."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.procurement import MAX_CATEGORY_ATTEMPTS as MAX_ATTEMPTS
from app.repositories.procurement import (
    _CHANGED_SINCE_OFFER_SQL,
    _COMPANY_UNREAD_MESSAGES_SQL,
    _REQUEST_SELLERS_LATERAL_SQL,
    _SELLER_CATEGORY_CTE,
    _SELLER_PRODUCTS_SQL,
    _TAB_CONDITIONS,
    _UNREAD_FOR_COMPANY_SQL,
    REQUEST_FROM_SQL,
    REQUEST_SELLER_SQL,
    VISIBLE_TO_COMPANY_SQL,
    ProcurementRepository,
    RequestClosed,
)


@pytest.fixture
def pool():
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=None)
    pool.fetch = AsyncMock(return_value=[])
    pool.fetchval = AsyncMock(return_value=None)
    pool.execute = AsyncMock(return_value="UPDATE 1")

    conn = AsyncMock()
    conn.fetchrow = AsyncMock(return_value=None)
    conn.fetch = AsyncMock(return_value=[])
    conn.fetchval = AsyncMock(return_value=None)
    conn.execute = AsyncMock(return_value="UPDATE 1")
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock(return_value=None)
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=None)

    acquire = MagicMock()
    acquire.__aenter__ = AsyncMock(return_value=conn)
    acquire.__aexit__ = AsyncMock(return_value=None)
    pool.acquire.return_value = acquire
    return pool


STAMP = datetime(2026, 10, 30, 12, 0, 0, 123456, tzinfo=UTC)


def _conn(pool):
    return pool.acquire.return_value.__aenter__.return_value


def test_request_from_joins_the_aliases_the_formula_needs():
    for alias in ("procurement_requests r", "procurement_projects pp", "mydb.specialists sp", "mydb.users su"):
        assert alias in REQUEST_FROM_SQL


@pytest.mark.asyncio
async def test_list_for_company_new_tab_excludes_own_offers(pool):
    pool.fetch.return_value = []
    pool.fetchval.return_value = 0
    await ProcurementRepository(pool).list_requests_for_company(5, "new", None, "new", 0, 20)
    sql = pool.fetch.await_args.args[0]
    assert "NOT EXISTS" in sql and "r.status = 'open'" in sql and "last_activity_at DESC, r.id DESC" in sql
    assert "lm.created_at) AS last_activity_at" in sql


@pytest.mark.asyncio
async def test_explicit_sort_is_not_overridden_by_messages(pool):
    pool.fetch.return_value = []
    pool.fetchval.return_value = 0
    await ProcurementRepository(pool).list_requests_for_company(5, "new", None, "deadline", 0, 20)
    order = pool.fetch.await_args.args[0].rsplit("ORDER BY", 1)[1]
    assert order.lstrip().startswith("deadline ASC")


@pytest.mark.asyncio
async def test_every_company_list_and_count_goes_through_the_formula(pool):
    pool.fetchval.return_value = 0
    for tab in ("new", "mine", "won", "closed"):
        pool.fetch.reset_mock()
        pool.fetchval.reset_mock()
        await ProcurementRepository(pool).list_requests_for_company(5, tab, None, "new", 0, 20)
        assert "sp.is_verified AND sp.deleted_at IS NULL" in pool.fetch.await_args.args[0], tab
        assert "sp.is_verified AND sp.deleted_at IS NULL" in pool.fetchval.await_args.args[0], tab


@pytest.mark.asyncio
async def test_company_category_and_search_filter_apply_to_all_pages_and_total(pool):
    pool.fetch.return_value = []
    pool.fetchval.return_value = 0
    await ProcurementRepository(pool).list_requests_for_company(5, "new", "Анна", "new", 20, 20, category_id=12)

    for args in (pool.fetch.await_args.args, pool.fetchval.await_args.args):
        assert "sp.full_name ILIKE $2" in args[0]
        assert "mydb.live_category_id(r.category_id) = $3" in args[0]
        assert "sp.is_verified AND sp.deleted_at IS NULL" in args[0]
        assert args[1:4] == (5, "%Анна%", 12)


@pytest.mark.asyncio
async def test_unknown_tab_is_refused(pool):
    with pytest.raises(ValueError):
        await ProcurementRepository(pool).list_requests_for_company(5, "hack", None, "new", 0, 20)


@pytest.mark.asyncio
async def test_company_list_carries_raw_offer_status(pool):
    pool.fetch.return_value = []
    pool.fetchval.return_value = 0
    await ProcurementRepository(pool).list_requests_for_company(5, "mine", None, "new", 0, 20)
    sql = pool.fetch.await_args.args[0]
    assert "o.status AS my_offer_status" in sql and "THEN 'sent'" not in sql


@pytest.mark.asyncio
async def test_single_request_for_company_raw_status_and_formula(pool):
    await ProcurementRepository(pool).get_request_for_company(9, 5)
    sql = pool.fetchrow.await_args.args[0]
    assert "sp.is_verified AND sp.deleted_at IS NULL" in sql
    assert "o.status AS my_offer_status" in sql and "THEN 'sent'" not in sql
    # $1 — компания (её ждут формула и общие куски SQL), $2 — заявка.
    assert pool.fetchrow.await_args.args[1:] == (5, 9)
    assert "WHERE r.id = $2" in sql and "o.company_id = $1" in sql
    # То, по чему карточка решает «новое» и ставит отметку просмотра.
    for column in ("o.updated_at AS my_offer_updated_at", "AS my_viewed_at", "AS content_at"):
        assert column in sql
    assert "COALESCE(r.content_updated_at, r.created_at) AS content_at" in sql


@pytest.mark.asyncio
async def test_sort_options_map_to_fixed_order_by(pool):
    pool.fetchval.return_value = 0
    repo = ProcurementRepository(pool)
    await repo.list_requests_for_company(5, "new", None, "deadline", 0, 20)
    assert "ORDER BY deadline ASC NULLS LAST, r.created_at DESC, r.id DESC" in pool.fetch.await_args.args[0]
    await repo.list_requests_for_company(5, "new", None, "budget", 0, 20)
    assert "ORDER BY budget_kopecks DESC NULLS LAST, r.created_at DESC, r.id DESC" in pool.fetch.await_args.args[0]
    # неизвестная сортировка не попадает в SQL
    await repo.list_requests_for_company(5, "new", None, "1; DROP TABLE x", 0, 20)
    assert "DROP" not in pool.fetch.await_args.args[0]


@pytest.mark.asyncio
async def test_search_escapes_like_wildcards(pool):
    pool.fetchval.return_value = 0
    await ProcurementRepository(pool).list_requests_for_company(5, "new", "100%", "new", 0, 20)
    assert pool.fetch.await_args.args[1:] == (5, "%100\\%%", 0, 20)
    # Фильтр ищет по тексту доступной заявки.
    for sql in (pool.fetch.await_args.args[0], pool.fetchval.await_args.args[0]):
        assert "r.text ILIKE $2" in sql
        assert "pp.title" not in sql
    assert pool.fetchval.await_args.args[1:] == (5, "%100\\%%")
    await ProcurementRepository(pool).list_requests_for_company(5, "new", "a_b\\", "new", 0, 20)
    assert any(a == "%a\\_b\\\\%" for a in pool.fetch.await_args.args[1:])


def test_tabs_follow_the_offer_not_the_request_status():
    assert set(_TAB_CONDITIONS) == {"new", "mine", "won", "closed"}
    # Выбор не закрывает проект: «выбрали нас» — по статусу своего предложения, каким бы ни был проект.
    assert "mo.status = 'accepted'" in _TAB_CONDITIONS["won"] and "r.status = 'open'" in _TAB_CONDITIONS["won"]
    assert "mo.status <> 'accepted'" in _TAB_CONDITIONS["mine"]
    assert "r.status = 'open' AND NOT EXISTS" in _TAB_CONDITIONS["new"]
    assert "r.status = 'open' AND EXISTS" in _TAB_CONDITIONS["mine"]
    assert "r.status IN ('closed', 'cancelled') AND EXISTS" in _TAB_CONDITIONS["closed"]
    assert all("mo.company_id = $1" in condition for condition in _TAB_CONDITIONS.values())


@pytest.mark.asyncio
async def test_count_new_counts_visible_chats_with_unread_messages(pool):
    pool.fetchval.return_value = 3
    assert await ProcurementRepository(pool).count_new_for_company(5) == 3
    sql = pool.fetchval.await_args.args[0]
    assert VISIBLE_TO_COMPANY_SQL.format(company="$1") in sql and _COMPANY_UNREAD_MESSAGES_SQL in sql
    assert _UNREAD_FOR_COMPANY_SQL not in sql
    assert pool.fetchval.await_args.args[1:] == (5,)


@pytest.mark.asyncio
async def test_tab_counts_use_the_list_conditions_in_one_query(pool):
    pool.fetchrow.return_value = {"new": 3, "mine": 1, "won": None, "closed": 2, "unread_new": 2, "unread_chat_count": 2}
    counts = await ProcurementRepository(pool).count_tabs_for_company(5)
    assert counts == {
        "new": 3, "mine": 1, "won": 0, "closed": 2,
        "unread_chats": {"new": 2, "mine": 0, "won": 0, "closed": 0}, "unread_chat_count": 2,
    }
    sql = pool.fetchrow.await_args.args[0]
    assert sql.count("FILTER (WHERE") == 9 and "sp.is_verified" in sql
    assert pool.fetchrow.await_args.args[1:] == (5,)


@pytest.mark.asyncio
async def test_tab_counts_without_row_are_zero(pool):
    tabs = {"new": 0, "mine": 0, "won": 0, "closed": 0}
    assert await ProcurementRepository(pool).count_tabs_for_company(5) == {
        **tabs, "unread_chats": tabs, "unread_chat_count": 0,
    }


@pytest.mark.asyncio
async def test_recipients_use_the_same_formula_per_company(pool):
    await ProcurementRepository(pool).list_new_request_recipients(11)
    sql = pool.fetch.await_args.args[0]
    assert "vc.is_published AND vc.is_verified AND vcu.deleted_at IS NULL" in sql
    assert "vp.is_published AND vp.deleted_at IS NULL" in sql and "vpg.deleted_at IS NULL" in sql
    # компания берётся из строки companies, а не из параметра
    assert "c.id" in sql
    assert pool.fetch.await_args.args[1:] == (11,)


@pytest.mark.asyncio
async def test_claim_recipients_returns_only_new_companies(pool):
    conn = _conn(pool)
    conn.fetchval.return_value = 7
    conn.fetch.return_value = [{"company_id": 6}]
    assert await ProcurementRepository(pool).claim_recipients(7, [5, 6], STAMP) == [6]
    assert "COALESCE(notified_at, now())" in conn.fetchval.await_args.args[0]
    assert "ON CONFLICT DO NOTHING" in conn.fetch.await_args.args[0]
    assert conn.fetch.await_args.args[1:] == (7, [5, 6])


@pytest.mark.asyncio
async def test_claim_with_nobody_still_marks_the_request(pool):
    """Иначе catch_up ходил бы по заявке без адресатов вечно."""
    conn = _conn(pool)
    conn.fetchval.return_value = 7
    assert await ProcurementRepository(pool).claim_recipients(7, [], STAMP) == []
    conn.fetchval.assert_awaited_once()
    conn.fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_closed_request_claims_nobody(pool):
    conn = _conn(pool)
    conn.fetchval.return_value = None
    assert await ProcurementRepository(pool).claim_recipients(7, [5], STAMP) == []
    assert "status = 'open'" in conn.fetchval.await_args.args[0]
    conn.fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_request_has_offers_counts_every_status(pool):
    pool.fetchval.return_value = True
    assert await ProcurementRepository(pool).request_has_offers(7) is True
    sql = pool.fetchval.await_args.args[0]
    assert "procurement_offers" in sql and "status" not in sql


@pytest.mark.asyncio
async def test_company_reads_changed_since_offer(pool):
    repo = ProcurementRepository(pool)
    await repo.get_request_for_company(7, 5)
    assert _CHANGED_SINCE_OFFER_SQL in pool.fetchrow.await_args.args[0]
    await repo.list_requests_for_company(5, "mine", None, "new", 0, 20)
    assert _CHANGED_SINCE_OFFER_SQL in pool.fetch.await_args.args[0]
    flat = " ".join(_CHANGED_SINCE_OFFER_SQL.split())
    assert flat == "(o.id IS NOT NULL AND r.status = 'open' AND r.content_updated_at > o.updated_at)"


@pytest.mark.asyncio
async def test_accept_offer_locks_request_and_refuses_closed(pool):
    conn = _conn(pool)
    conn.fetchval.return_value = "closed"
    assert await ProcurementRepository(pool).accept_offer(3, 7, {"offer_id": 3}, STAMP) == "closed"
    # Строку заявки выбор не меняет, а только держит от закрытия: два выбора друг друга не ждут.
    assert "FOR SHARE" in conn.fetchval.await_args.args[0]
    conn.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_accept_offer_of_a_vanished_request_reads_as_closed(pool):
    conn = _conn(pool)
    conn.fetchval.return_value = None
    assert await ProcurementRepository(pool).accept_offer(3, 7, {}, STAMP) == "closed"
    conn.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_accept_offer_writes_snapshot_on_the_offer_and_leaves_the_request_open(pool):
    conn = _conn(pool)
    conn.fetchval.return_value = "open"
    assert await ProcurementRepository(pool).accept_offer(3, 7, {"название": "Диван"}, STAMP) == "accepted"
    conn.execute.assert_awaited_once()  # единственная запись — само предложение
    sql, *args = conn.execute.await_args.args
    assert "UPDATE mydb.procurement_offers" in sql and "procurement_requests" not in sql
    assert "status = 'accepted', accepted_at = now(), accepted_snapshot = $4::jsonb" in sql
    assert "WHERE id = $1 AND request_id = $2 AND status = 'sent' AND updated_at = $3" in sql
    # кодек jsonb в init_db сам сериализует: должен уйти словарь, не строка
    assert args == [3, 7, STAMP, {"название": "Диван"}]
    conn.fetchval.assert_awaited_once()


@pytest.mark.asyncio
async def test_accept_offer_twice_reports_already(pool):
    conn = _conn(pool)
    conn.fetchval.side_effect = ["open", "accepted"]
    conn.execute.return_value = "UPDATE 0"
    assert await ProcurementRepository(pool).accept_offer(3, 7, {}, STAMP) == "already"
    assert conn.execute.await_count == 1


@pytest.mark.asyncio
async def test_unaccept_returns_the_offer_only_in_an_open_project(pool):
    repo = ProcurementRepository(pool)
    assert await repo.unaccept_offer(3) is True
    sql, *args = pool.execute.await_args.args
    assert "status = 'sent', accepted_at = NULL, accepted_snapshot = NULL" in sql
    assert "WHERE id = $1 AND status = 'accepted'" in sql and "r.status = 'open'" in sql
    assert "FOR SHARE OF r" in sql
    assert "updated_at" not in sql  # снятие выбора не делает предложение «новым» для дизайнера
    assert args == [3]
    pool.execute.return_value = "UPDATE 0"
    assert await repo.unaccept_offer(3) is False


@pytest.mark.asyncio
async def test_accept_offer_refuses_foreign_offer_without_touching_request(pool):
    conn = _conn(pool)
    conn.fetchval.return_value = "open"
    conn.execute.return_value = "UPDATE 0"
    assert await ProcurementRepository(pool).accept_offer(3, 7, {}, STAMP) == "missing"
    assert "request_id = $2" in conn.execute.await_args_list[0].args[0]
    assert conn.execute.await_count == 1


@pytest.mark.asyncio
async def test_accept_offer_refuses_rejected_offer_without_touching_request(pool):
    conn = _conn(pool)
    conn.fetchval.side_effect = ["open", "rejected"]
    conn.execute.return_value = "UPDATE 0"
    assert await ProcurementRepository(pool).accept_offer(3, 7, {}, STAMP) == "rejected"
    assert "status = 'sent'" in conn.execute.await_args_list[0].args[0]
    assert conn.execute.await_count == 1


@pytest.mark.asyncio
async def test_accept_offer_refuses_offer_rewritten_after_reading(pool):
    conn = _conn(pool)
    conn.fetchval.side_effect = ["open", "sent"]
    conn.execute.return_value = "UPDATE 0"
    assert await ProcurementRepository(pool).accept_offer(3, 7, {}, STAMP) == "changed"
    update = conn.execute.await_args_list[0].args
    assert "updated_at = $3" in update[0] and update[3] is STAMP
    assert conn.execute.await_count == 1  # заявка не закрыта


@pytest.mark.asyncio
async def test_failed_category_never_overwrites_written_one(pool):
    repo = ProcurementRepository(pool)
    assert await repo.mark_request_category_failed(1, 2) is True
    sql, *args = pool.execute.await_args.args
    assert "UPDATE mydb.procurement_requests" in sql
    assert "WHERE id = $1 AND status = 'open' AND category_source = 'pending'" in sql and "'ai'" not in sql
    assert args == [1, 2]
    # Неудачная классификация не считается изменением заявки.
    assert "updated_at" not in sql
    pool.execute.return_value = "UPDATE 0"  # заявку уже обработали
    assert await repo.mark_request_category_failed(1, 2) is False


@pytest.mark.asyncio
async def test_city_exists(pool):
    assert await ProcurementRepository(pool).city_exists(5) is False
    pool.fetchval.return_value = 1
    assert await ProcurementRepository(pool).city_exists(5) is True
    assert pool.fetchval.await_args.args[1] == 5


@pytest.mark.asyncio
async def test_ai_category_lands_only_over_pending(pool):
    repo = ProcurementRepository(pool)
    pool.fetchval.return_value = 11
    assert await repo.set_request_category(11, 260, 1) is True
    sql, *args = pool.fetchval.await_args.args
    assert "category_source = 'ai'" in sql and "updated_at = now()" in sql
    assert "WHERE id = $1 AND status = 'open' AND category_source = 'pending'" in sql
    assert "RETURNING id" in sql
    assert args == [11, 260, 1]
    assert "notified_at = NULL" in sql  # категория и сброс рассылки сохраняются атомарно
    pool.fetchval.return_value = None  # успел дизайнер или параллельный проход
    assert await repo.set_request_category(11, 260, 1) is False
    pool.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_upsert_offer_reads_previous_status_then_upserts(pool):
    conn = _conn(pool)
    # 1) статус заявки, 2) предыдущий статус предложения
    conn.fetchval.side_effect = ["open", "rejected"]
    conn.fetchrow.side_effect = [
        {"id": 4, "status": "rejected", "inserted": False},
        None,
        {"id": 4, "status": "sent", "inserted": False},
    ]
    data = {
        "delivery_terms": None,
        "service_terms": None,
        "comment": None,
        "manager_name": "Анна",
        "manager_phone": "+7",
        "reward_kind": None,
        "reward_value": None,
    }
    items = [{"product_id": 1, "price_kopecks": 100, "discount_kind": None, "discount_value": None}]
    offer, prev = await ProcurementRepository(pool).upsert_offer(9, 5, data, items)
    assert prev == "rejected"
    assert offer == {"id": 4, "status": "sent", "added_items": False, "replaced_items": []}
    first = conn.fetchval.await_args_list[0].args[0]
    assert "FOR SHARE" in first
    second = conn.fetchval.await_args_list[1].args[0]
    assert "FOR UPDATE" in second
    up = conn.fetchrow.await_args_list[0].args[0]
    assert "ON CONFLICT (request_id, company_id) DO UPDATE" in up
    # Отклонённое возвращается в «sent», выбранное остаётся выбранным.
    assert "status = mydb.procurement_offers.status" in up
    assert "rejected_at = NULL" in conn.fetchrow.await_args.args[0]
    assert "(xmax = 0) AS inserted" in up
    assert "inserted" not in offer
    sqls = [c.args[0] for c in conn.execute.await_args_list]
    # Прежние товары удаляются с RETURNING, чтобы сервис мог освободить файлы.
    deleted = conn.fetch.await_args.args[0]
    assert "DELETE FROM mydb.procurement_offer_items" in deleted and "RETURNING custom_files" in deleted
    assert any("unnest" in s for s in sqls)


@pytest.mark.asyncio
async def test_upsert_offer_first_response_has_no_previous_status(pool):
    conn = _conn(pool)
    conn.fetchval.side_effect = ["open", None]
    conn.fetchrow.side_effect = [{"id": 4, "inserted": True}, None]
    _, prev = await ProcurementRepository(pool).upsert_offer(9, 5, {"manager_name": "A"}, [])
    assert prev is None


@pytest.mark.asyncio
async def test_upsert_offer_lost_first_response_race_is_not_new(pool):
    conn = _conn(pool)
    conn.fetchval.side_effect = ["open", None]  # на чтении строки ещё не было
    conn.fetchrow.side_effect = [{"id": 4, "inserted": False}, None]  # а к вставке уже была
    _, prev = await ProcurementRepository(pool).upsert_offer(9, 5, {"manager_name": "A"}, [])
    assert prev == "sent"


def _revision_sqls(conn) -> list:
    return [c.args for c in conn.execute.await_args_list if "procurement_offer_revisions" in c.args[0]]


@pytest.mark.asyncio
async def test_upsert_offer_writes_revision_only_when_something_changed(pool):
    conn = _conn(pool)
    repo = ProcurementRepository(pool)
    item = {"product_id": 1, "name": "Лампа", "price_kopecks": 100, "discount_kind": None, "discount_value": None}
    same = {"items": [{**item, "name": "Старое имя"}]}

    conn.fetchval.side_effect = ["open", "sent"]
    conn.fetchrow.side_effect = [{"id": 4, "inserted": False}, {"kind": "updated", "snapshot": same}]
    await repo.upsert_offer(9, 5, {}, [item])
    assert _revision_sqls(conn) == []  # переименование в каталоге не правка

    conn.fetchval.side_effect = ["open", "sent"]
    conn.fetchrow.side_effect = [{"id": 4, "inserted": False}, {"kind": "updated", "snapshot": same}]
    await repo.upsert_offer(9, 5, {}, [{**item, "discount_kind": "percent", "discount_value": 10}])
    written = _revision_sqls(conn)
    assert len(written) == 1
    assert written[0][1:4] == (9, 5, "updated")
    assert written[0][4]["items"][0]["final_price_kopecks"] == 90


@pytest.mark.asyncio
async def test_resend_after_withdrawal_is_always_a_revision(pool):
    conn = _conn(pool)
    item = {"product_id": 1, "price_kopecks": 100}
    conn.fetchval.side_effect = ["open", None]
    conn.fetchrow.side_effect = [
        {"id": 8, "inserted": True},
        {"kind": "withdrawn", "snapshot": {"items": [item]}},
    ]
    await ProcurementRepository(pool).upsert_offer(9, 5, {}, [item])
    assert _revision_sqls(conn)[0][3] == "sent"


@pytest.mark.asyncio
async def test_withdrawal_keeps_history_and_repeats_last_snapshot(pool):
    conn = _conn(pool)
    snapshot = {"items": [{"product_id": 1}]}
    conn.fetchval.side_effect = ["sent", "open", "sent"]
    conn.fetchrow.return_value = {"kind": "sent", "snapshot": snapshot}
    assert await ProcurementRepository(pool).delete_offer(9, 5) == "deleted"
    written = _revision_sqls(conn)
    assert written[0][1:] == (9, 5, "withdrawn", snapshot)


@pytest.mark.asyncio
async def test_revisions_are_read_oldest_first_and_filter_by_company(pool):
    await ProcurementRepository(pool).list_offer_revisions(9, 5)
    args = pool.fetch.await_args.args
    assert "ORDER BY id" in args[0] and args[1:] == (9, 5)


@pytest.mark.asyncio
async def test_upsert_offer_refuses_closed_request(pool):
    conn = _conn(pool)
    conn.fetchval.return_value = "closed"
    with pytest.raises(RequestClosed):
        await ProcurementRepository(pool).upsert_offer(9, 5, {}, [])
    conn.fetchrow.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_offer_distinguishes_outcomes(pool):
    conn = _conn(pool)
    repo = ProcurementRepository(pool)
    # своего предложения нет: статус заявки не проверяется и не выдаётся
    conn.fetchval.side_effect = [None]
    assert await repo.delete_offer(9, 5) == "missing"
    assert conn.fetchval.await_count == 1
    assert "company_id = $2" in conn.fetchval.await_args.args[0]
    conn.execute.assert_not_awaited()
    conn.fetchval.reset_mock()
    conn.fetchval.side_effect = ["sent", "closed"]
    assert await repo.delete_offer(9, 5) == "closed"
    conn.execute.assert_not_awaited()
    conn.fetchval.side_effect = ["sent", "open", "sent"]
    assert await repo.delete_offer(9, 5) == "deleted"
    assert "RETURNING status" in conn.fetchval.await_args.args[0]


@pytest.mark.asyncio
async def test_project_queries_are_scoped_to_owner_and_alive(pool):
    repo = ProcurementRepository(pool)
    await repo.get_project(3, 8)
    sql = pool.fetchrow.await_args.args[0]
    assert "pp.specialist_id = $2" in sql and "pp.deleted_at IS NULL" in sql


@pytest.mark.asyncio
async def test_update_project_builds_set_from_whitelist_only(pool):
    pool.fetchrow.return_value = {"id": 3}
    await ProcurementRepository(pool).update_project(3, 8, {"title": "Новый", "evil; DROP": 1})
    sql = pool.fetchrow.await_args.args[0]
    assert "title = $" in sql and "DROP" not in sql


@pytest.mark.asyncio
async def test_cancel_project_requests_returns_ids(pool):
    conn = _conn(pool)
    conn.fetch.return_value = [{"id": 1}, {"id": 2}]
    assert await ProcurementRepository(pool).cancel_project_requests(3, conn) == [1, 2]
    assert "status = 'cancelled'" in conn.fetch.await_args.args[0]


@pytest.mark.asyncio
async def test_company_products_checked_against_this_company(pool):
    await ProcurementRepository(pool).fetch_company_products(5, [1, 2])
    sql = pool.fetch.await_args.args[0]
    assert "pg.company_id = $1" in sql


@pytest.mark.asyncio
async def test_company_request_returns_designer_and_contact_whatever_the_status(pool):
    await ProcurementRepository(pool).get_request_for_company(9, 5)
    sql = pool.fetchrow.await_args.args[0]
    assert "sp.id AS specialist_id" in sql
    assert "COALESCE(sp.avatar_thumbnail, sp.avatar) AS designer_avatar_url" in sql
    assert "r.status <> 'open' THEN NULL" not in sql
    assert "COALESCE(pp.designer_phone, sp.phone_number) END AS designer_phone" in sql
    # телефон заказчика компании не уходит
    assert "client_phone" not in sql and "client_name" not in sql
    # название проекта и заметка о клиенте компании не уходят
    assert "pp.title" not in sql and "client_note" not in sql


@pytest.mark.asyncio
async def test_request_and_offer_status_changes_have_state_guards(pool):
    repo = ProcurementRepository(pool)
    await repo.close_request(1)
    sql = pool.execute.await_args.args[0]
    assert "status = 'closed', closed_at = now()" in sql and "WHERE id = $1 AND status = 'open'" in sql
    await repo.reopen_request(1)
    sql = pool.execute.await_args.args[0]
    # Отменённая (проект удалён) не открывается: только закрытая.
    assert "status = 'open', closed_at = NULL" in sql and "WHERE id = $1 AND status = 'closed'" in sql
    await repo.set_offer_status(1, "rejected")
    sql = pool.execute.await_args.args[0]
    assert "status <> 'accepted'" in sql and "r.status = 'open'" in sql
    assert "FOR SHARE OF r" in sql
    # отказ дизайнера не считается новым предложением
    assert "updated_at" not in sql


@pytest.mark.asyncio
async def test_status_change_reports_refusal_as_false(pool):
    pool.execute.return_value = "UPDATE 0"
    repo = ProcurementRepository(pool)
    assert await repo.close_request(1) is False
    assert await repo.reopen_request(1) is False
    assert await repo.set_offer_status(1, "rejected") is False


@pytest.mark.asyncio
async def test_designer_offer_counts_and_lookup_ignore_dead_companies(pool):
    repo = ProcurementRepository(pool)
    await repo.list_projects(8, "active", 0, 20)
    # Счётчик предложений, счётчик новых и обе сводки по заявкам (строки карточки и «N из M заявок
    # с предложениями») — все без компаний, которых больше нет.
    assert pool.fetch.await_args.args[0].count("cu.deleted_at IS NULL AND c.is_published AND c.is_verified") == 4
    await repo.get_offer_for_designer(1, 8)
    sql = pool.fetchrow.await_args.args[0]
    assert "cu.deleted_at IS NULL AND c.is_published AND c.is_verified" in sql
    assert "pp.specialist_id = $2 AND pp.deleted_at IS NULL" in sql and "r.project_id" in sql


@pytest.mark.asyncio
async def test_list_offers_for_request_filters_dead_companies(pool):
    await ProcurementRepository(pool).list_offers_for_request(4)
    sql = pool.fetch.await_args.args[0]
    assert "COALESCE(c.logo_thumbnail, c.logo) AS logo_url" in sql
    assert "cu.deleted_at IS NULL" in sql and "c.is_published AND c.is_verified" in sql
    assert pool.fetch.await_args.args[1:] == (4,)


@pytest.mark.asyncio
async def test_get_company_offer_uses_formula_and_raw_status(pool):
    await ProcurementRepository(pool).get_company_offer(9, 5)
    sql = pool.fetchrow.await_args.args[0]
    assert "sp.is_verified AND sp.deleted_at IS NULL" in sql
    assert "o.status," in sql and "THEN 'sent'" not in sql
    assert pool.fetchrow.await_args.args[1:] == (9, 5)


@pytest.mark.asyncio
async def test_list_files_ready_only_filters_pending(pool):
    repo = ProcurementRepository(pool)
    await repo.list_files(3, ready_only=True)
    assert "status = 'ready'" in pool.fetch.await_args.args[0]
    await repo.list_files(3)
    assert "status = 'ready'" not in pool.fetch.await_args.args[0]


@pytest.mark.asyncio
async def test_list_files_separates_common_files_from_request_files(pool):
    repo = ProcurementRepository(pool)
    await repo.list_files(3)
    assert "request_id IS NOT DISTINCT FROM $2" in pool.fetch.await_args.args[0]
    assert pool.fetch.await_args.args[1:] == (3, None)
    await repo.list_files(3, 9)
    assert pool.fetch.await_args.args[1:] == (3, 9)


@pytest.mark.asyncio
async def test_files_count_counts_only_ready_files_of_the_project(pool):
    pool.fetchval.return_value = 1
    pool.fetch.return_value = [{"id": 9, "files_count": 2}]
    rows, _ = await ProcurementRepository(pool).list_requests_for_company(5, "new", None, "new", 0, 20)
    assert rows[0]["files_count"] == 2
    sql = pool.fetch.await_args.args[0]
    assert "WHERE pf.project_id = r.project_id AND pf.request_id IS NULL" in sql
    # Файлов отдельной заявки больше нет: все файлы проекта общие.
    assert "pf.request_id IS NULL" in sql  # считаем общие файлы проекта


@pytest.mark.asyncio
async def test_delete_pending_file_reports_a_confirmed_row(pool):
    repo = ProcurementRepository(pool)
    pool.execute.return_value = "DELETE 1"
    assert await repo.delete_pending_file(5) is True
    assert "status = 'pending'" in pool.execute.await_args.args[0]
    pool.execute.return_value = "DELETE 0"
    assert await repo.delete_pending_file(5) is False


@pytest.mark.asyncio
async def test_attach_files_locks_project_first_and_counts_within_the_scope(pool):
    conn = _conn(pool)
    conn.fetchrow.return_value = {"n": 2, "last": 4}
    conn.fetch.return_value = [{"id": 11, "sort_order": 6}, {"id": 10, "sort_order": 5}]
    files = [
        {"url": "a", "thumbnail_url": "t", "kind": "image", "original_name": "a.jpg", "size_bytes": 0},
        {"url": "b", "thumbnail_url": None, "kind": "pdf", "original_name": "b.pdf", "size_bytes": 9},
    ]
    rows = await ProcurementRepository(pool).attach_files(3, 7, files, max_files=10)
    assert [r["id"] for r in rows] == [10, 11]
    assert "FOR NO KEY UPDATE" in conn.execute.await_args.args[0]
    count_sql, *count_args = conn.fetchrow.await_args.args
    assert "request_id IS NOT DISTINCT FROM $2" in count_sql and count_args == [3, 7]
    insert = conn.fetch.await_args.args
    assert insert[1:4] == (3, 7, 4)  # новые встают после последнего
    assert insert[4] == ["a", "b"] and insert[8] == [0, 9]


@pytest.mark.asyncio
async def test_attach_files_over_the_limit_inserts_nothing(pool):
    conn = _conn(pool)
    conn.fetchrow.return_value = {"n": 19, "last": 18}
    files = [{"url": u, "thumbnail_url": None, "kind": "image", "original_name": u, "size_bytes": 0} for u in "ab"]
    assert await ProcurementRepository(pool).attach_files(3, None, files, max_files=20) is None
    conn.fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_attach_files_joins_the_callers_transaction(pool):
    conn = AsyncMock()
    conn.fetchrow.return_value = {"n": 0, "last": -1}
    conn.fetch.return_value = []
    files = [{"url": "a", "thumbnail_url": None, "kind": "image", "original_name": "a", "size_bytes": 0}]
    await ProcurementRepository(pool).attach_files(3, 7, files, max_files=10, conn=conn)
    pool.acquire.assert_not_called()
    conn.fetch.assert_awaited_once()


@pytest.mark.asyncio
async def test_cover_ignores_request_files(pool):
    pool.fetch.return_value = []
    pool.fetchval.return_value = 0
    await ProcurementRepository(pool).list_projects(3, "active", 0, 20)
    assert "f.request_id IS NULL" in pool.fetch.await_args.args[0]


@pytest.mark.asyncio
async def test_pending_list_uses_the_shared_attempt_limit(pool):
    pool.fetch.return_value = [{"id": 11}, {"id": 12}]
    assert await ProcurementRepository(pool).list_pending_request_ids(120) == [11, 12]
    sql, *args = pool.fetch.await_args.args
    assert args == [120.0, MAX_ATTEMPTS]
    # Закрытые заявки и заявки закрытых или удалённых проектов не отправляются в разбор.
    assert "r.category_source = 'pending' AND r.closed_at IS NULL" in sql
    assert "r.status = 'open' AND pp.deleted_at IS NULL" in sql
    assert "r.category_attempts < $2" in sql


@pytest.mark.asyncio
async def test_touch_viewed_only_moves_forward_to_what_was_shown(pool):
    await ProcurementRepository(pool).touch_viewed(5, STAMP)
    assert "GREATEST(viewed_at, $2)" in pool.execute.await_args.args[0]
    assert pool.execute.await_args.args[1:] == (5, STAMP)


@pytest.mark.asyncio
async def test_lock_project_status_takes_an_update_lock(pool):
    conn = _conn(pool)
    conn.fetchval.return_value = "active"
    assert await ProcurementRepository(pool).lock_project_status(3, 8, conn) == "active"
    sql = conn.fetchval.await_args.args[0]
    assert "FOR UPDATE" in sql and "specialist_id = $2" in sql and "deleted_at IS NULL" in sql


@pytest.mark.asyncio
async def test_project_search_escapes_and_reaches_rows_and_total(pool):
    await ProcurementRepository(pool).list_projects(8, "active", 0, 20, "  100%_ ")
    rows_args = pool.fetch.await_args.args
    total_args = pool.fetchval.await_args.args
    for sql in (rows_args[0], total_args[0]):
        assert "pp.title ILIKE $3" in sql and "pp.client_name ILIKE $3" in sql
        assert "qr.project_id = pp.id AND qr.text ILIKE $3" in sql  # и по тексту заявок
    assert rows_args[1:] == (8, "active", "%100\\%\\_%", 0, 20)
    assert total_args[1:] == (8, "active", "%100\\%\\_%")


@pytest.mark.asyncio
@pytest.mark.parametrize("q", [None, "", "   "])
async def test_blank_project_search_is_no_search(pool, q):
    await ProcurementRepository(pool).list_projects(8, "active", 0, 20, q)
    assert "ILIKE" not in pool.fetch.await_args.args[0]
    assert pool.fetch.await_args.args[1:] == (8, "active", 0, 20)


@pytest.mark.asyncio
async def test_project_list_cover_is_first_ready_image(pool):
    await ProcurementRepository(pool).list_projects(8, "active", 0, 20)
    sql = pool.fetch.await_args.args[0]
    assert "COALESCE(f.thumbnail_url, f.url)" in sql and "f.kind = 'image'" in sql and "f.status = 'ready'" in sql
    assert "ORDER BY f.sort_order, f.id" in sql


@pytest.mark.asyncio
async def test_company_counts_use_the_one_formula(pool):
    pool.fetch.return_value = [{"request_id": 5, "companies_count": 3}]
    repo = ProcurementRepository(pool)
    assert await repo.count_request_companies([5, 6]) == {5: 3}
    sql = pool.fetch.await_args.args[0]
    # Условие «продаёт» стоит набором продавцов заявки, остальная формула — та же самая.
    assert _REQUEST_SELLERS_LATERAL_SQL in sql
    rest = VISIBLE_TO_COMPANY_SQL.replace(REQUEST_SELLER_SQL, "TRUE").format(company="c.id")
    assert rest in sql
    assert pool.fetch.await_args.args[1] == [5, 6]


def test_seller_set_and_pair_check_share_categories():
    """Набор продавцов и проверка одной пары обходят одно и то же дерево категорий:
    иначе «увидят N компаний» и лента компании разойдутся."""
    assert _SELLER_CATEGORY_CTE in REQUEST_SELLER_SQL
    assert _SELLER_CATEGORY_CTE in _REQUEST_SELLERS_LATERAL_SQL
    assert _SELLER_PRODUCTS_SQL in REQUEST_SELLER_SQL
    for part in ("vp.is_published", "vp.deleted_at IS NULL", "vpg.deleted_at IS NULL",
                 "mydb.live_category_id(r.category_id) IS NOT NULL"):
        assert part in _REQUEST_SELLERS_LATERAL_SQL


@pytest.mark.asyncio
async def test_no_requests_no_count_query(pool):
    assert await ProcurementRepository(pool).count_request_companies([]) == {}
    pool.fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_new_offers_counter_reads_the_list_formula(pool):
    pool.fetchval.return_value = 4
    repo = ProcurementRepository(pool)
    assert await repo.count_new_offers_for_specialist(8) == 4
    counted = pool.fetchval.await_args.args[0]
    await repo.list_projects(8, "active", 0, 20)
    listed = pool.fetch.await_args.args[0]
    for part in ("r.status = 'open'", "o.status = 'sent'", "COALESCE(r.viewed_at"):
        assert part in counted and part in listed
    assert "pp.status = 'active'" in counted and "pp.deleted_at IS NULL" in counted


@pytest.mark.asyncio
async def test_category_sellers_repeat_the_formula_conditions(pool):
    await ProcurementRepository(pool).list_category_sellers()
    sql = pool.fetch.await_args.args[0]
    for part in ("p.is_published", "p.deleted_at IS NULL", "pg.deleted_at IS NULL", "c.is_published",
                 "c.is_verified", "u.deleted_at IS NULL"):
        assert part in sql


@pytest.mark.asyncio
async def test_upsert_offer_writes_terms_and_date(pool):
    from datetime import date

    conn = _conn(pool)
    conn.fetchval.side_effect = ["open", None]
    conn.fetchrow.side_effect = [{"id": 4, "status": "sent", "inserted": True}, None]
    data = {"manager_name": "A", "manager_phone": "1", "terms": "Т", "delivery_date": date(2026, 12, 1)}
    await ProcurementRepository(pool).upsert_offer(9, 5, data, [])
    call = conn.fetchrow.await_args_list[0]
    assert "terms" in call.args[0] and "delivery_date" in call.args[0]
    assert call.args[-2:] == ("Т", date(2026, 12, 1))


# ---------------------------------------------------------------------------
# Повторная отправка после отказа дизайнера: только с изменениями
# ---------------------------------------------------------------------------

_REJECTED_ITEM = {"product_id": 1, "name": "Лампа", "price_kopecks": 100, "discount_kind": None, "discount_value": None}
_REJECTED_DATA = {"manager_name": "Анна", "manager_phone": "+7", "terms": "Доставка"}


@pytest.mark.asyncio
async def test_changed_offer_over_rejection_goes_through(pool):
    from app.utils.procurement_revisions import build_snapshot

    conn = _conn(pool)
    refused = build_snapshot(_REJECTED_DATA, [_REJECTED_ITEM])
    conn.fetchval.side_effect = ["open", "rejected"]
    conn.fetchrow.side_effect = [
        {"id": 4, "status": "rejected", "inserted": False},
        {"kind": "sent", "snapshot": refused},
        {"id": 4, "status": "sent", "inserted": False},
    ]
    _, prev = await ProcurementRepository(pool).upsert_offer(
        9, 5, {**_REJECTED_DATA, "terms": "Доставка бесплатно"}, [_REJECTED_ITEM]
    )
    assert prev == "rejected"
    assert _revision_sqls(conn)[0][3] == "updated"


@pytest.mark.asyncio
async def test_withdrawing_rejected_offer_remembers_the_rejection(pool):
    conn = _conn(pool)
    snapshot = {"items": [{"product_id": 1}]}
    # Прочитали «sent», а отказ успел до удаления: DELETE вернул «rejected», отказ записан.
    conn.fetchval.side_effect = ["sent", "open", "rejected"]
    conn.fetchrow.return_value = {"kind": "sent", "snapshot": snapshot}
    assert await ProcurementRepository(pool).delete_offer(9, 5) == "deleted"
    assert _revision_sqls(conn)[0][4] == {**snapshot, "rejected": True}


@pytest.mark.asyncio
async def test_resending_after_plain_withdrawal_is_allowed(pool):
    from app.utils.procurement_revisions import build_snapshot

    conn = _conn(pool)
    withdrawn = build_snapshot(_REJECTED_DATA, [_REJECTED_ITEM])  # отозвано без отказа
    conn.fetchval.side_effect = ["open", None]
    conn.fetchrow.side_effect = [
        {"id": 4, "status": "sent", "inserted": True},
        {"kind": "withdrawn", "snapshot": withdrawn},
    ]
    _, prev = await ProcurementRepository(pool).upsert_offer(9, 5, _REJECTED_DATA, [_REJECTED_ITEM])
    assert prev is None


@pytest.mark.asyncio
async def test_email_results_written_in_one_statement(pool):
    await ProcurementRepository(pool).record_email_results(
        7, [(5, "sent", None, "<m@x>"), (6, "failed", "ConnectionError: relay down", None)]
    )
    sql, *args = pool.execute.await_args.args
    assert "mydb.procurement_request_notified" in sql and "n.request_id = $1" in sql
    assert args == [7, [5, 6], ["sent", "failed"], [None, "ConnectionError: relay down"], ["<m@x>", None]]


@pytest.mark.asyncio
async def test_bounce_marks_mailing_row_by_message_id(pool):
    pool.execute.return_value = "UPDATE 1"
    assert await ProcurementRepository(pool).mark_email_bounced("<m@x>", "такого почтового ящика нет") == 1
    sql, *args = pool.execute.await_args.args
    assert "email_status = 'bounced'" in sql and "WHERE email_message_id = $1" in sql
    assert args == ["<m@x>", "такого почтового ящика нет"]


@pytest.mark.asyncio
async def test_email_results_empty_list_touches_nothing(pool):
    await ProcurementRepository(pool).record_email_results(7, [])
    pool.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_first_view_source_written_only_on_insert(pool):
    """Откуда пришли — про первое открытие: повторный заход из кабинета его не перезаписывает."""
    seen = datetime(2026, 11, 1, tzinfo=UTC)
    await ProcurementRepository(pool).mark_viewed_by_company(7, 5, seen, "email")
    sql, *args = pool.fetchrow.await_args.args
    assert args == [7, 5, seen, "email"]
    insert, update = sql.split("ON CONFLICT", 1)
    assert "first_source" in insert and "first_viewed_at" in insert
    assert "first_source" not in update and "first_viewed_at" not in update


# ---------------------------------------------------------------------------
# Позиции проекта (NEC-640)
# ---------------------------------------------------------------------------

_NEW_POSITIONS = [
    {"text": "Люстра", "category_id": 260, "category_source": "designer"},
    {"text": "Кресло", "category_id": None, "category_source": "pending"},
    {"text": "Бра", "category_id": 261},  # источник не назван: позиция уходит нейросети
]


@pytest.mark.asyncio
async def test_request_views_are_counted_per_company(pool):
    pool.fetchval.return_value = 3
    assert await ProcurementRepository(pool).count_request_views(7) == 3
    assert "procurement_request_views WHERE request_id = $1" in pool.fetchval.await_args.args[0]


# ---------------------------------------------------------------------------
# Создание, дополнение и выбор предложения
# ---------------------------------------------------------------------------

_LAMP = {"product_id": 1, "name": "Лампа", "price_kopecks": 100, "discount_kind": None, "discount_value": None}
_SOFA = {"product_id": 2, "name": "Диван", "price_kopecks": 900, "discount_kind": None, "discount_value": None}
_TABLE = {"product_id": None, "name": "Стол на заказ", "custom_name": "Стол на заказ", "price_kopecks": 500}


async def _upsert_over(pool, prev_status, last_items, new_items, last_kind="sent"):
    from app.utils.procurement_revisions import build_snapshot

    conn = _conn(pool)
    conn.fetchval.side_effect = ["open", prev_status]
    last = {"kind": last_kind, "snapshot": build_snapshot({}, last_items)} if last_items is not None else None
    conn.fetchrow.side_effect = [{"id": 4, "status": prev_status or "sent", "inserted": prev_status is None}, last]
    return await ProcurementRepository(pool).upsert_offer(9, 5, {}, new_items)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "last_items,new_items,added",
    [
        ([_LAMP], [_LAMP, _SOFA], True),  # дописали товар каталога
        ([_LAMP], [_LAMP, _TABLE], True),  # дописали свою позицию
        ([_LAMP, _SOFA], [_SOFA, _TABLE], True),  # один убрали, другой добавили
        ([_LAMP, _SOFA], [_LAMP], False),  # только убрали
        ([_LAMP], [{**_LAMP, "discount_kind": "percent", "discount_value": 10}], False),  # только цена
        ([_LAMP, _SOFA], [_SOFA, _LAMP], False),  # перестановка — не правка вовсе
        ([_TABLE], [{**_TABLE, "name": "  стол НА заказ ", "custom_name": "стол НА заказ"}], False),  # тот же ключ
    ],
)
async def test_added_items_means_new_goods_since_the_last_version(pool, last_items, new_items, added):
    offer, prev = await _upsert_over(pool, "sent", last_items, new_items)
    assert offer["added_items"] is added and prev == "sent"


@pytest.mark.asyncio
async def test_first_answer_and_resend_after_withdrawal_are_not_extensions(pool):
    """Дополнение — правка живого ответа; первый ответ и ответ после снятия уведомляют как новое предложение."""
    offer, prev = await _upsert_over(pool, None, None, [_LAMP, _SOFA])
    assert (offer["added_items"], prev) == (False, None)
    offer, prev = await _upsert_over(pool, None, [_LAMP], [_LAMP, _SOFA], last_kind="withdrawn")
    assert (offer["added_items"], prev) == (False, None)


@pytest.mark.asyncio
async def test_extending_an_accepted_offer_reports_its_previous_status(pool):
    offer, prev = await _upsert_over(pool, "accepted", [_LAMP], [_LAMP, _SOFA])
    assert (offer["added_items"], prev, offer["status"]) == (True, "accepted", "accepted")


@pytest.mark.asyncio
async def test_accepted_offer_cannot_be_withdrawn(pool):
    conn = _conn(pool)
    # своё предложение есть, заявка открыта, а DELETE никого не вернул: предложение выбрано
    conn.fetchval.side_effect = ["accepted", "open", None]
    conn.fetchrow.return_value = {"kind": "sent", "snapshot": {"items": []}}
    assert await ProcurementRepository(pool).delete_offer(9, 5) == "accepted"
    delete = conn.fetchval.await_args.args[0]
    assert "DELETE FROM mydb.procurement_offers" in delete and "status <> 'accepted'" in delete
    assert not _revision_sqls(conn)  # история не получает «снято»: ничего не снималось
    conn.fetchrow.assert_not_awaited()


def test_category_access_is_evaluated_for_each_request_including_past_respondents():
    sql = VISIBLE_TO_COMPANY_SQL.format(company="$1")
    assert "r.replaced_at IS NULL" in sql and "pp.deleted_at IS NULL" in sql
    assert "AND " + REQUEST_SELLER_SQL.format(company="$1") in sql
    assert "mydb.live_category_id(r.category_id)" in sql
    assert "vpg.company_id = $1" in sql
    assert "vo.request_id = r.id AND vo.company_id = $1" in sql
    assert "vc.is_nationwide" in sql and "mydb.city_company vcc" in sql and "vcc.city_id = pp.city_id" in sql
    assert "procurement_positions" not in sql and "pp.title" not in sql


@pytest.mark.asyncio
async def test_company_request_projection_scopes_phone_to_its_accepted_offer(pool):
    await ProcurementRepository(pool).get_request_for_company(9, 5)
    sql = pool.fetchrow.await_args.args[0]
    assert "CASE WHEN o.status = 'accepted'" in sql
    assert "o.request_id = r.id AND o.company_id = $1" in sql
    assert not any(secret in sql for secret in ("pp.title", "client_note", "client_phone"))


@pytest.mark.asyncio
async def test_message_edit_is_scoped_to_the_author_and_keeps_the_first_version(pool):
    await ProcurementRepository(pool).edit_thread_message(3, 5, 2, "designer", "Новый текст")
    sql, *args = pool.fetchrow.await_args.args
    assert args == [3, 5, 2, "designer", "Новый текст"]
    assert "WHERE id = $1 AND request_id = $2 AND company_id = $3 AND sender_role = $4" in sql
    assert "COALESCE(original_text, text)" in sql
