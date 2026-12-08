"""Подсказки об обновлениях сайта: отметка «аккаунт видел» (миграция 203)."""

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.repositories.tours import TourRepository
from app.routers.tours import get_tour_service
from app.services.tours import TourService
from app.utils import security

BASE = "/api/users/me/tours"
COMPANY = {"id": 7, "user_type": "company"}
MIGRATION = Path("migrations/203_user_tours.sql")
SEEN_AT = datetime(2026, 9, 25, 10, 0, tzinfo=UTC)


def _row(tour_id: str = "account-switcher-2026-09", outcome: str = "completed", step: int = 2) -> dict:
    return {"tour_id": tour_id, "outcome": outcome, "step": step, "seen_at": SEEN_AT}


@pytest.fixture
def repo():
    repo = MagicMock()
    repo.list_for_user = AsyncMock(return_value=[_row()])
    repo.upsert = AsyncMock(return_value=_row())
    repo.account_created_at = AsyncMock(return_value=datetime(2025, 1, 10, tzinfo=UTC))
    return repo


@pytest.fixture
def client(repo):
    app.dependency_overrides[get_tour_service] = lambda: TourService(repo)
    app.dependency_overrides[security.get_current_user] = lambda: COMPANY
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


# --- HTTP-контракт -----------------------------------------------------------


def test_list_returns_seen_marks_and_account_age(client, repo):
    response = client.get(BASE)
    assert response.status_code == 200
    body = response.json()
    assert body["seen"][0]["tour_id"] == "account-switcher-2026-09"
    assert body["seen"][0]["outcome"] == "completed"
    assert body["seen"][0]["step"] == 2
    # Дата создания нужна сайту: подсказка «кнопка переехала» адресована тем,
    # кто помнит, где она стояла.
    assert body["account_created_at"].startswith("2025-01-10")
    repo.list_for_user.assert_awaited_once_with(7)


def test_mark_seen_writes_for_the_session_user_only(client, repo):
    response = client.put(f"{BASE}/account-switcher-2026-09", json={"outcome": "skipped", "step": 1})
    assert response.status_code == 200
    assert response.json()["tour_id"] == "account-switcher-2026-09"
    kwargs = repo.upsert.await_args.kwargs
    # Чей это показ, решает сессия, а не тело запроса.
    assert kwargs["user_id"] == 7
    assert kwargs["tour_id"] == "account-switcher-2026-09"
    assert kwargs["outcome"] == "skipped"
    assert kwargs["step"] == 1


def test_step_defaults_to_zero(client, repo):
    response = client.put(f"{BASE}/account-switcher-2026-09", json={"outcome": "completed"})
    assert response.status_code == 200
    assert repo.upsert.await_args.kwargs["step"] == 0


@pytest.mark.parametrize(
    "tour_id",
    [
        "Account-Switcher",  # заглавные
        "-leading-dash",  # начинается с дефиса
        "x",  # короче двух знаков
        "a" * 65,  # длиннее шестидесяти четырёх
        "с-кириллицей",
    ],
)
def test_foreign_tour_id_is_422_not_500(client, repo, tour_id):
    """Чужая строка обязана отбиваться моделью, а не CHECK-ом базы."""
    response = client.put(f"{BASE}/{tour_id}", json={"outcome": "completed"})
    assert response.status_code == 422
    repo.upsert.assert_not_awaited()


def test_unknown_outcome_is_422(client, repo):
    response = client.put(f"{BASE}/account-switcher-2026-09", json={"outcome": "dismissed"})
    assert response.status_code == 422
    repo.upsert.assert_not_awaited()


def test_negative_step_is_422(client, repo):
    response = client.put(f"{BASE}/account-switcher-2026-09", json={"outcome": "completed", "step": -1})
    assert response.status_code == 422


# --- SQL репозитория ---------------------------------------------------------


@pytest.fixture
def pool():
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=_row())
    pool.fetch = AsyncMock(return_value=[_row()])
    pool.fetchval = AsyncMock(return_value=None)
    return pool


@pytest.mark.asyncio
async def test_upsert_overwrites_previous_mark(pool):
    row = await TourRepository(pool).upsert(user_id=7, tour_id="t-1", outcome="completed", step=2)
    sql, *args = pool.fetchrow.await_args.args
    # Повторный показ (со страницы «Что нового») перезаписывает исход, а не
    # копит вторую строку: ключ у пары «аккаунт × подсказка» один.
    assert "ON CONFLICT (user_id, tour_id) DO UPDATE" in sql
    assert "seen_at = now()" in sql
    assert args == [7, "t-1", "completed", 2]
    assert row["tour_id"] == "account-switcher-2026-09"


@pytest.mark.asyncio
async def test_list_filters_by_user(pool):
    await TourRepository(pool).list_for_user(7)
    sql, *args = pool.fetch.await_args.args
    assert "WHERE user_id = $1" in sql
    assert args == [7]


# --- Миграция -----------------------------------------------------------------


def _table_sql() -> str:
    return MIGRATION.read_text(encoding="utf-8").split("CREATE TABLE", 1)[1]


def test_mark_belongs_to_account_and_dies_with_it():
    sql = _table_sql()
    assert "REFERENCES mydb.users(id) ON DELETE CASCADE" in sql
    assert "PRIMARY KEY (user_id, tour_id)" in sql


def test_migration_check_matches_model_pattern():
    """Один шаблон идентификатора в базе и в модели: разойдясь, 422 и 500 поменялись бы местами."""
    from app.models.tours import TOUR_ID_PATTERN

    assert TOUR_ID_PATTERN in _table_sql()
