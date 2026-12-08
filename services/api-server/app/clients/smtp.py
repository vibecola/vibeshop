"""
SMTP-клиент (низкоуровневый транспорт).

Отправка писем через outbound-relay maddy по submission-порту 587 (STARTTLS).
Высокоуровневая логика (рендер шаблонов, конкретные письма) — в app/services/mail.py.

Использование:
    from app.clients.smtp import send_email

    await send_email(
        to="user@example.com",
        subject="Тема письма",
        html="<p>HTML-тело</p>",
        text="Текстовое тело (fallback)",
    )

Отправка устойчива к сбоям: при недоступности SMTP исключение логируется
и пробрасывается — вызывающий код (сервис) сам решает, критично это или нет.
Обычно письма шлются через asyncio.create_task() (fire-and-forget),
чтобы не блокировать ответ пользователю.
"""

import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

import aiosmtplib

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("clients.smtp")


def tls_context() -> ssl.SSLContext | None:
    """SSL-контекст для STARTTLS (и для IMAPS того же maddy, `clients/bounce_mailbox.py`).

    Если SMTP_TLS_VERIFY=False — контекст без проверки сертификата (для
    внутреннего relay maddy с self-signed сертификатом). Иначе None —
    aiosmtplib использует дефолтный контекст с полной проверкой.
    """
    if settings.SMTP_TLS_VERIFY:
        return None
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _build_message(
    *,
    to: str,
    subject: str,
    html: str,
    text: str | None = None,
) -> EmailMessage:
    """Собирает MIME-сообщение с HTML и текстовым (fallback) телом."""
    msg = EmailMessage()
    msg["From"] = formataddr((settings.SMTP_FROM_NAME, settings.SMTP_FROM))
    msg["To"] = to
    # Пользовательский текст может быть многострочным; заголовок всегда однострочный.
    msg["Subject"] = " ".join(subject.splitlines())
    # Message-ID ставим сами, а не отдаём maddy: письмо-отказ (DSN) возвращает заголовки
    # исходного письма, и только по нашему Message-ID отказ находит, какое письмо отскочило.
    # Домен — домен отправителя, как требует RFC 5322.
    msg["Message-ID"] = make_msgid(domain=settings.SMTP_FROM.rpartition("@")[2] or None)
    msg["Date"] = formatdate(localtime=False, usegmt=True)

    # Текстовая версия — обязательна для корректного multipart/alternative
    # и для почтовиков без HTML. Если не передана — простая заглушка.
    msg.set_content(text or "Для просмотра письма используйте почтовый клиент с поддержкой HTML.")
    msg.add_alternative(html, subtype="html")
    return msg


async def send_email(
    *,
    to: str,
    subject: str,
    html: str,
    text: str | None = None,
) -> str | None:
    """
    Отправляет письмо через SMTP-relay. Возвращает Message-ID письма (None — SMTP выключен).

    Args:
        to: адрес получателя
        subject: тема
        html: HTML-тело
        text: текстовое тело (fallback); если None — подставляется заглушка

    Raises:
        aiosmtplib.SMTPException: при ошибке отправки (логируется перед пробросом)
    """
    if not settings.smtp_enabled:
        logger.warning(f"SMTP отключён (SMTP_HOST пуст) — письмо не отправлено | to={to}")
        return None

    message = _build_message(to=to, subject=subject, html=html, text=text)

    try:
        await aiosmtplib.send(
            message,
            hostname=settings.SMTP_HOST,
            port=settings.SMTP_PORT,
            username=settings.SMTP_USER or None,
            password=settings.SMTP_PASSWORD or None,
            start_tls=settings.SMTP_STARTTLS,
            tls_context=tls_context(),
            timeout=settings.SMTP_TIMEOUT,
        )
        logger.info(f"Письмо отправлено | to={to} subject={subject!r} message_id={message['Message-ID']}")
    except aiosmtplib.SMTPException as e:
        logger.error(f"Ошибка отправки письма | to={to} subject={subject!r} error={e}")
        raise
    return message["Message-ID"]
