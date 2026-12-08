"""Сессия ранжирования: feed_id, курсор, снимок порядка в Redis.

feed_id = "<время создания в мс, hex>-<12 hex случайных>". Время внутри id
нужно, чтобы при потерянном снимке (Redis упал или ключ истёк) отличить
«пересобрать от сида» (ленте меньше TTL) от «410, откройте заново».
Он же — сид для перемешивания: разные люди получают разные id, значит разный
порядок внутри окон.

Курсор непрозрачный: base64url без padding от "feed_id:kind:offset". kind едет
в курсоре, а не только в снимке, иначе без снимка нечего пересобирать.

Снимок — JSON под ключом feed:<feed_id> с TTL. Redis здесь кэш, а не условие:
ошибки глотает SafeRedis, а движок умеет пересчитать порядок от сида.

Ключ общий для всех лент, поэтому снимок несёт entity_type своей ленты. Снимок
без поля записан до его появления: он читается с None, и движок его принимает.
"""
from __future__ import annotations

import base64
import binascii
import json
import secrets
import time
from dataclasses import asdict, dataclass

from app.redis import SafeRedis

_RANDOM_HEX = 12


class InvalidCursor(ValueError):
    """Курсор не наш или повреждён."""


def new_feed_id(now_ms: int | None = None) -> str:
    ms = int(time.time() * 1000) if now_ms is None else now_ms
    return f"{ms:x}-{secrets.token_hex(_RANDOM_HEX // 2)}"


def feed_created_at_ms(feed_id: str) -> int:
    head, sep, tail = feed_id.partition("-")
    if not sep or len(tail) != _RANDOM_HEX or not head:
        raise ValueError("feed_id чужого формата")
    return int(head, 16)


def encode_cursor(feed_id: str, kind: str, offset: int) -> str:
    raw = f"{feed_id}:{kind}:{offset}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[str, str, int]:
    if not cursor:
        raise InvalidCursor("пустой курсор")
    padded = cursor + "=" * (-len(cursor) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded).decode()
    except (binascii.Error, UnicodeDecodeError) as e:
        raise InvalidCursor("курсор не декодируется") from e
    # feed_id отрезается слева (в нём двоеточий не бывает), смещение — справа
    # (это число), всё между ними — kind. Ключ режима товарной ленты сам
    # содержит двоеточия (category:42, room:7, recommended@city:1), и разбор
    # по split(":") отвергал вторую страницу любой ленты, кроме голой подборки.
    feed_id, sep, rest = raw.partition(":")
    kind, sep2, offset_raw = rest.rpartition(":")
    if not sep or not sep2:
        raise InvalidCursor("курсор чужого формата")
    try:
        feed_created_at_ms(feed_id)
        offset = int(offset_raw)
    except ValueError as e:
        raise InvalidCursor("курсор чужого формата") from e
    if offset < 0 or not kind:
        raise InvalidCursor("курсор чужого формата")
    return feed_id, kind, offset


@dataclass(frozen=True)
class FeedSnapshot:
    feed_id: str
    kind: str
    algo: str
    ids: list[int]
    device_id: str | None
    account_id: int | None
    entity_type: str | None = None


def snapshot_key(feed_id: str) -> str:
    return f"feed:{feed_id}"


async def save_snapshot(redis: SafeRedis, snapshot: FeedSnapshot, ttl_seconds: int) -> None:
    await redis.set(snapshot_key(snapshot.feed_id), json.dumps(asdict(snapshot)), ex=ttl_seconds)


async def load_snapshot(redis: SafeRedis, feed_id: str) -> FeedSnapshot | None:
    raw = await redis.get(snapshot_key(feed_id))
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return FeedSnapshot(
            feed_id=str(data["feed_id"]),
            kind=str(data["kind"]),
            algo=str(data["algo"]),
            ids=[int(x) for x in data["ids"]],
            device_id=data.get("device_id"),
            account_id=data.get("account_id"),
            entity_type=data.get("entity_type"),
        )
    except (ValueError, KeyError, TypeError):
        return None
