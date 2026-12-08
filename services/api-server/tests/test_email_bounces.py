"""Отказы доставки: Message-ID при отправке, разбор ящика, плашка в кабинете."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.clients import smtp
from app.database import get_db_pool
from app.main import app
from app.repositories.email_bounces import EmailBouncesRepository
from app.services import email_bounces
from app.utils import security
from app.utils.dsn import Bounce
from tests.test_dsn import MADDY_DSN

BOUNCED_AT = datetime(2026, 11, 13, 10, 0, tzinfo=UTC)
USER = {"id": 7, "username": "shop", "user_type": "company", "email": "shop@example.ru"}


# --- Отправка ----------------------------------------------------------------


def test_every_message_carries_our_message_id_and_date():
    """Без своего Message-ID отказ не связать с письмом: maddy поставил бы свой, нам неизвестный."""
    message = smtp._build_message(to="a@b.ru", subject="s", html="<p>x</p>")
    assert message["Message-ID"].endswith("@erablaga.ru>")
    assert message["Date"]
    assert smtp._build_message(to="a@b.ru", subject="s", html="x")["Message-ID"] != message["Message-ID"]


@pytest.mark.asyncio
async def test_send_email_returns_message_id(monkeypatch):
    monkeypatch.setattr(smtp.settings, "SMTP_HOST", "maddy")
    sent = AsyncMock()
    with patch.object(smtp.aiosmtplib, "send", sent):
        message_id = await smtp.send_email(to="a@b.ru", subject="s", html="x")
    assert message_id == sent.await_args.args[0]["Message-ID"]


# --- Разбор ящика ------------------------------------------------------------


class _Mailbox:
    def __init__(self, messages):
        self.messages = messages
        self.seen: list[bytes] = []

    async def fetch_unseen(self, limit):
        return self.messages[:limit]

    async def mark_seen(self, uids):
        self.seen.extend(uids)


@pytest.fixture
def repos():
    bounces = MagicMock(insert=AsyncMock(side_effect=lambda items: [b.source_key for b in items]))
    procurement = MagicMock(mark_email_bounced=AsyncMock(return_value=1))
    with (
        patch.object(email_bounces, "EmailBouncesRepository", return_value=bounces),
        patch.object(email_bounces, "ProcurementRepository", return_value=procurement),
    ):
        yield bounces, procurement


@pytest.mark.asyncio
async def test_poll_records_bounce_marks_mailing_and_then_the_letters(repos):
    bounces, procurement = repos
    mailbox = _Mailbox([(b"1", MADDY_DSN), (b"2", b"Subject: hi\r\n\r\nnot a dsn")])
    assert await email_bounces.poll_once(MagicMock(), mailbox) == 1
    [bounce] = bounces.insert.await_args.args[0]
    assert bounce.recipient == "shop@example.ru"
    procurement.mark_email_bounced.assert_awaited_once()
    message_id, reason = procurement.mark_email_bounced.await_args.args
    assert message_id == "<178.42.1@erablaga.ru>"
    assert reason.startswith("такого почтового ящика нет: 550 5.0.0")
    # Не-отказ тоже помечен: иначе он читался бы на каждом проходе.
    assert mailbox.seen == [b"1", b"2"]


@pytest.mark.asyncio
async def test_already_recorded_bounce_still_marks_mailing(repos):
    """Отказ уже в базе, но письмо непрочитано — прошлый проход упал на пометке рассылки.

    Пометку надо повторить: иначе строка рассылки так и останется `sent`.
    """
    bounces, procurement = repos
    bounces.insert.side_effect = None
    bounces.insert.return_value = []
    mailbox = _Mailbox([(b"1", MADDY_DSN)])
    assert await email_bounces.poll_once(MagicMock(), mailbox) == 0
    procurement.mark_email_bounced.assert_awaited_once()
    assert mailbox.seen == [b"1"]


@pytest.mark.asyncio
async def test_database_failure_leaves_letters_unread(repos):
    """Упала база — письмо остаётся непрочитанным, следующий проход возьмёт его снова."""
    bounces, _ = repos
    bounces.insert.side_effect = RuntimeError("db")
    mailbox = _Mailbox([(b"1", MADDY_DSN)])
    with pytest.raises(RuntimeError):
        await email_bounces.poll_once(MagicMock(), mailbox)
    assert mailbox.seen == []


@pytest.mark.asyncio
async def test_empty_mailbox_is_a_noop(repos):
    bounces, _ = repos
    mailbox = _Mailbox([])
    assert await email_bounces.poll_once(MagicMock(), mailbox) == 0
    bounces.insert.assert_not_awaited()


# --- Репозиторий -------------------------------------------------------------


@pytest.mark.asyncio
async def test_insert_skips_duplicates_by_source_key():
    pool = MagicMock(fetch=AsyncMock(return_value=[{"source_key": "k:a@b"}]))
    bounce = Bounce("k:a@b", "a@b", "<m@x>", "5.1.1", "550", True, BOUNCED_AT)
    assert await EmailBouncesRepository(pool).insert([bounce]) == ["k:a@b"]
    sql, *args = pool.fetch.await_args.args
    assert "ON CONFLICT (source_key) DO NOTHING" in sql
    assert "COALESCE(t, now())" in sql  # без даты в отказе — время разбора
    assert args[0] == ["k:a@b"] and args[5] == [True] and args[6] == [BOUNCED_AT]


@pytest.mark.asyncio
async def test_user_problem_is_current_address_permanent_fresh_and_after_dismissal():
    pool = MagicMock(fetchrow=AsyncMock(return_value=None))
    await EmailBouncesRepository(pool).problem_for_user(7, 30)
    sql = pool.fetchrow.await_args.args[0]
    assert "lower(b.recipient) = lower(trim(u.email))" in sql  # сменил адрес — старые отказы не о нём
    assert "b.permanent" in sql
    assert "make_interval(days => $2)" in sql
    assert "b.bounced_at > d.dismissed_at" in sql


# --- Плашка в кабинете -------------------------------------------------------


@pytest.fixture
def client():
    app.dependency_overrides[security.get_current_user] = lambda: USER
    app.dependency_overrides[get_db_pool] = lambda: MagicMock()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_me_carries_email_problem(client):
    row = {"recipient": "shop@example.ru", "status": "5.1.1", "diagnostic": "550 User unknown",
           "bounced_at": BOUNCED_AT}
    with patch.object(EmailBouncesRepository, "problem_for_user", AsyncMock(return_value=row)):
        body = client.get("/api/users/me").json()
    assert body["email_problem"] == {
        "address": "shop@example.ru",
        "reason": "такого почтового ящика нет",
        "bounced_at": "2026-11-13T10:00:00Z",
    }


def test_me_survives_a_broken_bounce_read(client):
    with patch.object(EmailBouncesRepository, "problem_for_user", AsyncMock(side_effect=RuntimeError("db"))):
        response = client.get("/api/users/me")
    assert response.status_code == 200 and response.json()["email_problem"] is None


def test_me_without_email_asks_nothing():
    app.dependency_overrides[security.get_current_user] = lambda: {**USER, "email": None}
    app.dependency_overrides[get_db_pool] = lambda: MagicMock()
    try:
        with (
            TestClient(app) as test_client,
            patch.object(EmailBouncesRepository, "problem_for_user", AsyncMock()) as read,
        ):
            assert test_client.get("/api/users/me").json()["email_problem"] is None
        read.assert_not_awaited()
    finally:
        app.dependency_overrides.clear()


def test_dismiss(client):
    with patch.object(EmailBouncesRepository, "dismiss", AsyncMock()) as dismiss:
        assert client.post("/api/users/me/email-problem/dismiss").status_code == 204
    dismiss.assert_awaited_once_with(7)
