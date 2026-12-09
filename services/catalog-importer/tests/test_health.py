import logging
import re
from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

from catalog_importer.api.app import app


class _FakeConn:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def execute(self, *args, **kwargs) -> None:
        if self.fail:
            raise RuntimeError("нет соединения")


class _FakePool:
    """Минимальный дублёр asyncpg-пула: ручке нужен только acquire + execute."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    @asynccontextmanager
    async def acquire(self):
        yield _FakeConn(self.fail)


class _FakeRedis:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def ping(self) -> bool:
        if self.fail:
            raise RuntimeError("нет соединения")
        return True


@pytest.fixture
def state():
    """Подменяет зависимости в app.state: TestClient без контекстного менеджера
    lifespan не запускает, а поднимать ради health настоящие БД и Redis —
    значит превратить герметичный тест в интеграционный."""

    def _set(db_fail: bool = False, redis_fail: bool = False) -> None:
        app.state.db_pool = _FakePool(db_fail)
        app.state.redis = _FakeRedis(redis_fail)

    _set()
    try:
        yield _set
    finally:
        for attr in ("db_pool", "redis"):
            if hasattr(app.state, attr):
                delattr(app.state, attr)


def test_health(state) -> None:
    client = TestClient(app)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "catalog-importer",
        "database": "connected",
        "redis": "connected",
    }


def test_health_503_without_database(state) -> None:
    """503, а не 200 с полем «disconnected»: ответ читает docker healthcheck,
    и различать он умеет только код."""
    state(db_fail=True)
    client = TestClient(app)

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json()["status"] == "unhealthy"
    assert response.json()["database"] == "disconnected"


def test_health_ok_without_redis(state) -> None:
    """Недоступный Redis виден в ответе, но выкат из-за него не откатывается."""
    state(redis_fail=True)
    client = TestClient(app)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["redis"] == "degraded"


def test_health_503_before_lifespan() -> None:
    """Процесс стартовал, но state пуст — это ровно тот случай, ради которого
    ручка перестала отвечать «ok» безусловно."""
    client = TestClient(app)

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json()["database"] == "disconnected"


def test_health_logs_request_duration(state) -> None:
    records: list[logging.LogRecord] = []

    class ListHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = ListHandler()
    access_logger = logging.getLogger("catalog_importer.main")
    access_logger.addHandler(handler)
    client = TestClient(app)

    try:
        response = client.get("/health")
    finally:
        access_logger.removeHandler(handler)

    assert response.status_code == 200
    assert any(
        re.match(r'.+ - "GET /health" 200 \(\d+ms\)', record.message)
        for record in records
    )


def test_service_logger_writes_info_to_stdout() -> None:
    service_logger = logging.getLogger("catalog_importer")

    assert service_logger.isEnabledFor(logging.INFO)
    assert any(
        isinstance(handler, logging.StreamHandler)
        for handler in service_logger.handlers
    )
    assert service_logger.propagate is False
