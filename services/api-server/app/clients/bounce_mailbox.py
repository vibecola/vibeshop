"""Ящик отправителя на maddy по IMAPS: оттуда читаются письма-отказы (DSN).

Логин и TLS — те же, что у отправки (`clients/smtp.py`): maddy держит пароли одной
таблицей для submission и IMAP, а внутри сети mailnet ходит по самоподписанному
сертификату. `imaplib` синхронный, поэтому каждый заход — `asyncio.to_thread`; заход
открывает своё соединение и закрывает его, держать IMAP-сессию между проходами незачем.

Письма не удаляются, а помечаются прочитанными: разобранный отказ остаётся в ящике, и
его можно посмотреть глазами. Читается только `UNSEEN`, поэтому каждое письмо проходит
разбор один раз — если его не пометили (упала база), следующий проход возьмёт его снова.
"""

import asyncio
import imaplib

from app.clients.smtp import tls_context
from app.config import settings

_TIMEOUT_SECONDS = 20


def _connect() -> imaplib.IMAP4_SSL:
    context = tls_context()
    client = imaplib.IMAP4_SSL(
        settings.SMTP_HOST,
        settings.BOUNCE_IMAP_PORT,
        ssl_context=context,
        timeout=_TIMEOUT_SECONDS,
    )
    client.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
    client.select("INBOX")
    return client


def _close(client: imaplib.IMAP4_SSL) -> None:
    try:
        client.close()
    finally:
        client.logout()


def _fetch_unseen(limit: int) -> list[tuple[bytes, bytes]]:
    client = _connect()
    try:
        status, data = client.uid("SEARCH", None, "UNSEEN")
        if status != "OK" or not data or not data[0]:
            return []
        messages = []
        for uid in data[0].split()[:limit]:
            # PEEK: чтение само по себе не ставит \Seen — отметка только после записи в базу.
            status, parts = client.uid("FETCH", uid, "(BODY.PEEK[])")
            if status != "OK":
                continue
            raw = next((p[1] for p in parts if isinstance(p, tuple) and len(p) == 2), None)
            if raw:
                messages.append((uid, raw))
        return messages
    finally:
        _close(client)


def _mark_seen(uids: list[bytes]) -> None:
    if not uids:
        return
    client = _connect()
    try:
        client.uid("STORE", b",".join(uids), "+FLAGS", "(\\Seen)")
    finally:
        _close(client)


async def fetch_unseen(limit: int) -> list[tuple[bytes, bytes]]:
    """Непрочитанные письма ящика: `(uid, тело целиком)`, не больше `limit`."""
    return await asyncio.to_thread(_fetch_unseen, limit)


async def mark_seen(uids: list[bytes]) -> None:
    await asyncio.to_thread(_mark_seen, uids)
