"""Рассылка комплектации: адресаты заявки, матрица и содержимое писем."""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.repositories.notification_settings import (
    NotificationSettingsRepository,
    UnknownNotificationEvent,
    matrix_cell_sql,
)
from app.services import mail
from app.services.procurement_notifications import (
    ProcurementNotifier,
    new_offer_payload,
    new_request_payload,
    new_requests_payload,
    won_payload,
)

T0 = datetime(2026, 11, 1, 12, tzinfo=UTC)
# Строка рассылки о заявке без приватных полей проекта.
REQUEST_ROW = {
    "id": 1, "project_id": 3, "budget_kopecks": 500000, "deadline": date(2026, 11, 20), "city_name": "Москва",
    "specialist_user_id": 90, "text": "Люстра в гостиную", "updated_at": T0,
}
PROJECT_TITLE = "Квартира на Соколе"
RECIPIENTS = [
    {"company_id": 5, "owner_user_id": 50, "email": "a@b", "company_name": "Свет"},
    {"company_id": 6, "owner_user_id": 60, "email": "c@d", "company_name": "Лампы"},
]
OFFER_ROW = {
    "request_id": 7, "project_id": 3, "project_title": PROJECT_TITLE, "company_id": 5, "company_name": "Свет",
    "company_owner_user_id": 50, "company_can_view_selected": True,
    "company_email": "co@x", "specialist_user_id": 90, "specialist_email": "sp@x", "specialist_name": "Анна",
    "request_text": REQUEST_ROW["text"], "budget_kopecks": REQUEST_ROW["budget_kopecks"],
    "deadline": REQUEST_ROW["deadline"], "city_name": REQUEST_ROW["city_name"],
}


@pytest.fixture
def repo():
    r = MagicMock()
    r.claim_recipients = AsyncMock(side_effect=lambda request_id, ids, updated_at: list(ids))
    r.list_new_request_recipients = AsyncMock(return_value=RECIPIENTS)
    r.record_email_results = AsyncMock()
    r.get_request_notification = AsyncMock(return_value=REQUEST_ROW)
    r.get_offer_notification = AsyncMock(return_value=OFFER_ROW)
    r.list_request_watchers = AsyncMock(
        return_value={"specialist_user_id": 7, "company_user_ids": [50, 60], "notified_user_ids": [60, 70]}
    )
    return r


@pytest.fixture
def events():
    return MagicMock()


@pytest.fixture
def settings_repo():
    s = MagicMock()
    s.enabled_channels = AsyncMock(return_value={50: (True, True), 60: (True, True)})
    s.is_enabled = AsyncMock(return_value=True)
    return s


@pytest.fixture
def push():
    p = MagicMock()
    p.notify_user = AsyncMock()
    return p


@pytest.fixture
def mail_new_request():
    with patch("app.services.procurement_notifications.mail.send_procurement_new_request", new=AsyncMock()) as m:
        yield m


@pytest.fixture
def notifier(repo, settings_repo, push, mail_new_request, events):
    return ProcurementNotifier(MagicMock(), repo, settings_repo, push, events)


@pytest.mark.asyncio
async def test_new_request_sends_once(notifier, repo, push, mail_new_request):
    repo.claim_recipients.side_effect = None
    repo.claim_recipients.return_value = []
    assert await notifier.notify_new_request(1) == 0
    push.notify_user.assert_not_awaited()
    mail_new_request.assert_not_awaited()


@pytest.mark.asyncio
async def test_new_request_respects_both_cells(notifier, settings_repo, push, mail_new_request):
    settings_repo.enabled_channels.return_value = {50: (True, False), 60: (False, True)}
    assert await notifier.notify_new_request(1) == 2
    push.notify_user.assert_awaited_once()
    assert push.notify_user.await_args.args[0] == 50
    mail_new_request.assert_awaited_once()
    assert mail_new_request.await_args.kwargs["to"] == "c@d"


@pytest.mark.asyncio
async def test_recipient_without_saved_cells_gets_nothing(notifier, settings_repo, push, mail_new_request):
    settings_repo.enabled_channels.return_value = {50: (False, False), 60: (False, False)}
    await notifier.notify_new_request(1)
    push.notify_user.assert_not_awaited()
    mail_new_request.assert_not_awaited()


@pytest.mark.asyncio
async def test_email_failure_does_not_block_push(notifier, push, mail_new_request):
    mail_new_request.side_effect = RuntimeError("smtp")
    await notifier.notify_new_request(1)
    assert push.notify_user.await_count == 2


@pytest.mark.asyncio
async def test_push_failure_does_not_block_email(notifier, push, mail_new_request):
    push.notify_user.side_effect = RuntimeError("push")
    await notifier.notify_new_request(1)
    assert mail_new_request.await_count == 2


@pytest.mark.asyncio
async def test_notify_new_request_never_raises(notifier, repo):
    repo.claim_recipients.side_effect = RuntimeError("db")
    assert await notifier.notify_new_request(1) == 0


@pytest.mark.asyncio
async def test_new_offer_goes_to_designer(notifier, push):
    with patch("app.services.procurement_notifications.mail.send_procurement_new_offer", new=AsyncMock()) as m:
        await notifier.notify_new_offer(3)
    assert push.notify_user.await_args.args[0] == 90
    assert m.await_args.kwargs["to"] == "sp@x"


@pytest.mark.asyncio
async def test_won_goes_to_company_owner(notifier, push):
    with patch("app.services.procurement_notifications.mail.send_procurement_won", new=AsyncMock()) as m:
        await notifier.notify_won(3)
    assert push.notify_user.await_args.args[0] == 50
    assert m.await_args.kwargs["to"] == "co@x"


@pytest.mark.asyncio
async def test_won_respects_disabled_cells(notifier, settings_repo, push):
    settings_repo.is_enabled.return_value = False
    with patch("app.services.procurement_notifications.mail.send_procurement_won", new=AsyncMock()) as m:
        await notifier.notify_won(3)
    push.notify_user.assert_not_awaited()
    m.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_offer_is_silent(notifier, repo, push):
    repo.get_offer_notification.return_value = None
    await notifier.notify_won(3)
    await notifier.notify_new_offer(3)
    push.notify_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_unknown_event_is_a_named_error_before_any_query():
    pool = MagicMock(fetchval=AsyncMock(), fetch=AsyncMock())
    settings = NotificationSettingsRepository(pool)
    with pytest.raises(UnknownNotificationEvent, match="нет_такого"):
        await settings.is_enabled(1, "нет_такого", "push")
    with pytest.raises(UnknownNotificationEvent, match="нет_такого"):
        await settings.enabled_channels([1], "нет_такого")
    pool.fetchval.assert_not_awaited()
    pool.fetch.assert_not_awaited()


@pytest.mark.asyncio
async def test_matrix_queries_share_one_expression():
    pool = MagicMock(fetchval=AsyncMock(return_value=True), fetch=AsyncMock(return_value=[]))
    settings = NotificationSettingsRepository(pool)
    await settings.is_enabled(1, "new_order", "push")
    assert matrix_cell_sql("$1", "$2", "$3", "$4::boolean") in pool.fetchval.await_args.args[0]
    assert pool.fetchval.await_args.args[-1] is True
    await settings.enabled_channels([1], "procurement_won")
    assert pool.fetch.await_args.args[0].count("COALESCE((SELECT ns.enabled") == 2
    assert pool.fetch.await_args.args[-1] is True


def test_payloads_carry_no_phone_or_project_title():
    row = {**REQUEST_ROW, "client_phone": "+7", "designer_phone": "+7", "project_title": PROJECT_TITLE}
    payload = new_request_payload(row)
    assert "+7" not in str(payload) and PROJECT_TITLE not in str(payload)
    assert payload["title"] == "Новая заявка на товары"
    assert payload["tag"] == "procurement-request-1"
    assert payload["url"] == "/procurement/1?from=push"
    assert payload["body"].startswith("Люстра в гостиную · Бюджет 5")


def test_payload_without_budget_has_one_request():
    payload = new_request_payload(REQUEST_ROW | {"budget_kopecks": None})
    assert payload["body"] == REQUEST_ROW["text"]


def test_offer_and_won_payloads():
    o = new_offer_payload(OFFER_ROW)
    # Дизайнеру — название его собственного проекта и ссылка на проект, не на заявку.
    assert o["title"] == f"Новое предложение: {PROJECT_TITLE}"
    assert o["tag"] == "procurement-offer-7" and o["url"] == "/expert/procurement/3"
    assert o["body"] == "«Свет» прислала товары и цены"
    e = new_offer_payload(OFFER_ROW, extended=True)
    assert e["title"] == f"Предложение дополнено: {PROJECT_TITLE}" and e["body"] == "«Свет» дополнила предложение"
    assert e["tag"] == o["tag"]  # дополнение заменяет прежний пуш, а не встаёт рядом
    w = won_payload({**OFFER_ROW, "specialist_phone": "+7 900"})
    assert w["tag"] == "procurement-won-7" and w["url"] == "/procurement/7?from=push"
    # Компании название проекта не положено и в пуше о выборе.
    assert PROJECT_TITLE not in str(w) and "+7" not in str(w)
    assert w == {
        "title": "Дизайнер выбрал ваше предложение",
        "body": "Позвоните, чтобы договориться о поставке",
        "url": "/procurement/7?from=push",
        "tag": "procurement-won-7",
    }


@pytest.mark.asyncio
async def test_templates_render_without_phone():
    sent = []

    async def fake_send(**kw):
        sent.append(kw)

    with patch.object(mail, "send_email", new=fake_send):
        await mail.send_procurement_new_request(
            to="a@b", request_text=REQUEST_ROW["text"], budget_kopecks=500000, deadline=date(2026, 11, 20),
            city_name="Москва", request_id=1,
        )
        await mail.send_procurement_new_offer(
            to="a@b", project_title=PROJECT_TITLE, company_name="Свет", project_id=3
        )
        await mail.send_procurement_new_offer(
            to="a@b", project_title=PROJECT_TITLE, company_name="Свет", project_id=3, extended=True
        )
        await mail.send_procurement_won(
            to="a@b", designer_name="Анна", request_id=1, request_text="Люстра <белая>\nИ бра", company_id=5,
            budget_kopecks=500000, deadline=date(2026, 11, 20), city_name="Москва",
        )
        await mail.send_procurement_won(
            to="a@b", designer_name=None, request_id=1, request_text="Люстра в гостиную", company_id=5,
        )
    assert [s["subject"] for s in sent] == [
        "Новая заявка на товары: Люстра в гостиную",
        f"«Свет» прислала предложение по проекту «{PROJECT_TITLE}»",
        f"«Свет» дополнила предложение по проекту «{PROJECT_TITLE}»",
        "Дизайнер выбрал ваше предложение: Люстра <белая> И бра",
        "Дизайнер выбрал ваше предложение: Люстра в гостиную",
    ]
    new, offer, extended, won, won_anonymous = sent
    for s in (new, won, won_anonymous):
        assert "/procurement/1?from=email" in s["html"] and "/procurement/1?from=email" in s["text"]
    for s in (won, won_anonymous):
        assert "/procurement/1?from=email&amp;company=5" in s["html"]
        assert "/procurement/1?from=email&company=5" in s["text"]
    assert REQUEST_ROW["text"] in new["html"] and REQUEST_ROW["text"] in new["text"]
    assert "Бюджет 5" in new["text"] and "Москва" in new["text"] and "Москва" in new["html"]
    for s in (offer, extended):
        assert "/expert/procurement/3" in s["html"] and "/expert/procurement/3" in s["text"]
        assert "/expert/procurement/requests/" not in s["html"]  # экрана заявки больше нет
    assert "новые товары" in extended["text"] and "новые товары" not in offer["text"]
    assert "Анна" in won["text"] and "Анна" in won["html"]
    assert "Люстра &lt;белая&gt;\nИ бра" in won["html"]
    assert "Люстра <белая>\nИ бра" in won["text"]
    for body in (won["text"], won["html"]):
        assert "Бюджет" in body and "20 ноября" in body and "Москва" in body
    for body in (won_anonymous["text"], won_anonymous["html"]):
        assert "Люстра в гостиную" in body and "Бюджет" not in body
    assert won_anonymous["text"].startswith("Дизайнер выбрал")
    for s in sent:
        # Письмо говорит, где телефон, но самого номера в нём нет: ящик вне нашего контроля.
        assert "+7" not in s["html"] and "+7" not in (s.get("text") or "")
        # Каждое письмо ведёт туда, где его можно отключить.
        assert "/account" in s["html"] and "/account" in s["text"]


def test_designer_dependency_wires_categorizer_to_notifier():
    from app.routers.procurement_designer import get_designer_service, get_files_service

    designer = get_designer_service(MagicMock(), MagicMock())
    assert designer.notifier is not None
    assert designer.categorizer.on_categorized == designer.notifier.notify_new_request

    files = get_files_service(MagicMock(), MagicMock())
    assert files.designer.categorizer.on_categorized == files.designer.notifier.notify_new_request
    assert files.designer.categorizer.on_failed == files.designer.notifier.notify_category_failed


def test_dependencies_hand_app_events_to_notifier():
    from types import SimpleNamespace

    from app.routers.procurement_company import get_company_service
    from app.routers.procurement_designer import get_designer_service

    marker = object()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(procurement_events=marker)))
    assert get_designer_service(request, MagicMock()).notifier.events is marker
    assert get_company_service(request, MagicMock()).notifier.events is marker
    bare = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    assert get_company_service(bare, MagicMock()).notifier.events is None


@pytest.mark.asyncio
async def test_designer_action_mailing_does_not_signal_the_designer(notifier, repo, settings_repo, events):
    """Рассылку запустило действие дизайнера (город, переоткрытие, новая заявка): его экран уже
    получил проект в ответе, сигнал вызвал бы лишний GET. Компании сигнал получают."""
    settings_repo.enabled_channels.return_value = {50: (False, False), 60: (False, False)}
    await notifier.notify_new_request(1, signal_designer=False)
    events.request_changed.assert_called_once_with(1, "category_set", [50, 60, 60, 70])


@pytest.mark.asyncio
async def test_new_request_emits_socket_regardless_of_matrix(notifier, repo, settings_repo, events, push):
    settings_repo.enabled_channels.return_value = {50: (False, False), 60: (False, False)}
    await notifier.notify_new_request(1)
    events.request_new.assert_called_once_with(1, [50, 60])
    events.request_changed.assert_called_once_with(1, "category_set", [7, 50, 60, 60, 70])
    push.notify_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_new_request_without_recipients_still_tells_designer(notifier, repo, events):
    repo.list_new_request_recipients.return_value = []
    assert await notifier.notify_new_request(1) == 0
    repo.claim_recipients.assert_awaited_once_with(1, [], T0)  # отметка нужна и без адресатов
    events.request_new.assert_not_called()
    events.request_changed.assert_called_once_with(1, "category_set", [7, 50, 60, 60, 70])


@pytest.mark.asyncio
async def test_repeat_new_request_signals_category_but_does_not_mail(notifier, repo, events, push):
    repo.claim_recipients.side_effect = None
    repo.claim_recipients.return_value = []
    assert await notifier.notify_new_request(1) == 0
    events.request_new.assert_not_called()
    events.request_changed.assert_called_once_with(1, "category_set", [7, 50, 60, 60, 70])
    push.notify_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_category_signal_survives_missing_request_row(notifier, repo, events):
    repo.get_request_notification.return_value = None
    assert await notifier.notify_new_request(1) == 0
    events.request_changed.assert_called_once_with(1, "category_set", [7, 50, 60, 60, 70])


@pytest.mark.asyncio
async def test_category_failed_goes_to_designer_only(notifier, events):
    await notifier.notify_category_failed(1)
    events.request_changed.assert_called_once_with(1, "category_failed", [7])


@pytest.mark.asyncio
async def test_new_offer_signals_designer_with_reason(notifier, events, settings_repo, push):
    settings_repo.is_enabled.return_value = False
    with patch("app.services.procurement_notifications.mail.send_procurement_new_offer", new=AsyncMock()):
        await notifier.notify_new_offer(3)
        await notifier.notify_new_offer(3, reason="offer_updated")
    assert [c.args for c in events.request_changed.call_args_list] == [
        (7, "offer_sent", [90]),
        (7, "offer_updated", [90]),
    ]
    push.notify_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_won_signals_only_companies_that_answered(notifier, repo, events):
    with patch("app.services.procurement_notifications.mail.send_procurement_won", new=AsyncMock()):
        await notifier.notify_won(3)
    repo.list_request_watchers.assert_awaited_once_with(7)
    # Выбор проект не закрывает: «request_closed» нет, а о статусе предложения знают только ответившие
    # (получившим рассылку нельзя знать, что кто-то ответил).
    assert [c.args for c in events.request_changed.call_args_list] == [
        (7, "offer_accepted", [50]),
        (7, "offer_status_changed", [7]),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("to", "expected"),
    [
        ("all", [7, 50, 60, 60, 70]),
        ("designer", [7]),
        # Сигнал о предложениях — только ответившим: остальным нельзя знать, что кто-то ответил.
        ("companies", [50, 60]),
        ("audience", [50, 60, 60, 70]),
    ],
)
async def test_request_changed_audience(notifier, events, to, expected):
    await notifier.request_changed(5, "x", to=to)
    events.request_changed.assert_called_once_with(5, "x", expected)


@pytest.mark.asyncio
async def test_request_changed_never_raises(notifier, repo, events):
    repo.list_request_watchers.side_effect = RuntimeError("db")
    await notifier.request_changed(5, "x")
    events.request_changed.assert_not_called()


@pytest.mark.asyncio
async def test_request_changed_without_events_is_noop(repo, settings_repo, push):
    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push)
    await n.request_changed(5, "x")
    repo.list_request_watchers.assert_not_awaited()


class _Redis:
    """Как SafeRedis.set_nx: True, если ключ поставлен этим вызовом."""

    def __init__(self):
        self.keys = {}

    async def delete(self, *keys):
        for key in keys:
            self.keys.pop(key, None)

    async def set_nx(self, key, value, ex):
        if key in self.keys:
            return False
        self.keys[key] = ex
        return True


@pytest.fixture
def mail_new_offer():
    with patch("app.services.procurement_notifications.mail.send_procurement_new_offer", new=AsyncMock()) as m:
        yield m


@pytest.mark.asyncio
async def test_resent_offer_mails_once_but_signals_every_time(repo, settings_repo, push, events, mail_new_offer):
    redis = _Redis()
    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events, redis)
    await n.notify_new_offer(9)
    await n.notify_new_offer(10)  # снял и отправил заново: id новый, пара та же
    await n.notify_new_offer(11)

    assert mail_new_offer.await_count == 1
    assert push.notify_user.await_count == 1
    assert events.request_changed.call_count == 3
    assert redis.keys == {"procurement:new_offer:7:5": 3600}


@pytest.mark.asyncio
async def test_edit_over_rejected_always_notifies(repo, settings_repo, push, events, mail_new_offer):
    redis = _Redis()
    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events, redis)
    await n.notify_new_offer(9)
    await n.notify_new_offer(9, reason="offer_updated")
    await n.notify_new_offer(9, reason="offer_updated")

    assert mail_new_offer.await_count == 3
    assert push.notify_user.await_count == 3
    assert list(redis.keys) == ["procurement:new_offer:7:5"]


@pytest.mark.asyncio
async def test_dedupe_is_per_company(repo, settings_repo, push, events, mail_new_offer):
    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events, _Redis())
    await n.notify_new_offer(9)
    repo.get_offer_notification.return_value = {**OFFER_ROW, "company_id": 6}
    await n.notify_new_offer(10)
    assert mail_new_offer.await_count == 2


@pytest.mark.asyncio
async def test_dedupe_fails_open_when_redis_raises(repo, settings_repo, push, events, mail_new_offer):
    redis = MagicMock()
    redis.set_nx = AsyncMock(side_effect=RuntimeError("redis down"))
    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events, redis)
    await n.notify_new_offer(9)
    await n.notify_new_offer(9)
    assert mail_new_offer.await_count == 2


@pytest.mark.asyncio
async def test_no_redis_means_no_dedupe(notifier, push, mail_new_offer):
    await notifier.notify_new_offer(9)
    await notifier.notify_new_offer(9)
    assert push.notify_user.await_count == 2


@pytest.mark.asyncio
async def test_channels_off_do_not_spend_the_slot(repo, settings_repo, push, events, mail_new_offer):
    settings_repo.is_enabled.return_value = False
    redis = _Redis()
    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events, redis)
    await n.notify_new_offer(9)
    assert redis.keys == {}


@pytest.mark.asyncio
async def test_won_twice_in_a_day_notifies_once(repo, settings_repo, push, events):
    """Выбрал, снял выбор, выбрал снова: компании один пуш и одно письмо, сигнал сокету каждый раз."""
    redis = _Redis()
    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events, redis)
    with patch("app.services.procurement_notifications.mail.send_procurement_won", new=AsyncMock()) as won:
        await n.notify_won(9)
        await n.notify_won(9)
    assert won.await_count == 1
    assert push.notify_user.await_count == 1
    assert redis.keys == {"procurement:won:7:5": 86400}
    assert events.request_changed.call_count >= 2


@pytest.mark.asyncio
async def test_socket_failure_does_not_stop_mail_or_push(notifier, events, push, mail_new_request):
    events.request_new.side_effect = RuntimeError("redis")
    assert await notifier.notify_new_request(1) == 2
    assert push.notify_user.await_count == 2 and mail_new_request.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("step", ["recipients", "row", "channels"])
async def test_failed_read_leaves_the_claim_untouched(notifier, repo, settings_repo, push, events, step):
    failing = {
        "recipients": repo.list_new_request_recipients,
        "row": repo.get_request_notification,
        "channels": settings_repo.enabled_channels,
    }[step]
    failing.side_effect = RuntimeError("db")
    assert await notifier.notify_new_request(1) == 0
    repo.claim_recipients.assert_not_awaited()  # catch_up повторит рассылку
    push.notify_user.assert_not_awaited()
    events.request_new.assert_not_called()


@pytest.mark.asyncio
async def test_retry_after_failed_read_mails(notifier, repo, mail_new_request):
    repo.list_new_request_recipients.side_effect = [RuntimeError("db"), RECIPIENTS]
    assert await notifier.notify_new_request(1) == 0
    assert await notifier.notify_new_request(1) == 2
    assert mail_new_request.await_count == 2


@pytest.mark.asyncio
async def test_claim_failure_sends_nothing(notifier, repo, push, events):
    repo.claim_recipients.side_effect = RuntimeError("db")
    assert await notifier.notify_new_request(1) == 0
    push.notify_user.assert_not_awaited()
    events.request_new.assert_not_called()


@pytest.mark.asyncio
async def test_missing_request_is_not_claimed(notifier, repo):
    repo.get_request_notification.return_value = None
    assert await notifier.notify_new_request(1) == 0
    repo.claim_recipients.assert_not_awaited()


@pytest.mark.asyncio
async def test_no_coroutine_is_created_before_the_send(repo, settings_repo, push, events):
    """Шаг после решения «отправлять» упал: письмо не создано, значит и never awaited быть не может."""
    calls = []

    def mailer(**kw):
        calls.append(kw)
        raise AssertionError("письмо не должно создаваться")

    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events)
    with (
        patch("app.services.procurement_notifications.mail.send_procurement_won", new=mailer),
        patch("app.services.procurement_notifications.won_payload", side_effect=RuntimeError("payload")),
    ):
        await n.notify_won(3)
    assert calls == []


def _bad_channel(push, mail_new_offer, settings_repo, repo, case):
    if case == "blank_mailbox":
        repo.get_offer_notification.return_value = {**OFFER_ROW, "specialist_email": "  "}
        settings_repo.is_enabled.side_effect = lambda user, event, channel: channel == "email"
    elif case == "failed_send":
        mail_new_offer.side_effect = RuntimeError("smtp")
        settings_repo.is_enabled.side_effect = lambda user, event, channel: channel == "email"
    elif case == "no_device":
        push.notify_user.return_value = 0
        settings_repo.is_enabled.side_effect = lambda user, event, channel: channel == "push"
    elif case == "both_failed":
        push.notify_user.return_value = 0
        mail_new_offer.side_effect = RuntimeError("smtp")


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["blank_mailbox", "failed_send", "no_device", "both_failed"])
async def test_undelivered_offer_frees_the_slot(repo, settings_repo, push, events, mail_new_offer, case):
    settings_repo.is_enabled.return_value = True
    _bad_channel(push, mail_new_offer, settings_repo, repo, case)
    redis = _Redis()
    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events, redis)
    await n.notify_new_offer(9)
    assert redis.keys == {}


@pytest.mark.asyncio
async def test_one_delivered_channel_keeps_the_slot(repo, settings_repo, push, events, mail_new_offer):
    mail_new_offer.side_effect = RuntimeError("smtp")
    push.notify_user.return_value = 1
    redis = _Redis()
    await ProcurementNotifier(MagicMock(), repo, settings_repo, push, events, redis).notify_new_offer(9)
    assert list(redis.keys) == ["procurement:new_offer:7:5"]


@pytest.mark.asyncio
async def test_crash_after_claim_frees_the_slot(repo, settings_repo, push, events, mail_new_offer):
    redis = _Redis()
    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events, redis)
    with patch("app.services.procurement_notifications.new_offer_payload", side_effect=RuntimeError("x")):
        await n.notify_new_offer(9)
    assert redis.keys == {}


@pytest.mark.asyncio
async def test_changed_category_mails_only_new_companies(notifier, repo, events, push, mail_new_request):
    repo.claim_recipients.side_effect = None
    repo.claim_recipients.return_value = [6]
    assert await notifier.notify_new_request(1) == 1
    repo.claim_recipients.assert_awaited_once_with(1, [5, 6], T0)
    assert [c.args[0] for c in push.notify_user.await_args_list] == [60]
    assert [c.kwargs["to"] for c in mail_new_request.await_args_list] == ["c@d"]
    events.request_new.assert_called_once_with(1, [60])


@pytest.mark.asyncio
async def test_category_there_and_back_mails_nobody_twice(notifier, repo, mail_new_request):
    seen: set[int] = set()

    async def claim(request_id, ids, updated_at):
        fresh = [i for i in ids if i not in seen]
        seen.update(ids)
        return fresh

    repo.claim_recipients.side_effect = claim
    second = {"company_id": 7, "owner_user_id": 70, "email": "e@f", "company_name": "Мебель"}
    assert await notifier.notify_new_request(1) == 2  # категория А
    repo.list_new_request_recipients.return_value = [second]
    notifier.settings_repo.enabled_channels.return_value = {70: (False, True)}
    assert await notifier.notify_new_request(1) == 1  # категория Б
    repo.list_new_request_recipients.return_value = RECIPIENTS
    notifier.settings_repo.enabled_channels.return_value = {50: (True, True), 60: (True, True)}
    assert await notifier.notify_new_request(1) == 0  # снова А
    assert sorted(c.kwargs["to"] for c in mail_new_request.await_args_list) == ["a@b", "c@d", "e@f"]


@pytest.mark.asyncio
async def test_category_set_signal_goes_first(notifier, repo, events):
    order = []
    events.request_changed.side_effect = lambda *a: order.append("signal")
    repo.list_new_request_recipients.side_effect = lambda *a: order.append("read") or RECIPIENTS
    repo.claim_recipients.side_effect = lambda *a: order.append("claim") or [5, 6]
    await notifier.notify_new_request(1)
    assert order == ["signal", "read", "claim"]


@pytest.fixture
def pilot(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "PROCUREMENT_PILOT_COMPANY_IDS", [6])
    monkeypatch.setattr(settings, "PROCUREMENT_PILOT_SPECIALIST_USERNAMES", ["testexpert"])


@pytest.mark.asyncio
async def test_pilot_mails_new_request_only_to_listed_companies(pilot, notifier, push, mail_new_request):
    await notifier.notify_new_request(1)
    mail_new_request.assert_awaited_once()
    assert mail_new_request.await_args.kwargs["to"] == "c@d"


@pytest.mark.asyncio
async def test_pilot_mails_offer_and_won_only_inside_list(pilot, notifier, repo):
    repo.get_offer_notification.return_value = {**OFFER_ROW, "specialist_username": "other"}
    with (
        patch("app.services.procurement_notifications.mail.send_procurement_new_offer", new=AsyncMock()) as offer,
        patch("app.services.procurement_notifications.mail.send_procurement_won", new=AsyncMock()) as won,
    ):
        await notifier.notify_new_offer(3)
        await notifier.notify_won(3)
        offer.assert_not_awaited()
        won.assert_not_awaited()
        repo.get_offer_notification.return_value = {**OFFER_ROW, "company_id": 6, "specialist_username": "TestExpert"}
        await notifier.notify_new_offer(3)
        await notifier.notify_won(3)
    offer.assert_awaited_once()
    won.assert_awaited_once()


def test_signal_users_goes_to_given_people_only(notifier, events):
    notifier.signal_users(5, "offer_updated", [20])
    events.request_changed.assert_called_once_with(5, "offer_updated", [20])


@pytest.mark.asyncio
async def test_new_request_records_email_outcome_per_company(notifier, repo, settings_repo, mail_new_request):
    """«Разослали» и «письмо ушло» — разные числа: итог письма пишется по каждой компании."""
    recipients = [
        {"company_id": 5, "owner_user_id": 50, "email": "a@b", "company_name": "Свет"},
        {"company_id": 6, "owner_user_id": 60, "email": "c@d", "company_name": "Лампы"},
        {"company_id": 7, "owner_user_id": 70, "email": "  ", "company_name": "Без адреса"},
        {"company_id": 8, "owner_user_id": 80, "email": "g@h", "company_name": "Выключил"},
    ]
    repo.list_new_request_recipients.return_value = recipients
    settings_repo.enabled_channels.return_value = {
        50: (False, True), 60: (False, True), 70: (False, True), 80: (True, False),
    }

    async def send(**kw):
        if kw["to"] == "c@d":
            raise ConnectionError("relay down")
        return "<m1@erablaga.ru>"

    mail_new_request.side_effect = send
    assert await notifier.notify_new_request(1) == 4
    request_id, results = repo.record_email_results.await_args.args
    assert request_id == 1
    # Message-ID запоминается: по нему отказ доставки, пришедший позже, найдёт эту строку.
    assert sorted(results) == [
        (5, "sent", None, "<m1@erablaga.ru>"),
        (6, "failed", "ConnectionError: relay down", None),
        (7, "no_address", None, None),
        (8, "disabled", None, None),
    ]


@pytest.mark.asyncio
async def test_company_outside_pilot_is_recorded_as_not_allowed(pilot, notifier, repo, mail_new_request):
    await notifier.notify_new_request(1)
    _, results = repo.record_email_results.await_args.args
    assert [r[:2] for r in sorted(results)] == [(5, "not_allowed"), (6, "sent")]


@pytest.mark.asyncio
async def test_failed_result_write_does_not_break_mailing(notifier, repo, mail_new_request):
    repo.record_email_results.side_effect = RuntimeError("db")
    assert await notifier.notify_new_request(1) == 2
    assert mail_new_request.await_count == 2


@pytest.mark.asyncio
async def test_nobody_claimed_records_nothing(notifier, repo):
    repo.claim_recipients.side_effect = None
    repo.claim_recipients.return_value = []
    await notifier.notify_new_request(1)
    repo.record_email_results.assert_not_awaited()


# ---------------------------------------------------------------------------
# Позиции по товарам компании (NEC-640)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_each_mail_uses_only_its_requests_text_and_id(notifier, repo, mail_new_request):
    await notifier.notify_new_request(1)
    second = REQUEST_ROW | {"id": 2, "text": "Красный торшер"}
    repo.get_request_notification.return_value = second
    repo.list_new_request_recipients.return_value = RECIPIENTS[1:]
    await notifier.notify_new_request(2)
    assert [(c.kwargs["request_id"], c.kwargs["request_text"], c.kwargs["to"])
            for c in mail_new_request.await_args_list] == [
        (1, REQUEST_ROW["text"], "a@b"), (1, REQUEST_ROW["text"], "c@d"), (2, second["text"], "c@d"),
    ]


@pytest.mark.asyncio
async def test_revoked_offer_is_not_announced(notifier, repo, events, push):
    repo.get_offer_notification.return_value = OFFER_ROW | {"company_can_view_selected": False}
    await notifier.notify_won(3)
    events.request_changed.assert_not_called()
    push.notify_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_extended_offer_mails_the_designer_as_extended(notifier, push, events, mail_new_offer):
    await notifier.notify_new_offer(9, reason="offer_extended")
    mail_new_offer.assert_awaited_once_with(
        to="sp@x", project_title=PROJECT_TITLE, company_name="Свет", project_id=3, extended=True
    )
    user_id, payload = push.notify_user.await_args.args
    assert user_id == 90 and payload["title"] == f"Предложение дополнено: {PROJECT_TITLE}"
    assert payload["url"] == "/expert/procurement/3"
    # Для экрана это обычная правка предложения: отдельной причины у сокета нет.
    events.request_changed.assert_called_once_with(7, "offer_updated", [90], offer_id=None)


@pytest.mark.asyncio
async def test_first_offer_mail_is_not_extended(notifier, mail_new_offer):
    await notifier.notify_new_offer(9)
    assert mail_new_offer.await_args.kwargs["extended"] is False
    assert mail_new_offer.await_args.kwargs["project_id"] == 3


@pytest.mark.asyncio
async def test_series_of_extensions_is_one_mail_an_hour(repo, settings_repo, push, events, mail_new_offer):
    redis = _Redis()
    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events, redis)
    for _ in range(3):
        await n.notify_new_offer(9, reason="offer_extended")
    assert mail_new_offer.await_count == 1 and push.notify_user.await_count == 1
    assert events.request_changed.call_count == 3  # сигнал экрану — каждый раз
    assert redis.keys == {"procurement:new_offer:7:5": 3600}


@pytest.mark.asyncio
async def test_extension_shares_the_hour_with_the_first_offer(repo, settings_repo, push, events, mail_new_offer):
    """Компания ответила и тут же дописала товар: дизайнеру одно письмо, а не два подряд."""
    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events, _Redis())
    await n.notify_new_offer(9)
    await n.notify_new_offer(9, reason="offer_extended")
    mail_new_offer.assert_awaited_once()
    assert mail_new_offer.await_args.kwargs["extended"] is False
    # Другая компания того же проекта — свой час.
    repo.get_offer_notification.return_value = {**OFFER_ROW, "company_id": 6}
    await n.notify_new_offer(10, reason="offer_extended")
    assert mail_new_offer.await_count == 2 and mail_new_offer.await_args.kwargs["extended"] is True


@pytest.mark.asyncio
async def test_extension_respects_the_pilot_and_the_matrix(pilot, notifier, repo, settings_repo, push, mail_new_offer):
    repo.get_offer_notification.return_value = {**OFFER_ROW, "specialist_username": "other"}
    await notifier.notify_new_offer(9, reason="offer_extended")
    mail_new_offer.assert_not_awaited()
    settings_repo.is_enabled.return_value = False
    push.notify_user.reset_mock()
    await notifier.notify_new_offer(9, reason="offer_extended")
    push.notify_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_won_mail_and_push_carry_no_project_title(notifier, repo, push):
    repo.get_offer_notification.return_value = {**OFFER_ROW, "specialist_phone": "+7 900"}
    with patch("app.services.procurement_notifications.mail.send_procurement_won", new=AsyncMock()) as won:
        await notifier.notify_won(3)
    won.assert_awaited_once_with(
        to="co@x", designer_name="Анна", request_id=7, request_text=REQUEST_ROW["text"], company_id=5,
        budget_kopecks=500000, deadline=date(2026, 11, 20), city_name="Москва",
    )
    user_id, payload = push.notify_user.await_args.args
    assert user_id == 50 and PROJECT_TITLE not in str(payload) and "+7" not in str(payload)


@pytest.mark.asyncio
async def test_won_reaches_the_company_even_if_the_socket_is_down(notifier, repo, push, events):
    events.request_changed.side_effect = RuntimeError("redis")
    with patch("app.services.procurement_notifications.mail.send_procurement_won", new=AsyncMock()) as won:
        await notifier.notify_won(3)
    won.assert_awaited_once()
    push.notify_user.assert_awaited_once()


def test_notification_queries_select_no_phone_and_no_title_for_companies():
    """Чего нет в выборке, то не попадёт в письмо по ошибке шаблона."""
    import inspect

    from app.repositories.procurement import ProcurementRepository

    request_sql = inspect.getsource(ProcurementRepository.get_request_notification)
    assert "phone" not in request_sql and "title" not in request_sql and "client_" not in request_sql
    offer_sql = inspect.getsource(ProcurementRepository.get_offer_notification)
    assert "phone" not in offer_sql and "client_" not in offer_sql


def test_push_tags_are_the_frontend_contract():
    """Префиксы `tag` читает service worker сайта (`frontend-next/src/lib/push-silence.ts`):
    новая заявка и новое предложение могут промолчать при видимой вкладке кабинета, «Вас выбрали» — нет.
    Сменить префикс здесь — значит сменить его и там."""
    assert new_request_payload(REQUEST_ROW)["tag"].startswith("procurement-request-")
    assert new_offer_payload(OFFER_ROW)["tag"].startswith("procurement-offer-")
    assert won_payload(OFFER_ROW)["tag"].startswith("procurement-won-")


@pytest.mark.asyncio
async def test_won_with_grace_signals_now_and_mails_only_if_still_selected(repo, settings_repo, push, events):
    """Выбрал и сразу снял: сигнал ушёл, письма и пуша нет — при отправке выбор перечитан."""
    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events, _Redis())
    rows = iter([OFFER_ROW, {**OFFER_ROW, "company_can_view_selected": False}])
    repo.get_offer_notification.side_effect = lambda offer_id: next(rows)
    with (
        patch("app.services.procurement_notifications.asyncio.sleep", new=AsyncMock()) as sleep,
        patch("app.services.procurement_notifications.mail.send_procurement_won", new=AsyncMock()) as won,
    ):
        await n.notify_won(9, grace=60)
    sleep.assert_awaited_once_with(60)
    assert events.request_changed.call_args_list[0].args == (7, "offer_accepted", [50])
    won.assert_not_awaited()
    push.notify_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_won_with_grace_still_selected_notifies_once(repo, settings_repo, push, events):
    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events, _Redis())
    with (
        patch("app.services.procurement_notifications.asyncio.sleep", new=AsyncMock()),
        patch("app.services.procurement_notifications.mail.send_procurement_won", new=AsyncMock()) as won,
    ):
        await n.notify_won(9, grace=60)
    assert won.await_count == 1 and push.notify_user.await_count == 1
    # Сигнал один раз, до паузы, а не второй раз при отправке.
    assert [c.args[1] for c in events.request_changed.call_args_list].count("offer_accepted") == 1


def test_new_offer_push_leads_to_the_offer():
    assert new_offer_payload({**OFFER_ROW, "offer_id": 9})["url"] == "/expert/procurement/3?offer=9"
    assert new_offer_payload(OFFER_ROW)["url"] == "/expert/procurement/3"


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (1, "1 новая заявка"),
        (2, "2 новые заявки"),
        (3, "3 новые заявки"),
        (4, "4 новые заявки"),
        (5, "5 новых заявок"),
        (11, "11 новых заявок"),
        (12, "12 новых заявок"),
        (21, "21 новая заявка"),
        (22, "22 новые заявки"),
        (25, "25 новых заявок"),
    ],
)
def test_ru_new_requests_phrase(count, expected):
    assert mail.ru_new_requests_phrase(count) == expected


def test_new_requests_payload_single_and_batch():
    assert new_requests_payload([REQUEST_ROW]) == new_request_payload(REQUEST_ROW)

    rows = [
        {**REQUEST_ROW, "id": 11, "text": "Люстра в гостиную"},
        {**REQUEST_ROW, "id": 12, "text": "Бра у кровати"},
        {**REQUEST_ROW, "id": 13, "text": "Торшер"},
        {**REQUEST_ROW, "id": 14, "text": "Споты в коридор"},
    ]
    payload = new_requests_payload(rows)
    assert payload["title"] == "4 новые заявки на товары"
    assert payload["body"] == "Люстра в гостиную · Бра у кровати · Торшер · и ещё 1"
    assert payload["url"] == "/procurement?from=push"
    assert payload["tag"].startswith("procurement-request-")


@pytest.mark.asyncio
async def test_send_procurement_new_requests_renders_batch_email():
    rows = [
        {**REQUEST_ROW, "id": 11, "text": "Люстра в гостиную"},
        {**REQUEST_ROW, "id": 12, "text": "Бра у кровати"},
    ]
    with patch("app.services.mail.send_email", new=AsyncMock(return_value="<msg-batch@test>")) as send:
        message_id = await mail.send_procurement_new_requests(to="a@b", requests=rows)
    assert message_id == "<msg-batch@test>"
    send.assert_awaited_once()
    kw = send.await_args.kwargs
    assert kw["to"] == "a@b"
    assert kw["subject"] == "2 новые заявки на товары"
    assert "Люстра в гостиную" in kw["html"] and "Бра у кровати" in kw["html"]
    assert "/procurement?from=email" in kw["html"]
    assert "Люстра в гостиную" in kw["text"] and "Бра у кровати" in kw["text"]
    assert PROJECT_TITLE not in kw["html"] and PROJECT_TITLE not in kw["text"]


@pytest.mark.asyncio
async def test_notify_new_requests_groups_by_company(repo, settings_repo, push, events):
    """Компания с несколькими заявками получает 1 письмо и 1 пуш, с одной — обычные одиночные."""
    rows = {
        11: {**REQUEST_ROW, "id": 11, "text": "Люстра"},
        12: {**REQUEST_ROW, "id": 12, "text": "Бра"},
        13: {**REQUEST_ROW, "id": 13, "text": "Диван"},
    }
    recipients_by_req = {
        11: [RECIPIENTS[0]],  # компания 5
        12: [RECIPIENTS[0], RECIPIENTS[1]],  # компании 5 и 6
        13: [RECIPIENTS[0]],  # компания 5
    }
    repo.get_request_notification.side_effect = lambda rid: rows[rid]
    repo.list_new_request_recipients.side_effect = lambda rid: recipients_by_req[rid]

    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events)
    with (
        patch(
            "app.services.procurement_notifications.mail.send_procurement_new_request",
            new=AsyncMock(return_value="<single@test>"),
        ) as single_mail,
        patch(
            "app.services.procurement_notifications.mail.send_procurement_new_requests",
            new=AsyncMock(return_value="<batch@test>"),
        ) as batch_mail,
    ):
        total = await n.notify_new_requests([11, 12, 13], signal_designer=False)

    assert total == 4  # 3 захвата компании 5 + 1 захват компании 6
    # Компания 5 получила 1 сводное письмо по всем трём заявкам.
    batch_mail.assert_awaited_once()
    assert batch_mail.await_args.kwargs["to"] == "a@b"
    assert [r["id"] for r in batch_mail.await_args.kwargs["requests"]] == [11, 12, 13]
    # Компания 6 получила 1 обычное письмо по своей единственной заявке 12.
    single_mail.assert_awaited_once()
    assert single_mail.await_args.kwargs["to"] == "c@d"
    assert single_mail.await_args.kwargs["request_id"] == 12

    # Пушей ровно 2 (по одному на компанию).
    assert push.notify_user.await_count == 2
    pushes = {call.args[0]: call.args[1] for call in push.notify_user.await_args_list}
    assert pushes[50]["title"] == "3 новые заявки на товары"
    assert pushes[50]["url"] == "/procurement?from=push"
    assert pushes[60]["title"] == "Новая заявка на товары"
    assert pushes[60]["url"] == "/procurement/12?from=push"

    # Сокет-сигналы ушли по каждой заявке отдельно.
    assert [c.args for c in events.request_new.call_args_list] == [
        (11, [50]),
        (12, [50, 60]),
        (13, [50]),
    ]

    # Message-ID сводного письма записан во все три заявки компании 5.
    recorded = {call.args[0]: call.args[1] for call in repo.record_email_results.await_args_list}
    assert recorded[11] == [(5, "sent", None, "<batch@test>")]
    assert recorded[12] == [(5, "sent", None, "<batch@test>"), (6, "sent", None, "<single@test>")]
    assert recorded[13] == [(5, "sent", None, "<batch@test>")]


@pytest.mark.asyncio
async def test_notify_new_requests_email_failure_marks_all_claimed_and_keeps_push(repo, settings_repo, push, events):
    rows = {
        11: {**REQUEST_ROW, "id": 11, "text": "Люстра"},
        12: {**REQUEST_ROW, "id": 12, "text": "Бра"},
    }
    repo.get_request_notification.side_effect = lambda rid: rows[rid]
    repo.list_new_request_recipients.return_value = [RECIPIENTS[0]]

    n = ProcurementNotifier(MagicMock(), repo, settings_repo, push, events)
    with patch(
        "app.services.procurement_notifications.mail.send_procurement_new_requests",
        new=AsyncMock(side_effect=RuntimeError("smtp down")),
    ):
        await n.notify_new_requests([11, 12], signal_designer=False)

    push.notify_user.assert_awaited_once()
    recorded = {call.args[0]: call.args[1] for call in repo.record_email_results.await_args_list}
    assert recorded[11] == [(5, "failed", "RuntimeError: smtp down", None)]
    assert recorded[12] == [(5, "failed", "RuntimeError: smtp down", None)]


@pytest.mark.asyncio
async def test_notify_new_requests_single_id_delegates_to_single(notifier, repo, push, mail_new_request):
    assert await notifier.notify_new_requests([1], signal_designer=False) == 2
    assert mail_new_request.await_count == 2
    assert push.notify_user.await_count == 2
