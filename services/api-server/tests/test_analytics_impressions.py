"""Юнит-тесты приёма показов карточек (POST /analytics/impressions).

Проверяют чистую логику `ImpressionTracker` и pydantic-валидацию батча — без
Redis, HMAC и сети. Публикация проверяется на фейковом SafeRedis: важно не то,
что XADD вызвался, а что пачка уходит ОДНИМ пайплайном и с какими полями.
"""

import json
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.config import settings
from app.models.impressions import ImpressionBatch, ImpressionItem
from app.services.impressions import _STREAM, ImpressionTracker

DEVICE_ID = "11111111-1111-1111-1111-111111111111"
EVENT_ID = "22222222-2222-2222-2222-222222222222"


class FakeRedis:
    """Считает вызовы xadd_many: пачка обязана уходить за один round-trip."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[dict[str, str]]]] = []

    async def xadd_many(self, name, records, maxlen=None, approximate=True) -> int:
        self.calls.append((name, records))
        return len(records)

    @property
    def records(self) -> list[dict[str, str]]:
        return [r for _, batch in self.calls for r in batch]


def item(**overrides) -> ImpressionItem:
    data = {
        "event_id": EVENT_ID,
        "entity_type": "product",
        "entity_id": 101,
        "count": 3,
        "visible_ms": 4400,
        "source": "feed",
        "occurred_at": datetime.now(UTC),
    }
    data.update(overrides)
    return ImpressionItem(**data)


def batch(*items: ImpressionItem) -> ImpressionBatch:
    return ImpressionBatch(device_id=DEVICE_ID, items=list(items or (item(),)))


@pytest.mark.asyncio
async def test_impression_fields():
    redis = FakeRedis()
    await ImpressionTracker(redis).track(batch(), user_id=7)

    (stream, records), = redis.calls
    assert stream == _STREAM
    fields = records[0]

    # entity_type едет полем: стрим один на все типы, потому что пачка из ленты
    # смешанная — разложив её по шести стримам, продюсер делал бы шесть XADD.
    assert fields["entity_type"] == "product"
    assert fields["action"] == "impression"
    assert fields["entity_id"] == "101"
    assert fields["event_id"] == EVENT_ID
    assert fields["device_id"] == DEVICE_ID
    assert fields["user_id"] == "7"
    assert fields["source"] == "feed"
    # Специфика показа — в attributes (правило миграции 003), не колонками.
    assert json.loads(fields["attributes"]) == {"count": 3, "visible_ms": 4400}


@pytest.mark.asyncio
async def test_whole_batch_goes_in_one_pipeline():
    """Двести объектов — один round-trip, а не двести.

    Ради этого в SafeRedis заведён xadd_many: XADD на объект превратил бы приём
    показов в двести последовательных походов в Redis внутри одного запроса.
    """
    redis = FakeRedis()
    items = [item(entity_id=i, event_id=f"{i:08d}-0000-0000-0000-000000000000")
             for i in range(1, 201)]
    await ImpressionTracker(redis).track(batch(*items), user_id=None)

    assert len(redis.calls) == 1
    assert len(redis.records) == 200
    # Аноним: user_id в событие не подставляется ниоткуда.
    assert all("user_id" not in r for r in redis.records)


@pytest.mark.asyncio
async def test_stale_impressions_are_dropped():
    """Офлайн-очередь клиента ограничена сутками: день уже отчитан."""
    redis = FakeRedis()
    stale = item(
        occurred_at=datetime.now(UTC)
        - timedelta(seconds=settings.IMPRESSION_MAX_AGE_SECONDS + 60)
    )
    result = await ImpressionTracker(redis).track(batch(stale), user_id=None)

    assert result == {"received": 1, "stored": 0}
    assert redis.records == []


@pytest.mark.asyncio
async def test_below_visibility_threshold_is_dropped():
    """Клиент не должен был считать это показом вовсе.

    Порог сравнивается с суммой за все появления, а не с count × порог:
    правила на клиенте и сервере могут разъехаться на релиз, и жёсткое
    произведение выкосило бы живые пачки при первом изменении на клиенте.
    """
    redis = FakeRedis()
    result = await ImpressionTracker(redis).track(
        batch(item(count=5, visible_ms=settings.IMPRESSION_MIN_VISIBLE_MS - 1)),
        user_id=None,
    )

    assert result == {"received": 1, "stored": 0}


@pytest.mark.asyncio
async def test_future_timestamp_is_clamped_to_server_time():
    """Убежавшие вперёд часы телефона не должны отправлять показ в завтра.

    День агрегата считается по occurred_at, и строка из будущего легла бы в
    день, за который отчёт уже не смотрят.
    """
    redis = FakeRedis()
    now_ms = int(datetime.now(UTC).timestamp() * 1000)
    await ImpressionTracker(redis).track(
        batch(item(occurred_at=datetime.now(UTC) + timedelta(hours=5))),
        user_id=None,
    )

    ts = int(redis.records[0]["ts"])
    assert ts <= now_ms + 301 * 1000


@pytest.mark.asyncio
async def test_impression_accepted_for_every_entity_type():
    """Показ есть у любой сущности с карточкой — allowlist'а тут нет."""
    redis = FakeRedis()
    types = ["product", "company", "specialist", "project", "article", "video_post"]
    items = [
        item(entity_type=t, event_id=f"{i:08d}-1111-1111-1111-111111111111")
        for i, t in enumerate(types)
    ]
    await ImpressionTracker(redis).track(batch(*items), user_id=None)

    assert [r["entity_type"] for r in redis.records] == types


def test_count_defaults_to_one_and_rejects_zero():
    """Ноль бессмысленен: строка есть — значит появление было хотя бы одно."""
    assert ImpressionItem(
        event_id=EVENT_ID, entity_type="product", entity_id=1,
        visible_ms=1500, occurred_at=datetime.now(UTC),
    ).count == 1
    with pytest.raises(ValidationError):
        item(count=0)


def test_batch_requires_device_id_and_at_least_one_item():
    with pytest.raises(ValidationError):
        ImpressionBatch(device_id=DEVICE_ID, items=[])
    with pytest.raises(ValidationError):
        ImpressionBatch(items=[item()])


def test_unknown_entity_type_rejected():
    with pytest.raises(ValidationError):
        item(entity_type="banner")


@pytest.mark.asyncio
async def test_position_rides_in_attributes():
    """Позиция в выдаче: без неё «карточку не открывают» и «до карточки не
    долистывают» — один и тот же факт в данных, хотя лечатся противоположно."""
    redis = FakeRedis()
    await ImpressionTracker(redis).track(batch(item(position=7)), user_id=None)

    assert json.loads(redis.records[0]["attributes"])["position"] == 7


@pytest.mark.asyncio
async def test_position_is_absent_when_not_sent():
    """Старые сборки позицию не шлют; пустой ключ в JSONB ничем не лучше
    отсутствующего, а в агрегате ноль означал бы первое место."""
    redis = FakeRedis()
    await ImpressionTracker(redis).track(batch(item()), user_id=None)

    assert "position" not in json.loads(redis.records[0]["attributes"])


def test_position_is_numbered_from_one():
    """Ноль запрещён валидацией: в дневном агрегате отсутствие поля неотличимо
    от нуля, и нулевая нумерация превратила бы «позиции нет» в «первое место»."""
    with pytest.raises(ValidationError):
        item(position=0)


@pytest.mark.asyncio
async def test_account_id_rides_in_attributes():
    """Единственный способ посчитать уникальных ЗАРЕГИСТРИРОВАННЫХ зрителей:
    колонка user_id хранит id из mydb, а это другая последовательность."""
    redis = FakeRedis()
    await ImpressionTracker(redis).track(batch(item()), user_id=None, account_id=42)

    record = redis.records[0]
    assert "user_id" not in record
    assert json.loads(record["attributes"])["account_id"] == 42
