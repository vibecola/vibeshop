"""Сводка по мобильным аккаунтам: ручка, период, разрезы, миграция 191.

Без БД: репозиторий подменён, проверяется сборка ответа, границы периода и
то, что у отчёта нет демографических разрезов — пол и возраст из профилей
провайдеров решено не хранить. SQL проверен отдельно на живом Postgres.
"""
from __future__ import annotations

import pathlib
from datetime import date
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.repositories import customer_stats as repo_module
from app.routers.admin_analytics_accounts import get_customer_stats_service
from app.services.customer_stats import CustomerStatsService, InvalidPeriod, period_bounds
from app.utils.admin_auth import require_admin

ADMIN = {"id": 7, "user_type": "admin"}


# ─── Период ───────────────────────────────────────────────────────────────────


def test_previous_period_is_adjacent_and_same_length():
    start, end, prev_from, prev_to = period_bounds("2026-09-21", "2026-09-30")
    assert (end - start).days == (prev_to - prev_from).days == 9
    assert prev_to.isoformat() == "2026-09-20"
    assert prev_from.isoformat() == "2026-09-11"


@pytest.mark.parametrize(
    "date_from,date_to",
    [("30.09.2026", "2026-09-30"), ("2026-09-30", "2026-09-01"), ("2020-01-01", "2026-09-30")],
)
def test_period_rejects_garbage_reversed_and_too_wide(date_from, date_to):
    with pytest.raises(InvalidPeriod):
        period_bounds(date_from, date_to)


# ─── Сборка отчёта ────────────────────────────────────────────────────────────


def _repo() -> MagicMock:
    repo = MagicMock()
    repo.totals = AsyncMock(return_value={
        "accounts": 120, "deleted": 5, "new_period": 30, "new_previous_period": 20,
    })
    repo.active = AsyncMock(return_value={"active_period": 70, "active_previous_period": 50})
    repo.new_per_day = AsyncMock(return_value=[{"day": "2026-09-21", "accounts": 3}])
    repo.by_provider = AsyncMock(return_value=[{"value": "vk", "accounts": 100}])
    repo.by_platform = AsyncMock(return_value=[{"value": "android", "accounts": 90}])
    return repo


@pytest.mark.asyncio
async def test_report_glues_totals_and_coverage():
    service = CustomerStatsService(_repo())
    report = await service.report("2026-09-21", "2026-09-30")

    assert report["totals"]["accounts"] == 120
    assert report["totals"]["new_previous_period"] == 20
    assert report["totals"]["active_period"] == 70
    assert "by_sex" not in report and "by_age" not in report
    assert report["date_from"] == "2026-09-21"
    # Предыдущий период передан репозиторию целиком, а не вычислен там.
    assert service.repo.totals.await_args.args == (
        date(2026, 9, 21), date(2026, 9, 30), date(2026, 9, 11), date(2026, 9, 20),
    )


# ─── Ручка ────────────────────────────────────────────────────────────────────


async def _call(path: str, **params):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(path, params=params)


@pytest.mark.asyncio
async def test_endpoint_returns_report_for_admin():
    service = CustomerStatsService(_repo())
    app.dependency_overrides[require_admin] = lambda: ADMIN
    app.dependency_overrides[get_customer_stats_service] = lambda: service
    try:
        response = await _call("/api/admin/analytics/accounts", date_from="2026-09-21", date_to="2026-09-30")
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_customer_stats_service, None)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["totals"]["accounts"] == 120
    assert body["by_platform"] == [{"value": "android", "accounts": 90}]
    assert body["new_per_day"] == [{"day": "2026-09-21", "accounts": 3}]


@pytest.mark.asyncio
async def test_endpoint_rejects_bad_period_with_400():
    service = CustomerStatsService(_repo())
    app.dependency_overrides[require_admin] = lambda: ADMIN
    app.dependency_overrides[get_customer_stats_service] = lambda: service
    try:
        response = await _call("/api/admin/analytics/accounts", date_from="2026-09-30", date_to="2026-09-01")
    finally:
        app.dependency_overrides.pop(require_admin, None)
        app.dependency_overrides.pop(get_customer_stats_service, None)

    assert response.status_code == 400


def test_period_queries_cut_days_in_moscow():
    for name in ("TOTALS_SQL", "ACTIVE_SQL", "NEW_PER_DAY_SQL"):
        assert "Europe/Moscow" in getattr(repo_module, name), name


# ─── Миграция и запрет на демографию ─────────────────────────────────────────


def test_migration_adds_sessions_index_only():
    sql = pathlib.Path("migrations/191_customer_sessions_created_at.sql").read_text(encoding="utf-8")
    assert "idx_customer_sessions_created_at" in sql
    assert "sex" not in sql and "birth_year" not in sql


def test_nothing_reads_or_writes_sex_and_birth_year():
    """Решение не хранить пол и возраст — проверяется, а не помнится."""
    for name in (
        "app/repositories/customer_stats.py",
        "app/repositories/oauth_identities.py",
        "app/services/oauth.py",
        "app/services/customer_stats.py",
        "app/models/customer_stats.py",
    ):
        source = pathlib.Path(name).read_text(encoding="utf-8")
        assert "birth_year" not in source, name
        assert "sex" not in source.replace("sexual", ""), name
