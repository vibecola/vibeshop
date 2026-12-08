"""Разбор писем-отказов доставки (DSN, RFC 3464).

Письмо уходит в maddy, тот сразу отвечает «принял», а доставка идёт позже из его очереди.
Если сервер получателя отказал, maddy (или сам сервер получателя, если он сначала принял)
шлёт на адрес отправителя письмо-отказ: `multipart/report; report-type=delivery-status` с
частью `message/delivery-status` (кому, итог, код) и заголовками исходного письма
(`message/rfc822-headers` у maddy, `text/rfc822-headers` или целое `message/rfc822` у
других). Из заголовков берётся наш Message-ID — по нему отказ находит, какое письмо
отскочило.

Формат сверен с настоящими отказами maddy из ящика noreply@ на проде (2026-11-13): код
статуса там почти всегда `5.0.0`, а причина только в тексте ответа сервера получателя
(«User unknown», «Domain does not accept email (null MX)»), поэтому причина ищется и по
тексту. Дата отказа — `Last-Attempt-Date`, а не время разбора: ящик читается и через
месяцы, и старый отказ не должен выглядеть свежим.

Функции здесь чистые: на входе байты письма, на выходе данные. Ящик и база — в
`services/email_bounces.py`.
"""

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from email import message_from_bytes
from email.message import Message
from email.parser import HeaderParser
from email.utils import parsedate_to_datetime

# Причина по коду статуса (RFC 3463), если код конкретный, иначе по тексту ответа. maddy
# почти всегда пишет общий 5.0.0 или 4.0.0, и тогда говорит только текст. Порядок важен:
# первый совпавший.
_REASONS_BY_STATUS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"^5\.1\.(1|6|10)$"), "такого почтового ящика нет"),
    (re.compile(r"^[45]\.2\.2$"), "почтовый ящик переполнен"),
    (re.compile(r"^5\.2\.1$"), "почтовый ящик отключён"),
    (re.compile(r"^5\.(1\.2|4\.4)$"), "почтовый домен не принимает письма"),
)
_REASONS_BY_TEXT: tuple[tuple[re.Pattern, str], ...] = (
    # Домен раньше ящика: «domain not found» не должно прочитаться как «ящика нет».
    # «MX lookup error» на проде — опечатки в домене: mail.ry, gmail.con.
    (
        re.compile(
            r"null MX|does not accept (e-?)?mail|domain .*not in use|no such domain|domain not found"
            r"|host (or domain name )?not found|no MX|MX lookup",
            re.I,
        ),
        "почтовый домен не принимает письма",
    ),
    (re.compile(r"spam", re.I), "сервер получателя принял письмо за спам"),
    (
        re.compile(r"(account|mailbox|user) (is )?disabled", re.I),
        "почтовый ящик отключён — проверьте его или укажите другую почту",
    ),
    (
        re.compile(
            r"user unknown|no such user|unknown user|does not exist|mailbox unavailable"
            r"|(user|mailbox|recipient|account) not found",
            re.I,
        ),
        "такого почтового ящика нет",
    ),
    (re.compile(r"quota|mailbox (is )?full|out of storage|storage space", re.I), "почтовый ящик переполнен"),
)
_DEFAULT_REASON = "почтовый сервер получателя отказал"


@dataclass(frozen=True)
class Bounce:
    source_key: str  # уникален для пары «отказ × получатель»: повторный разбор не пишет дубль
    recipient: str
    message_id: str | None  # Message-ID исходного письма, если отказ его вернул
    status: str | None  # «5.1.1»
    diagnostic: str | None  # ответ сервера получателя как есть, для админки
    permanent: bool  # окончательный отказ; отложенные («delayed») сюда не попадают вовсе
    bounced_at: datetime | None = None  # когда сервер отказал; None — неизвестно, ставится время разбора


def bounce_reason(status: str | None, diagnostic: str | None) -> str:
    """Причина отказа по-русски, для кабинета и админки."""
    status = (status or "").strip()
    for pattern, reason in _REASONS_BY_STATUS:
        if pattern.match(status):
            return reason
    for pattern, reason in _REASONS_BY_TEXT:
        if pattern.search(diagnostic or ""):
            return reason
    return _DEFAULT_REASON


def _clean(value: object) -> str | None:
    """Значение поля DSN без переносов строк и лишних пробелов."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text or None


def _address(value: object) -> str | None:
    """`rfc822; a@b.ru` → `a@b.ru`. Тип адреса отбрасывается, адрес в нижнем регистре."""
    text = _clean(value)
    if not text:
        return None
    address = text.split(";", 1)[-1].strip().strip("<>").strip()
    return address.lower() if "@" in address else None


def _diagnostic(value: object) -> str | None:
    """`smtp; 550 5.1.1 ...` → `550 5.1.1 ...`."""
    text = _clean(value)
    if text and ";" in text.split(" ", 1)[0]:
        text = text.split(";", 1)[1].strip()
    return text[:1000] if text else None


def _date(value: object) -> datetime | None:
    try:
        parsed = parsedate_to_datetime(str(value)) if value else None
    except (TypeError, ValueError):
        return None
    return parsed if parsed is not None and parsed.tzinfo is not None else None


# Части, в которых отказ возвращает исходное письмо или его заголовки. Python разбирает
# message/* во вложенное письмо, text/rfc822-headers — нет.
_ORIGINAL_PARTS = ("message/rfc822-headers", "message/rfc822", "message/global-headers", "message/global")


def _original_message_id(report: Message) -> str | None:
    for part in report.walk():
        content_type = part.get_content_type()
        if content_type == "text/rfc822-headers":
            payload = part.get_payload(decode=True) or b""
            headers = HeaderParser().parsestr(payload.decode("utf-8", errors="replace"), headersonly=True)
            if headers.get("Message-ID"):
                return _clean(headers["Message-ID"])
        elif content_type in _ORIGINAL_PARTS:
            inner = part.get_payload()
            original = inner[0] if isinstance(inner, list) and inner else None
            if isinstance(original, Message) and original.get("Message-ID"):
                return _clean(original["Message-ID"])
    return None


def parse_bounce(raw: bytes) -> list[Bounce] | None:
    """Отказы из письма. None — это не DSN (ответ человека, спам), такое пропускается.

    Пустой список — DSN без проваленных получателей (например, «доставлено» или «отложено»
    с `Action: delayed`, который не итог).
    """
    message = message_from_bytes(raw)
    if message.get_content_type() != "multipart/report":
        return None
    if (message.get_param("report-type") or "").lower() != "delivery-status":
        return None

    status_part = next((p for p in message.walk() if p.get_content_type() == "message/delivery-status"), None)
    if status_part is None:
        return None
    blocks = status_part.get_payload()
    if not isinstance(blocks, list):
        return None

    report_key = _clean(message.get("Message-ID")) or hashlib.sha256(raw).hexdigest()
    original_id = _original_message_id(message)
    # Дата отказа: у получателя, у письма целиком (maddy пишет её туда), у самого DSN.
    report_date = next(
        (d for d in (_date(b.get("Last-Attempt-Date")) for b in blocks if isinstance(b, Message)) if d), None
    ) or _date(message.get("Date"))
    bounces = []
    for block in blocks:
        if not isinstance(block, Message):
            continue
        recipient = _address(block.get("Final-Recipient")) or _address(block.get("Original-Recipient"))
        if recipient is None:
            continue  # поля письма целиком (Reporting-MTA), а не получателя
        action = (_clean(block.get("Action")) or "").lower()
        status = _clean(block.get("Status"))
        # Итог — `Action: failed`, а не код: maddy, сдавшись после повторов, оставляет
        # временный 4.0.0 («ящик переполнен» у Gmail), но письмо уже не дойдёт.
        failed = action == "failed" or (not action and (status or "").startswith("5"))
        if not failed:
            continue
        bounces.append(
            Bounce(
                source_key=f"{report_key}:{recipient}",
                recipient=recipient,
                message_id=original_id,
                status=status,
                diagnostic=_diagnostic(block.get("Diagnostic-Code")),
                permanent=True,
                bounced_at=_date(block.get("Last-Attempt-Date")) or report_date,
            )
        )
    return bounces
