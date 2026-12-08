"""Живой поток событий: подстановка названий объектов в отчёт аналитики.

Юнит-тесты одного `_attach_labels` — join, который сервис аналитики сделать не
может (он о `mydb` не знает вовсе). Без БД: пул подменён, проверяется поведение
join'а, а не SQL.

Сам отчёт здесь не проверяется — он приходит из другого сервиса и целиком
состоит из чисел, посчитанных там. Что проверять стоит на этой стороне:
названия ставятся к правильным строкам, запрос идёт один на тип, а сбой БД не
уносит с собой поток событий.
"""
import pytest

from app.routers import admin_analytics_live as live


class FakePool:
    """Пул, отвечающий по карте `таблица -> {id: название}`.

    Запоминает вызовы, чтобы проверить главное свойство: один запрос на тип
    объекта, а не один на строку ленты.
    """

    def __init__(self, tables: dict[str, dict[int, str]], fail: bool = False):
        self.tables = tables
        self.fail = fail
        self.calls: list[tuple[str, list[int]]] = []

    async def fetch(self, query: str, ids: list[int]):
        table = query.split("FROM ")[1].split(" WHERE")[0]
        self.calls.append((table, list(ids)))
        if self.fail:
            raise RuntimeError("БД недоступна")
        rows = self.tables.get(table, {})
        return [{"id": i, "label": rows[i]} for i in ids if i in rows]


@pytest.mark.asyncio
async def test_attaches_labels_to_feed_and_top():
    report = {
        "top_entities": [{"entity_type": "product", "entity_id": 7, "events": 12}],
        "recent": [
            {"entity_type": "product", "entity_id": 7, "action": "view"},
            {"entity_type": "article", "entity_id": 3, "action": "article_read"},
        ],
    }
    pool = FakePool({
        "mydb.products": {7: "Диван Осло"},
        "mydb.articles": {3: "Как выбрать плитку"},
    })

    await live._attach_labels(report, pool)

    assert report["top_entities"][0]["entity_label"] == "Диван Осло"
    assert report["recent"][0]["entity_label"] == "Диван Осло"
    assert report["recent"][1]["entity_label"] == "Как выбрать плитку"


@pytest.mark.asyncio
async def test_asks_once_per_entity_type():
    """Один товар повторяется в ленте десятки раз — запрос всё равно один."""
    report = {
        "top_entities": [],
        "recent": [{"entity_type": "product", "entity_id": 7} for _ in range(50)]
        + [{"entity_type": "product", "entity_id": 9}],
    }
    pool = FakePool({"mydb.products": {7: "Диван", 9: "Стол"}})

    await live._attach_labels(report, pool)

    assert pool.calls == [("mydb.products", [7, 9])]


@pytest.mark.asyncio
async def test_unknown_object_keeps_bare_id():
    """Объект удалили после события — строка остаётся, подписи нет.

    `None`, а не выдуманное название: по этой строке человек идёт искать объект
    в базе, и «Товар» без номера отправило бы его никуда.
    """
    report = {
        "top_entities": [],
        "recent": [{"entity_type": "product", "entity_id": 404}],
    }
    pool = FakePool({"mydb.products": {}})

    await live._attach_labels(report, pool)

    assert report["recent"][0]["entity_label"] is None


@pytest.mark.asyncio
async def test_synthetic_types_are_not_looked_up():
    """У `app`, `screen` и `order` названия в mydb нет — искать нечего.

    `app` — объект ровно один и id у него всегда 0, `screen` — код из словаря
    продюсера, у заказа только номер. Запрос по ним был бы обращением в таблицу,
    которой для этого не существует.
    """
    report = {
        "top_entities": [],
        "recent": [
            {"entity_type": "app", "entity_id": 0},
            {"entity_type": "screen", "entity_id": 12},
            {"entity_type": "order", "entity_id": 55},
        ],
    }
    pool = FakePool({})

    await live._attach_labels(report, pool)

    assert pool.calls == []
    assert all("entity_label" not in row for row in report["recent"])


@pytest.mark.asyncio
async def test_database_failure_keeps_the_stream():
    """Сбой mydb уносит подписи, но не поток: факт события важнее его названия."""
    report = {
        "top_entities": [{"entity_type": "product", "entity_id": 7, "events": 3}],
        "recent": [{"entity_type": "product", "entity_id": 7, "action": "view"}],
    }
    pool = FakePool({"mydb.products": {7: "Диван"}}, fail=True)

    await live._attach_labels(report, pool)

    assert report["recent"][0]["entity_label"] is None
    assert report["top_entities"][0]["events"] == 3


@pytest.mark.asyncio
async def test_empty_report_does_not_touch_the_database():
    report = {"top_entities": [], "recent": []}
    pool = FakePool({})

    await live._attach_labels(report, pool)

    assert pool.calls == []
