"""Ключ режима выдачи: кодирование, разбор, отказы; модель карточки ленты."""
import pytest

from app.models.feed_products import (
    FeedProductItem,
    ProductScope,
    ProductsFeedResponse,
    ScopeKey,
)


@pytest.mark.parametrize("key,raw", [
    (ScopeKey(ProductScope.RECOMMENDED), "recommended"),
    (ScopeKey(ProductScope.RECOMMENDED, city_id=1), "recommended@city:1"),
    (ScopeKey(ProductScope.CATEGORY, 42), "category:42"),
    (ScopeKey(ProductScope.CATEGORY, 42, 7), "category:42@city:7"),
    (ScopeKey(ProductScope.ROOM, 3, 1), "room:3@city:1"),
    (ScopeKey(ProductScope.RECOMMENDED, discount_only=True), "recommended@discount"),
    (ScopeKey(ProductScope.CATEGORY, 42, 7, discount_only=True), "category:42@discount@city:7"),
    (ScopeKey(ProductScope.ROOM, 3, discount_only=True), "room:3@discount"),
])
def test_scope_key_round_trip(key, raw):
    assert key.encode() == raw
    assert ScopeKey.decode(raw) == key


@pytest.mark.parametrize("raw", [
    "",                  # пусто
    "weird",             # неизвестный режим
    "category",          # категория без id
    "room",              # комната без id
    "recommended:5",     # подборке id не нужен
    "category:abc",      # нечисловой id
    "category:0",        # id должен быть положительным
    "category:-1",
    "category:42@city:",  # метка города без значения
    "category:42@city:x",
    "category:42@city:0",
    "category:3000000000",  # выше int32: курсор подделан, в SQL не пустить
    "room:3@city:3000000000",
    "category:42@disc",                # недописанная метка скидки
    "category:42@discount@discount",   # метка дважды
    "category:42@city:1@discount",     # метка после города — порядок один
    "@discount",                       # метка без режима
])
def test_scope_key_rejects_garbage(raw):
    with pytest.raises(ValueError):
        ScopeKey.decode(raw)


def test_feed_item_is_product_response_plus_position():
    item = FeedProductItem(id=5, name="Диван", company_id=3, created_at="2026-09-01T00:00:00Z", position=4)
    dumped = item.model_dump()
    # Поля ProductResponse на месте и со своими значениями по умолчанию.
    assert dumped["unit"] == "шт" and dumped["images"] == [] and dumped["variants"] == []
    assert dumped["position"] == 4


def test_response_model_keeps_items_and_cursor():
    body = ProductsFeedResponse(
        feed_id="1a08a004878-6b971c0bf5b5",
        algo="products_v1",
        items=[FeedProductItem(id=1, name="Стол", company_id=2, created_at="2026-09-01T00:00:00Z", position=0)],
        next_cursor=None,
    ).model_dump()
    assert body["algo"] == "products_v1" and body["next_cursor"] is None
    assert body["items"][0]["position"] == 0


def test_scope_key_accepts_the_int32_ceiling():
    assert ScopeKey.decode("category:2147483647@city:2147483647").object_id == 2_147_483_647
