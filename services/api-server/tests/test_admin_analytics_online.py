"""Аудитория приложения: подстановка названий городов в отчёт аналитики.

Юнит-тесты одного `_attach_city_names` — join, который сервис аналитики сделать
не может (справочник городов живёт в `mydb`, о которой он не знает). Без БД:
пул подменён, проверяется поведение join'а, а не SQL.

Сам отчёт здесь не проверяется: он приходит из другого сервиса и целиком
состоит из посчитанных там чисел. На этой стороне стоит проверять другое —
подписи встают к правильным строкам, запрос идёт один на весь разрез, «other»
за id не принимается, а сбой БД не уносит с собой числа.
"""
import pytest

from app.routers import admin_analytics_online as online


class FakePool:
    """Пул, отвечающий по карте `id -> название города`."""

    def __init__(self, cities: dict[int, str], fail: bool = False):
        self.cities = cities
        self.fail = fail
        self.calls: list[list[int]] = []

    async def fetch(self, query: str, ids: list[int]):
        self.calls.append(list(ids))
        if self.fail:
            raise RuntimeError("БД недоступна")
        return [{"id": i, "name": self.cities[i]} for i in ids if i in self.cities]


@pytest.mark.asyncio
async def test_attaches_city_names():
    rows = [
        {"value": "1", "devices": 12},
        {"value": "77", "devices": 3},
    ]
    pool = FakePool({1: "Москва", 77: "Казань"})

    await online._attach_city_names(pool, rows)

    assert rows[0]["city_name"] == "Москва"
    assert rows[1]["city_name"] == "Казань"


@pytest.mark.asyncio
async def test_asks_once_for_the_whole_breakdown():
    rows = [{"value": str(i)} for i in (5, 1, 5, 9)]
    pool = FakePool({1: "Москва", 5: "Сочи", 9: "Пермь"})

    await online._attach_city_names(pool, rows)

    assert pool.calls == [[1, 5, 9]]


@pytest.mark.asyncio
async def test_other_bucket_is_not_looked_up():
    """`other` — не id, а «города у события нет вовсе». Искать его нечего."""
    rows = [{"value": "other", "devices": 4}]
    pool = FakePool({1: "Москва"})

    await online._attach_city_names(pool, rows)

    assert pool.calls == []
    assert rows[0]["city_name"] is None


@pytest.mark.asyncio
async def test_unknown_city_keeps_bare_id():
    """Город удалили из справочника, а события с ним остались."""
    rows = [{"value": "404", "devices": 2}]
    pool = FakePool({})

    await online._attach_city_names(pool, rows)

    assert rows[0]["city_name"] is None


@pytest.mark.asyncio
async def test_database_failure_keeps_the_numbers():
    """Сбой mydb уносит подписи, но не числа: отчёт без имён лучше, чем никакой."""
    rows = [{"value": "1", "devices": 12}]
    pool = FakePool({1: "Москва"}, fail=True)

    await online._attach_city_names(pool, rows)

    assert rows[0]["city_name"] is None
    assert rows[0]["devices"] == 12


@pytest.mark.asyncio
async def test_empty_breakdown_does_not_touch_the_database():
    pool = FakePool({1: "Москва"})

    await online._attach_city_names(pool, [])
    await online._attach_city_names(pool, None)

    assert pool.calls == []


@pytest.mark.asyncio
async def test_history_attaches_names_only_to_city_rows(monkeypatch):
    """В разрезе периода лежат все измерения сразу — трогать надо только города.

    Версия сборки это строка от клиента, платформа сама себе подпись; попытка
    найти их в справочнике городов означала бы запрос по значению, которое id
    не является.
    """
    report = {
        "by": [
            {"dimension": "city", "value": "1", "events": 10},
            {"dimension": "platform", "value": "ios", "events": 20},
            {"dimension": "app_version", "value": "1.5.0", "events": 20},
        ]
    }

    async def fake_history(**kwargs):
        return report

    monkeypatch.setattr(online.analytics_client, "online_history", fake_history)
    pool = FakePool({1: "Москва"})

    out = await online.online_history(
        None, date_from="2026-08-01", date_to="2026-08-28", with_hours=False, pool=pool
    )

    assert out["by"][0]["city_name"] == "Москва"
    assert "city_name" not in out["by"][1]
    assert "city_name" not in out["by"][2]
    assert pool.calls == [[1]]
