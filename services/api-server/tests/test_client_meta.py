"""Свойства клиента из заголовков: нормализация и границы.

Всё, что читает `client_meta`, уезжает в `attributes` события, а платформа и
город — ещё и в первичный ключ вечного агрегата `breakdown_daily`. Поэтому
проверяется не «прочиталось ли», а ровно две вещи: что незнакомое значение не
теряет событие и что произвольная строка клиента в ключ агрегата не попадает.
"""
import json
from datetime import UTC, datetime

import pytest

from app.models.analytics_details import normalize_platform
from app.models.impressions import ImpressionBatch, ImpressionItem
from app.routers.analytics import TrackRequest, _stream_and_fields
from app.services.impressions import ImpressionTracker
from app.utils import client_meta

DEVICE_ID = "11111111-1111-1111-1111-111111111111"
EVENT_ID = "22222222-2222-2222-2222-222222222222"


class FakeRequest:
    """Только заголовки — больше client_meta от запроса ничего не нужно."""

    def __init__(self, **headers: str) -> None:
        self.headers = headers


class FakeRedis:
    def __init__(self) -> None:
        self.records: list[dict[str, str]] = []

    async def xadd_many(self, name, records, maxlen=None, approximate=True) -> int:
        self.records.extend(records)
        return len(records)


def test_known_headers_are_read_as_is():
    meta = client_meta.read(
        FakeRequest(**{"X-App-Version": "1.14.2", "X-Platform": "ios", "X-City-Id": "77"})
    )
    assert meta == {"app_version": "1.14.2", "platform": "ios", "city_id": "77"}


def test_missing_headers_produce_no_keys():
    """Отсутствующий ключ не кладётся вовсе: `"platform": null` в JSONB ничем не
    лучше отсутствия поля, а запросам мешает."""
    assert client_meta.read(FakeRequest()) == {}


def test_app_version_is_clipped():
    """Заголовок не должен превращаться в способ писать в JSONB что угодно."""
    meta = client_meta.read(FakeRequest(**{"X-App-Version": "v" * 100}))
    assert len(meta["app_version"]) == client_meta.MAX_LEN


def test_appmetrica_device_id_is_read_as_is():
    """Реальный формат — десятичное целое на 19-20 цифр, а не UUID. Оно обязано
    доехать нетронутым: тем же значением оно приезжает постбэком в app_installs,
    и любое расхождение ломает джойн «установка → что это устройство смотрело»."""
    meta = client_meta.read(
        FakeRequest(**{"X-AppMetrica-Device-Id": "1569940886972948181"})
    )
    assert meta["appmetrica_device_id"] == "1569940886972948181"


def test_appmetrica_device_id_is_clipped():
    """Потолок не формату, а тому, что заголовок не должен быть способом писать
    в вечный JSONB что угодно."""
    meta = client_meta.read(FakeRequest(**{"X-AppMetrica-Device-Id": "1" * 200}))
    assert len(meta["appmetrica_device_id"]) == client_meta._MAX_APPMETRICA_DEVICE_ID_LEN


def test_missing_appmetrica_device_id_produces_no_key():
    """Пустой/отсутствующий заголовок — не 'appmetrica_device_id': null, а
    отсутствие ключа, как у остальных свойств клиента."""
    assert "appmetrica_device_id" not in client_meta.read(FakeRequest())
    assert "appmetrica_device_id" not in client_meta.read(
        FakeRequest(**{"X-AppMetrica-Device-Id": "   "})
    )


def test_unknown_platform_becomes_other_and_keeps_raw():
    """Событие не теряется, но в ключ агрегата уезжает каноническое значение —
    исходное живёт в сырье, по нему и видно, что список пора пополнить."""
    meta = client_meta.read(FakeRequest(**{"X-Platform": "HarmonyOS"}))
    assert meta["platform"] == "other"
    assert meta["platform_raw"] == "HarmonyOS"


def test_platform_case_and_spaces_are_normalized():
    """«iOS» и «ios » — одна платформа; разводить их по строкам агрегата не за
    что."""
    assert normalize_platform(" IOS ") == ("ios", None)


def test_city_id_accepts_only_plain_positive_integers():
    """Справочник городов лежит в mydb, и ходить в него на каждом событии мы не
    станем — но форму значения, уезжающего в ключ вечной таблицы, потребовать
    обязаны."""
    assert client_meta.read(FakeRequest(**{"X-City-Id": "77"}))["city_id"] == "77"
    for bad in ["0", "07", "-3", "12.5", "москва", "1" * 10, " ", "1;DROP"]:
        assert "city_id" not in client_meta.read(FakeRequest(**{"X-City-Id": bad})), bad


# --------------------------------------------------------------------------- #
# Куда эти свойства попадают дальше
# --------------------------------------------------------------------------- #


def test_track_puts_client_meta_into_attributes():
    body = TrackRequest(
        action="view", entity_type="product", entity_id=1, device_id=DEVICE_ID
    )
    _, fields = _stream_and_fields(
        body, None, {"app_version": "1.14.2", "platform": "ios", "city_id": "77"}
    )

    assert json.loads(fields["attributes"]) == {
        "app_version": "1.14.2", "platform": "ios", "city_id": "77",
    }


def test_track_client_meta_wins_over_body():
    """Значение из заголовка ближе к транспорту и должно побеждать поле тела."""
    body = TrackRequest(
        action="view", entity_type="product", entity_id=1,
        attributes={"platform": "подделка", "contact_method": "email"},
    )
    _, fields = _stream_and_fields(body, None, {"platform": "android"})

    attributes = json.loads(fields["attributes"])
    assert attributes["platform"] == "android"
    # Прочие поля тела не теряются.
    assert attributes["contact_method"] == "email"


def test_track_without_meta_keeps_attributes_absent():
    """Старые сборки заголовков не шлют — событие не должно обрастать пустотой."""
    body = TrackRequest(action="view", entity_type="product", entity_id=1)
    _, fields = _stream_and_fields(body, None, {})

    assert "attributes" not in fields


@pytest.mark.asyncio
async def test_impressions_carry_client_meta():
    redis = FakeRedis()
    batch = ImpressionBatch(
        device_id=DEVICE_ID,
        items=[ImpressionItem(
            event_id=EVENT_ID, entity_type="product", entity_id=1,
            visible_ms=2000, occurred_at=datetime.now(UTC),
        )],
    )
    await ImpressionTracker(redis).track(
        batch, user_id=None,
        client={"app_version": "1.14.2", "platform": "android", "city_id": "77"},
    )

    attributes = json.loads(redis.records[0]["attributes"])
    assert attributes["app_version"] == "1.14.2"
    assert attributes["platform"] == "android"
    assert attributes["city_id"] == "77"
    # Специфика показа при этом на месте.
    assert attributes["count"] == 1
