"""feed_id с временем внутри, непрозрачный курсор, снимок в Redis."""
import json
from unittest.mock import AsyncMock

import pytest

from app.services.feed.session import (
    FeedSnapshot,
    InvalidCursor,
    decode_cursor,
    encode_cursor,
    feed_created_at_ms,
    load_snapshot,
    new_feed_id,
    save_snapshot,
    snapshot_key,
)


def test_feed_id_carries_creation_time():
    fid = new_feed_id(now_ms=1_757_500_000_000)
    assert feed_created_at_ms(fid) == 1_757_500_000_000


def test_feed_ids_are_unique():
    assert new_feed_id() != new_feed_id()


def test_feed_id_is_url_safe():
    fid = new_feed_id()
    assert all(ch in "0123456789abcdef-" for ch in fid)


def test_cursor_roundtrip():
    cursor = encode_cursor("19a2b3c4d5e-0123456789ab", "design", 40)
    assert ":" not in cursor and "=" not in cursor
    assert decode_cursor(cursor) == ("19a2b3c4d5e-0123456789ab", "design", 40)


@pytest.mark.parametrize("kind", ["category:42", "room:3@city:9", "recommended@city:1", "design"])
def test_cursor_roundtrip_keeps_kinds_with_colons(kind):
    """Ключ режима товарной ленты содержит двоеточия: курсор обязан вернуть его целиком."""
    cursor = encode_cursor("19a2b3c4d5e-0123456789ab", kind, 40)
    assert decode_cursor(cursor) == ("19a2b3c4d5e-0123456789ab", kind, 40)


@pytest.mark.parametrize("bad", ["", "not-base64!!", "Zm9v", "MTIzOmRlc2lnbjp4eXo"])
def test_decode_rejects_garbage(bad):
    with pytest.raises(InvalidCursor):
        decode_cursor(bad)


def test_decode_rejects_negative_offset():
    with pytest.raises(InvalidCursor):
        decode_cursor(encode_cursor("19a2b3c4d5e-0123456789ab", "design", -1))


def test_feed_created_at_rejects_foreign_format():
    with pytest.raises(ValueError):
        feed_created_at_ms("hello")


@pytest.mark.asyncio
async def test_snapshot_roundtrip_through_redis():
    store: dict[str, str] = {}
    redis = AsyncMock()
    redis.set = AsyncMock(side_effect=lambda k, v, ex=None: store.__setitem__(k, v))
    redis.get = AsyncMock(side_effect=lambda k: store.get(k))

    snap = FeedSnapshot(feed_id="abc-def", kind="design", algo="projects_v1",
                        ids=[3, 1, 2], device_id="dev-1", account_id=7)
    await save_snapshot(redis, snap, ttl_seconds=7200)

    redis.set.assert_awaited_once()
    assert redis.set.await_args.kwargs["ex"] == 7200
    assert snapshot_key("abc-def") in store
    assert json.loads(store[snapshot_key("abc-def")])["ids"] == [3, 1, 2]

    loaded = await load_snapshot(redis, "abc-def")
    assert loaded == snap


@pytest.mark.asyncio
async def test_load_snapshot_missing_or_broken_is_none():
    redis = AsyncMock()
    redis.get = AsyncMock(return_value=None)
    assert await load_snapshot(redis, "x") is None
    redis.get = AsyncMock(return_value="{not json")
    assert await load_snapshot(redis, "x") is None


@pytest.mark.asyncio
async def test_snapshot_roundtrip_keeps_entity_type():
    store: dict[str, str] = {}
    redis = AsyncMock()
    redis.set = AsyncMock(side_effect=lambda k, v, ex=None: store.__setitem__(k, v))
    redis.get = AsyncMock(side_effect=lambda k: store.get(k))
    snap = FeedSnapshot(feed_id="abc-def", kind="recommended", algo="products_v1",
                        ids=[1], device_id=None, account_id=None, entity_type="product")
    await save_snapshot(redis, snap, ttl_seconds=60)
    assert json.loads(store[snapshot_key("abc-def")])["entity_type"] == "product"
    assert await load_snapshot(redis, "abc-def") == snap


@pytest.mark.asyncio
async def test_legacy_snapshot_without_entity_type_loads():
    """Снимки, записанные до деплоя, поля не несут — они живы, пока не истёк TTL."""
    redis = AsyncMock()
    redis.get = AsyncMock(return_value=json.dumps({
        "feed_id": "abc-def", "kind": "design", "algo": "projects_v1", "ids": [3, 1],
        "device_id": None, "account_id": None,
    }))
    loaded = await load_snapshot(redis, "abc-def")
    assert loaded is not None and loaded.ids == [3, 1] and loaded.entity_type is None
