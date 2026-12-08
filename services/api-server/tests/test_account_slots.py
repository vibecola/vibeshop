"""Запомненные аккаунты браузера (NEC-584): кука `account_slots` и переключение."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.services.account_slots import (
    MAX_SLOTS,
    AccountSlotService,
    parse_slots,
    serialize_slots,
)
from app.utils import security


def tok(n: int) -> str:
    return f"{n:02d}" + "a" * 84


def row(token: str, user_id: int, *, revoked=False, expired=False, user_type="company", **extra):
    return {
        "id": user_id * 10,
        "refresh_token_hash": security.hash_token(token),
        "user_id": user_id,
        "is_revoked": revoked,
        "expires_at": datetime.now(UTC) + (timedelta(days=-1) if expired else timedelta(days=10)),
        "username": extra.get("username", f"user{user_id}"),
        "email": extra.get("email", f"user{user_id}@example.com"),
        "user_type": user_type,
        "deleted_at": extra.get("deleted_at"),
        "company_name": extra.get("company_name", f"Компания {user_id}"),
        "company_logo": extra.get("company_logo"),
        "specialist_name": extra.get("specialist_name"),
        "specialist_avatar": extra.get("specialist_avatar"),
    }


@pytest.fixture
def repo():
    r = MagicMock()
    r.get_account_cards = AsyncMock(return_value=[])
    r.revoke = AsyncMock()
    return r


@pytest.fixture
def sessions():
    s = MagicMock()
    s.refresh = AsyncMock(return_value=("new_access", "new_refresh"))
    s.drop_access = AsyncMock()
    return s


@pytest.fixture
def svc(repo, sessions):
    return AccountSlotService(repo, sessions)


def test_parse_drops_junk_duplicates_and_overflow():
    raw = ".".join([tok(1), "not a token", tok(1), *[tok(n) for n in range(2, 10)]])
    assert parse_slots(raw) == [tok(n) for n in range(1, MAX_SLOTS + 1)]
    assert parse_slots(None) == []
    assert serialize_slots([tok(1), tok(2)]) == f"{tok(1)}.{tok(2)}"


@pytest.mark.asyncio
async def test_guest_without_cookies_gets_empty_list(svc, repo):
    cards, new_raw = await svc.list_accounts(None, None)
    assert cards == []
    assert new_raw is None


@pytest.mark.asyncio
async def test_list_puts_current_first_and_marks_dead_slots(svc, repo):
    active, alive, dead = tok(1), tok(2), tok(3)
    repo.get_account_cards.return_value = [
        row(active, 1),
        row(alive, 2, user_type="specialist", specialist_name="Анна", specialist_avatar="a.jpg"),
        row(dead, 3, expired=True),
    ]
    cards, new_raw = await svc.list_accounts(active, f"{alive}.{dead}")

    assert [(c.user_id, c.current, c.expired) for c in cards] == [
        (1, True, False),
        (2, False, False),
        (3, False, True),
    ]
    assert cards[1].name == "Анна" and cards[1].avatar == "a.jpg"
    assert new_raw is None


@pytest.mark.asyncio
async def test_account_without_username_is_named_and_relogged_by_email(svc, repo):
    """С миграции 105 логин необязателен: такую учётку называет и открывает почта."""
    from app.routers.account_slots import AccountCardResponse

    active = tok(1)
    repo.get_account_cards.return_value = [
        row(active, 1, username=None, email="owner@example.com", company_name=None),
    ]
    cards, _ = await svc.list_accounts(active, None)
    card = cards[0]
    assert card.username is None
    assert card.login == "owner@example.com"
    assert card.name == "owner@example.com"
    AccountCardResponse(**card.__dict__)


@pytest.mark.asyncio
async def test_same_person_logged_in_again_drops_and_revokes_old_slot(svc, repo):
    """Вошёл в тот же аккаунт заново: старый отложенный вход больше не нужен никому."""
    active, old = tok(1), tok(2)
    repo.get_account_cards.return_value = [row(active, 1), row(old, 1)]
    cards, new_raw = await svc.list_accounts(active, old)

    assert [c.user_id for c in cards] == [1]
    assert new_raw == ""
    repo.revoke.assert_awaited_once_with(10)


@pytest.mark.asyncio
async def test_unknown_slot_is_removed_from_cookie(svc, repo):
    active, gone = tok(1), tok(2)
    repo.get_account_cards.return_value = [row(active, 1)]
    _, new_raw = await svc.list_accounts(active, gone)
    assert new_raw == ""


@pytest.mark.asyncio
async def test_park_keeps_live_session_and_drops_its_access(svc, repo, sessions):
    active, other = tok(1), tok(2)
    repo.get_account_cards.return_value = [row(active, 1), row(other, 2)]
    raw = await svc.park_active("acc", active, other)

    assert raw == f"{active}.{other}"
    sessions.drop_access.assert_awaited_once_with("acc", active)


@pytest.mark.asyncio
async def test_park_does_not_keep_dead_session(svc, repo, sessions):
    active = tok(1)
    repo.get_account_cards.return_value = [row(active, 1, revoked=True)]
    assert await svc.park_active("acc", active, None) == ""
    sessions.drop_access.assert_not_awaited()


@pytest.mark.asyncio
async def test_park_overflow_revokes_the_oldest(svc, repo):
    active = tok(0)
    slots = [tok(n) for n in range(1, MAX_SLOTS + 1)]
    repo.get_account_cards.return_value = [row(active, 100)] + [
        row(t, n) for n, t in enumerate(slots, start=1)
    ]
    raw = await svc.park_active("acc", active, ".".join(slots))

    assert parse_slots(raw) == [active, *slots[: MAX_SLOTS - 1]]
    repo.revoke.assert_awaited_once_with(MAX_SLOTS * 10)


@pytest.mark.asyncio
async def test_switch_rotates_target_and_parks_current(svc, repo, sessions):
    active, a, b = tok(1), tok(2), tok(3)
    repo.get_account_cards.return_value = [row(active, 1), row(a, 2), row(b, 3)]
    access, refresh, raw = await svc.switch(3, "acc", active, f"{a}.{b}", None, None, MagicMock())

    assert (access, refresh) == ("new_access", "new_refresh")
    assert sessions.refresh.await_args.args[0] == b
    assert raw == f"{active}.{a}"
    sessions.drop_access.assert_awaited_once_with("acc", active)


@pytest.mark.asyncio
async def test_switch_to_expired_answers_409_and_keeps_current(svc, repo, sessions):
    """401 на POST банит IP в CrowdSec, а текущая сессия жива: отказ — 409."""
    active, a = tok(1), tok(2)
    repo.get_account_cards.return_value = [row(active, 1), row(a, 2)]
    sessions.refresh.side_effect = HTTPException(status_code=401, detail="Refresh-токен истёк")

    with pytest.raises(HTTPException) as exc:
        await svc.switch(2, "acc", active, a, None, None, MagicMock())

    assert exc.value.status_code == 409
    sessions.drop_access.assert_not_awaited()


@pytest.mark.asyncio
async def test_switch_to_unknown_account_is_404(svc, repo):
    active = tok(1)
    repo.get_account_cards.return_value = [row(active, 1)]
    with pytest.raises(HTTPException) as exc:
        await svc.switch(42, "acc", active, None, None, None, MagicMock())
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_forget_revokes_the_slot(svc, repo):
    active, a, b = tok(1), tok(2), tok(3)
    repo.get_account_cards.return_value = [row(active, 1), row(a, 2), row(b, 3)]
    raw = await svc.forget(2, active, f"{a}.{b}")

    assert raw == b
    repo.revoke.assert_awaited_once_with(20)

