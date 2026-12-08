"""Юнит-тесты продюсера аналитики (роутинг стримов и валидация тела).

Проверяют чистую логику `_stream_and_fields`, словари роутинга/allowlist и
pydantic-валидацию `TrackRequest` — без Redis, HMAC и сети.
"""

import json
import types
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from app.routers.analytics import (
    _ACTION_ENTITY_ALLOWLIST,
    _ACTION_STREAM,
    _CART_DEDUP_TTL_SECONDS,
    TrackRequest,
    _cart_seen_key,
    _stream_and_fields,
    track,
)
from app.utils.rate_limit import limiter

DEVICE_ID = "11111111-1111-1111-1111-111111111111"


def test_view_routes_by_entity_type_no_action_field():
    body = TrackRequest(
        action="view", entity_type="product", entity_id=101,
        device_id=DEVICE_ID, source="search",
    )
    stream, fields = _stream_and_fields(body, user_id=None)

    assert stream == "analytics:product_view"
    # для view action/entity_type зашиты в имя стрима — в payload их нет
    assert "action" not in fields
    assert "entity_type" not in fields
    assert fields["entity_id"] == "101"
    assert fields["device_id"] == DEVICE_ID
    assert fields["source"] == "search"
    assert "ts" in fields
    assert "user_id" not in fields


def test_contacts_click_payload_carries_action_entity_and_attributes():
    body = TrackRequest(
        action="contacts_click", entity_type="company", entity_id=22,
        attributes={"contact_method": "email", "contact_action": "copy"},
    )
    stream, fields = _stream_and_fields(body, user_id=7)

    assert stream == "analytics:contacts_click"
    assert fields["action"] == "contacts_click"
    assert fields["entity_type"] == "company"
    assert fields["user_id"] == "7"
    assert json.loads(fields["attributes"]) == {
        "contact_method": "email",
        "contact_action": "copy",
    }


@pytest.mark.parametrize(
    "action,expected_stream",
    [
        ("favorite_added", "analytics:favorite"),
        ("favorite_removed", "analytics:favorite"),
        ("add_to_cart", "analytics:cart"),
        ("remove_from_cart", "analytics:cart"),
        ("share", "analytics:share"),
    ],
)
def test_non_view_actions_route_to_family_stream(action, expected_stream):
    body = TrackRequest(action=action, entity_type="product", entity_id=5)
    stream, fields = _stream_and_fields(body, user_id=None)

    assert stream == expected_stream
    assert fields["action"] == action
    assert fields["entity_type"] == "product"
    # продюсерский словарь и роутер согласованы
    assert _ACTION_STREAM[action] == expected_stream


def test_share_routes_for_video_post_too():
    # share — единственное действие, для которого video_post валиден в /track
    # (открыть карточку видео здесь нельзя — см. test_view_excludes_video_post).
    body = TrackRequest(
        action="share", entity_type="video_post", entity_id=9,
        attributes={"share_channel": "telegram"},
    )
    stream, fields = _stream_and_fields(body, user_id=None)

    assert stream == "analytics:share"
    assert fields["action"] == "share"
    assert fields["entity_type"] == "video_post"
    assert json.loads(fields["attributes"]) == {"share_channel": "telegram"}


def test_no_source_no_attributes_fields_omitted():
    body = TrackRequest(action="view", entity_type="project", entity_id=3)
    _, fields = _stream_and_fields(body, user_id=None)
    assert "source" not in fields
    assert "attributes" not in fields
    assert "device_id" not in fields


def test_allowlist_restricts_everything_except_share():
    assert _ACTION_ENTITY_ALLOWLIST["add_to_cart"] == frozenset({"product"})
    assert _ACTION_ENTITY_ALLOWLIST["remove_from_cart"] == frozenset({"product"})
    assert _ACTION_ENTITY_ALLOWLIST["contacts_click"] == frozenset(
        {"company", "specialist"}
    )
    # share без ограничений — поделиться можно чем угодно, включая video_post
    assert "share" not in _ACTION_ENTITY_ALLOWLIST


def test_view_excludes_video_post():
    # Открытие карточки видео — не то же самое, что просмотр (антинакрутка,
    # пороги досмотра живут в /video-views). video_post разрешён в EntityType
    # только ради share, и без этой записи он тихо стал бы валиден и для view.
    assert "video_post" not in _ACTION_ENTITY_ALLOWLIST["view"]
    assert _ACTION_ENTITY_ALLOWLIST["view"] == frozenset(
        {"product", "company", "specialist", "project", "article"}
    )


def test_article_can_only_be_viewed_not_favorited():
    """Статью нельзя положить в избранное — такой функции нет.

    Без явной записи в allowlist событие проехало бы как валидное: отсутствие
    action в словаре значит «разрешены все entity_type».
    """
    for action in ("favorite_added", "favorite_removed"):
        assert "article" not in _ACTION_ENTITY_ALLOWLIST[action]
        # четыре прежних типа при этом по-прежнему разрешены
        assert _ACTION_ENTITY_ALLOWLIST[action] == frozenset(
            {"product", "company", "specialist", "project"}
        )


def test_article_view_routes_to_own_stream():
    body = TrackRequest(
        action="view", entity_type="article", entity_id=77,
        device_id=DEVICE_ID, source="feed",
    )
    stream, fields = _stream_and_fields(body, user_id=7)

    assert stream == "analytics:article_view"
    # entity_type зашит в имя стрима, как у остальных просмотров
    assert "entity_type" not in fields
    assert "action" not in fields
    assert fields["entity_id"] == "77"
    assert fields["device_id"] == DEVICE_ID
    assert fields["user_id"] == "7"
    assert fields["source"] == "feed"


def test_source_max_length_255():
    # 255 символов — ок
    TrackRequest(action="view", entity_type="product", entity_id=1, source="x" * 255)
    # 256 — отклоняется
    with pytest.raises(ValidationError):
        TrackRequest(
            action="view", entity_type="product", entity_id=1, source="x" * 256
        )


def test_attributes_rejects_nested_values():
    # attributes — только плоские скаляры; вложенный объект → 422
    with pytest.raises(ValidationError):
        TrackRequest(
            action="contacts_click", entity_type="company", entity_id=1,
            attributes={"related": {"nested": 1}},
        )


def test_unknown_action_rejected():
    with pytest.raises(ValidationError):
        TrackRequest(action="hack", entity_type="product", entity_id=1)


def test_position_rides_in_attributes():
    """Позиция в выдаче на момент открытия: из неё в дневном агрегате
    складывается средняя (миграция 016). Восстановить задним числом нечем —
    выдачу строит Typesense на клиенте, и нигде она не сохраняется."""
    body = TrackRequest(
        action="view", entity_type="product", entity_id=1, source="search", position=12
    )
    _, fields = _stream_and_fields(body, user_id=None)

    assert json.loads(fields["attributes"])["position"] == 12


def test_position_is_numbered_from_one():
    """Ноль запрещён валидацией: в агрегате отсутствие поля неотличимо от нуля,
    и нулевая нумерация превратила бы «позиции нет» в «первое место»."""
    with pytest.raises(ValidationError):
        TrackRequest(action="view", entity_type="product", entity_id=1, position=0)


def test_contact_method_is_normalized_to_the_closed_list():
    """Значение уезжает в первичный ключ вечной таблицы breakdown_daily —
    произвольная строка заводила бы там по строке на событие."""
    body = TrackRequest(
        action="contacts_click", entity_type="specialist", entity_id=5,
        attributes={"contact_method": "PHONE", "contact_action": "call"},
    )
    _, fields = _stream_and_fields(body, user_id=None)

    attributes = json.loads(fields["attributes"])
    assert attributes["contact_method"] == "phone"
    assert attributes["contact_action"] == "call"


def test_account_id_rides_in_attributes_not_in_user_id():
    """У мобильного трафика колонка user_id почти всегда пуста: там id из mydb,
    а зритель приходит из customer.oauth_accounts."""
    body = TrackRequest(action="view", entity_type="product", entity_id=1)
    _, fields = _stream_and_fields(body, user_id=None, account_id=42)

    assert "user_id" not in fields
    assert json.loads(fields["attributes"])["account_id"] == 42


# --- Дедуп корзины (_CART_DEDUP_TTL_SECONDS) -------------------------------------
#
# Здесь тесты вызывают саму корутину `track` с подменёнными зависимостями —
# без HMAC и сети, но с проверкой того, что именно ушло (или не ушло) в Redis.


@pytest.fixture(autouse=True)
def _disable_rate_limiter(monkeypatch):
    """`track` обёрнут @limiter.limit — с включённым лимитером slowapi требует
    настоящий starlette Request. Тестам дедупа нужна только логика ручки."""
    monkeypatch.setattr(limiter, "enabled", False)


def _fake_request():
    return types.SimpleNamespace(headers={})


def _fake_redis(*, set_nx=True):
    redis = types.SimpleNamespace()
    redis.set_nx = AsyncMock(return_value=set_nx)
    redis.delete = AsyncMock()
    redis.xadd = AsyncMock()
    return redis


async def _run_track(body, redis):
    await track(
        request=_fake_request(),
        body=body,
        redis=redis,
        _=None,
        current_user=None,
        mobile_session=None,
    )


def test_cart_seen_key_shape():
    key = _cart_seen_key(DEVICE_ID, 101)
    assert key == f"analytics:cart:seen:{DEVICE_ID}:101"


@pytest.mark.asyncio
async def test_add_to_cart_first_time_is_published():
    redis = _fake_redis(set_nx=True)
    body = TrackRequest(
        action="add_to_cart", entity_type="product", entity_id=101,
        device_id=DEVICE_ID, source="share",
    )

    await _run_track(body, redis)

    redis.set_nx.assert_awaited_once()
    args, kwargs = redis.set_nx.call_args
    assert args[0] == f"analytics:cart:seen:{DEVICE_ID}:101"
    assert kwargs.get("ex", args[2] if len(args) > 2 else None) == _CART_DEDUP_TTL_SECONDS
    redis.xadd.assert_awaited_once()


@pytest.mark.asyncio
async def test_add_to_cart_repeat_in_window_is_dropped():
    redis = _fake_redis(set_nx=False)
    body = TrackRequest(
        action="add_to_cart", entity_type="product", entity_id=101,
        device_id=DEVICE_ID, source="share",
    )

    await _run_track(body, redis)

    redis.xadd.assert_not_awaited()


@pytest.mark.asyncio
async def test_remove_from_cart_clears_key_and_still_publishes():
    redis = _fake_redis()
    body = TrackRequest(
        action="remove_from_cart", entity_type="product", entity_id=101,
        device_id=DEVICE_ID,
    )

    await _run_track(body, redis)

    redis.delete.assert_awaited_once_with(f"analytics:cart:seen:{DEVICE_ID}:101")
    redis.set_nx.assert_not_awaited()
    redis.xadd.assert_awaited_once()


@pytest.mark.asyncio
async def test_add_to_cart_without_device_id_is_not_deduped():
    redis = _fake_redis()
    body = TrackRequest(
        action="add_to_cart", entity_type="product", entity_id=101, source="share",
    )

    await _run_track(body, redis)

    redis.set_nx.assert_not_awaited()
    redis.xadd.assert_awaited_once()
