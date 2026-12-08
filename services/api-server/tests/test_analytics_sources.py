"""Нормализация `source` — граница мощности первичного ключа `action_daily`.

Ключ там `(entity_type, entity_id, day, action, source)`, таблица хранится вечно
и читается кабинетом компании. Произвольная строка от клиента означала бы строку
агрегата на каждое событие, то есть отмену самого агрегата.
"""
import json
from datetime import UTC, datetime

import pytest

from app.models.analytics_sources import SOURCES, UNKNOWN_SOURCE, normalize
from app.models.impressions import ImpressionBatch, ImpressionItem
from app.routers.analytics import TrackRequest, _stream_and_fields
from app.services.impressions import ImpressionTracker

DEVICE_ID = "11111111-1111-1111-1111-111111111111"
EVENT_ID = "22222222-2222-2222-2222-222222222222"


class FakeRedis:
    def __init__(self) -> None:
        self.records: list[dict[str, str]] = []

    async def xadd_many(self, name, records, maxlen=None, approximate=True) -> int:
        self.records.extend(records)
        return len(records)


def test_known_source_passes_through():
    assert normalize("feed") == ("feed", None)


def test_case_and_spaces_do_not_split_the_aggregate():
    """«Feed» и «feed » — одна поверхность; разводить их по строкам не за что."""
    assert normalize(" Feed ") == ("feed", None)
    assert normalize("FEED") == ("feed", None)


def test_absent_source_stays_absent():
    """Пусто — это «источник не указан», а не «указан неизвестный»."""
    assert normalize(None) == (None, None)
    assert normalize("   ") == (None, None)


def test_unknown_source_is_mapped_and_preserved():
    """Событие не теряется, но в агрегат попадает ограниченное значение."""
    source, raw = normalize("neizvestnaya_poverhnost")
    assert source == UNKNOWN_SOURCE
    assert raw == "neizvestnaya_poverhnost"


def test_unknown_source_raw_is_clipped():
    """Поле клиента не должно быть способом писать в JSONB что угодно."""
    _, raw = normalize("x" * 500)
    assert len(raw) == 64


def test_unknown_marker_is_itself_a_valid_source():
    """Иначе `other` из сырья не прошёл бы повторную нормализацию."""
    assert UNKNOWN_SOURCE in SOURCES
    assert normalize(UNKNOWN_SOURCE) == (UNKNOWN_SOURCE, None)


def test_track_bounds_the_aggregate_key():
    body = TrackRequest(
        action="view", entity_type="product", entity_id=1,
        device_id=DEVICE_ID, source="какая-то-выдумка",
    )
    _, fields = _stream_and_fields(body, None, {})

    assert fields["source"] == UNKNOWN_SOURCE
    assert json.loads(fields["attributes"])["source_raw"] == "какая-то-выдумка"


def test_track_keeps_known_source():
    body = TrackRequest(
        action="view", entity_type="product", entity_id=1, source="search"
    )
    _, fields = _stream_and_fields(body, None, {})

    assert fields["source"] == "search"
    assert "attributes" not in fields


@pytest.mark.asyncio
async def test_impressions_bound_the_aggregate_key():
    redis = FakeRedis()
    batch = ImpressionBatch(
        device_id=DEVICE_ID,
        items=[ImpressionItem(
            event_id=EVENT_ID, entity_type="product", entity_id=1,
            visible_ms=2000, occurred_at=datetime.now(UTC), source="fantasy",
        )],
    )
    await ImpressionTracker(redis).track(batch, user_id=None)

    fields = redis.records[0]
    assert fields["source"] == UNKNOWN_SOURCE
    attributes = json.loads(fields["attributes"])
    assert attributes["source_raw"] == "fantasy"
    # Специфика показа при этом на месте.
    assert attributes["count"] == 1
    assert attributes["visible_ms"] == 2000
