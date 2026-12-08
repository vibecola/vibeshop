"""Разбор писем-отказов (DSN): по ним кабинет и админка узнают, что письмо не дошло."""

from datetime import UTC, datetime

from app.utils.dsn import bounce_reason, parse_bounce

# Так отказ выглядит у maddy — сверено с настоящими отказами из ящика noreply@ на проде
# (адреса и id здесь выдуманные): код 5.0.0, причина только в тексте, дата — в блоке письма
# целиком, а заголовки исходного письма — частью message/rfc822-headers.
MADDY_DSN = b"""From: MAILER-DAEMON@erablaga.ru
To: noreply@erablaga.ru
Subject: Undelivered Mail Returned to Sender
Date: Sun, 8 Nov 2026 17:31:59 +0000
Message-ID: <dsn-1@erablaga.ru>
MIME-Version: 1.0
Content-Type: multipart/report; report-type=delivery-status; boundary="B"

--B
Content-Type: text/plain

This is the mail delivery system at mail.erablaga.ru.

--B
Content-Type: message/delivery-status

Reporting-MTA: dns; mail.erablaga.ru
X-Maddy-Sender: rfc822; noreply@erablaga.ru
X-Maddy-Msgid: 653dcfa3
Arrival-Date: Sun, 8 Nov 2026 17:31:56 +0000
Last-Attempt-Date: Sun, 8 Nov 2026 17:31:56 +0000

Final-Recipient: rfc822; Shop@Example.ru
Action: failed
Status: 5.0.0
Diagnostic-Code: smtp; 550 5.0.0 MX.example.ru. said: <shop@example.ru>...
 User unknown

--B
Content-Transfer-Encoding: 8bit
Content-Type: message/rfc822-headers
Content-Description: Undelivered message header

DKIM-Signature: a=rsa-sha256; d=erablaga.ru;
 h=Subject:From:To:Date:Message-Id
Date: Sun, 8 Nov 2026 17:31:55 +0000
Message-Id: <178.42.1@erablaga.ru>
From: noreply@erablaga.ru
To: shop@example.ru
Subject: test
MIME-Version: 1.0
Content-Type: multipart/alternative; boundary="inner"

--B--
"""

# Сервер получателя, который сначала принял письмо: возвращает его целиком (message/rfc822).
REMOTE_DSN = b"""\
From: mailer-daemon@yandex.ru
To: noreply@erablaga.ru
Message-ID: <remote-7@yandex.ru>
MIME-Version: 1.0
Content-Type: multipart/report; report-type="delivery-status"; boundary="X"

--X
Content-Type: text/plain

Message was not delivered.

--X
Content-Type: message/delivery-status

Reporting-MTA: dns; mx.yandex.ru

Final-Recipient: rfc822; full@yandex.ru
Original-Recipient: rfc822; full@yandex.ru
Action: failed
Status: 5.2.2
Diagnostic-Code: smtp; 552 5.2.2 Mailbox size limit exceeded

Final-Recipient: rfc822; ok@yandex.ru
Action: delivered
Status: 2.0.0

--X
Content-Type: message/rfc822

From: noreply@erablaga.ru
To: full@yandex.ru
Message-ID: <178.43.2@erablaga.ru>
Subject: hi

body
--X--
"""


def test_maddy_dsn_gives_recipient_status_and_our_message_id():
    [bounce] = parse_bounce(MADDY_DSN)
    assert bounce.recipient == "shop@example.ru"  # адрес в нижнем регистре: по нему ищется пользователь
    assert bounce.message_id == "<178.42.1@erablaga.ru>"
    assert bounce.status == "5.0.0" and bounce.permanent
    # Сложенная строка склеена, префикс типа отброшен.
    assert bounce.diagnostic == "550 5.0.0 MX.example.ru. said: <shop@example.ru>... User unknown"
    assert bounce.source_key == "<dsn-1@erablaga.ru>:shop@example.ru"
    # Код 5.0.0 причину не называет — она находится по тексту ответа.
    assert bounce_reason(bounce.status, bounce.diagnostic) == "такого почтового ящика нет"
    # Время отказа из самого письма: старый отказ, разобранный сегодня, не становится свежим.
    assert bounce.bounced_at == datetime(2026, 11, 8, 17, 31, 56, tzinfo=UTC)


def test_remote_dsn_with_whole_message_takes_only_failed_recipients():
    [bounce] = parse_bounce(REMOTE_DSN)
    assert bounce.recipient == "full@yandex.ru"
    assert bounce.message_id == "<178.43.2@erablaga.ru>"
    assert bounce_reason(bounce.status, bounce.diagnostic) == "почтовый ящик переполнен"


def test_given_up_with_temporary_code_is_still_a_bounce():
    """maddy сдался после повторов: код временный, но письмо уже не дойдёт."""
    raw = MADDY_DSN.replace(b"Status: 5.0.0", b"Status: 4.0.0")
    [bounce] = parse_bounce(raw)
    assert bounce.permanent and bounce.status == "4.0.0"


def test_delayed_is_not_a_bounce():
    raw = MADDY_DSN.replace(b"Action: failed", b"Action: delayed").replace(b"Status: 5.0.0", b"Status: 4.4.1")
    assert parse_bounce(raw) == []


def test_ordinary_mail_is_not_a_dsn():
    assert parse_bounce(b"From: a@b\r\nTo: noreply@erablaga.ru\r\nSubject: hi\r\n\r\nhello") is None
    other_report = MADDY_DSN.replace(b"report-type=delivery-status", b"report-type=disposition-notification")
    assert parse_bounce(other_report) is None


def test_dsn_without_its_own_message_id_still_has_a_stable_key():
    raw = MADDY_DSN.replace(b"Message-ID: <dsn-1@erablaga.ru>\n", b"")
    first, second = parse_bounce(raw), parse_bounce(raw)
    assert first[0].source_key == second[0].source_key


def test_reasons_by_status_then_by_text():
    assert bounce_reason("5.1.1", None) == "такого почтового ящика нет"
    assert bounce_reason("5.4.4", None) == "почтовый домен не принимает письма"
    assert bounce_reason(None, "550 No such user here") == "такого почтового ящика нет"
    assert bounce_reason("5.0.0", "550 Host or domain name not found") == "почтовый домен не принимает письма"
    assert bounce_reason("5.0.0", "550 Recipient not found") == "такого почтового ящика нет"
    assert bounce_reason("5.0.0", "550 Over quota") == "почтовый ящик переполнен"
    assert bounce_reason("5.0.0", "550 go away") == "почтовый сервер получателя отказал"
    # Тексты настоящих отказов maddy на проде (ящик noreply@, 2026-11-13).
    assert bounce_reason("5.0.0", "554 5.0.0 MX lookup error") == "почтовый домен не принимает письма"
    assert bounce_reason("4.0.0", "452 4.0.0 gmail-smtp-in.l.google.com. said: The recipient's inbox is out "
                         "of storage space.") == "почтовый ящик переполнен"
    assert bounce_reason("5.0.0", "554 5.0.0 mx.yandex.ru. said: Message rejected under suspicion of SPAM") == (
        "сервер получателя принял письмо за спам"
    )
    assert bounce_reason("5.0.0", "550 5.0.0 mx.yandex.ru. said: No such user!") == "такого почтового ящика нет"
    assert bounce_reason("5.0.0", "556 5.0.0 Domain does not accept email (null MX)") == (
        "почтовый домен не принимает письма"
    )
    assert bounce_reason("5.0.0", "550 5.0.0 void.blackhole.mx. said: This domain is not in use and does not "
                         "accept mail") == "почтовый домен не принимает письма"


def test_text_rfc822_headers_still_gives_message_id():
    raw = MADDY_DSN.replace(b"Content-Type: message/rfc822-headers", b"Content-Type: text/rfc822-headers")
    assert parse_bounce(raw)[0].message_id == "<178.42.1@erablaga.ru>"


def test_disabled_account_reason_is_understandable():
    diagnostic = (
        "550 5.0.0 emx.mail.ru. said: Message was not accepted -- invalid mailbox. "
        "Local mailbox maria@marandmebel.ru is unavailable: account is disabled"
    )
    assert bounce_reason("5.0.0", diagnostic) == (
        "почтовый ящик отключён — проверьте его или укажите другую почту"
    )


def test_without_dates_bounce_time_is_left_to_the_database():
    raw = MADDY_DSN.replace(b"Last-Attempt-Date", b"X-Last").replace(b"Date: Sun, 8 Nov 2026 17:31:59 +0000\n", b"")
    assert parse_bounce(raw)[0].bounced_at is None
