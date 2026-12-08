"""Админ-ручки слоя фильтров (NEC-634): переключатель, покрытие, очередь, словари."""
import os
import re
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")

from app.database import get_db_pool
from app.main import app
from app.services.filter_layer import admin as admin_mod
from app.utils.admin_auth import require_admin

mock_pool = MagicMock()
mock_pool.close = AsyncMock()


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def admin(client):
    app.dependency_overrides[require_admin] = lambda: {"id": 1, "user_type": "admin"}
    yield client


def test_requires_admin(client):
    assert client.get("/api/admin/filter-layer/settings").status_code in (401, 403)
    assert client.put("/api/admin/filter-layer/settings", json={"enabled": True}).status_code in (401, 403)


def test_switch_is_written_and_journaled(admin):
    with patch.object(admin_mod.FilterLayerAdminService, "set_enabled",
                      AsyncMock(return_value={"enabled": True})) as set_enabled:
        r = admin.put("/api/admin/filter-layer/settings", json={"enabled": True})
    assert r.status_code == 200 and r.json() == {"enabled": True}
    assert set_enabled.await_args.args == (True, 1)


def test_recompute_is_queued(admin):
    with patch.object(admin_mod, "schedule_company") as company, \
         patch.object(admin_mod, "schedule_all") as everything:
        assert admin.post("/api/admin/filter-layer/recompute", json={"company_id": 78}).status_code == 202
        assert admin.post("/api/admin/filter-layer/recompute", json={}).status_code == 202
    company.assert_called_once()
    everything.assert_called_once()


@pytest.mark.parametrize("bad", [
    {"company_id": 7, "attribute_id": 959, "unit": "дюйм"},
    {"company_id": 0, "attribute_id": 959, "unit": "см"},
])
def test_company_unit_is_validated(admin, bad):
    assert admin.put("/api/admin/filter-layer/company-units", json=bad).status_code == 422


@pytest.mark.parametrize("bad", [
    {"raw_name": "Ширина (см)", "action": "map"},                        # map без цели
    {"raw_name": "  ", "action": "keep"},
    {"raw_name": "Ширина (см)", "action": "map", "attribute_id": 959, "source_unit": "дюйм"},
])
def test_name_rule_is_validated(admin, bad):
    assert admin.put("/api/admin/filter-layer/name-rules", json=bad).status_code == 422


@pytest.mark.parametrize("bad", [
    {"attribute_id": 53, "raw_value": "x", "action": "map"},             # map без канона
    {"attribute_id": 53, "raw_value": "", "action": "not_value"},
])
def test_value_rule_is_validated(admin, bad):
    assert admin.put("/api/admin/filter-layer/value-rules", json=bad).status_code == 422


@pytest.mark.asyncio
async def test_dictionary_write_touches_no_products_and_recomputes():
    conn = MagicMock()
    conn.fetch = AsyncMock(return_value=[{"company_id": 41}, {"company_id": 80}])
    conn.fetchval = AsyncMock(return_value=10)
    acquire = MagicMock()
    acquire.__aenter__ = AsyncMock(return_value=conn)
    acquire.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=acquire)
    from app.models.filter_layer import NameRuleIn

    with patch.object(admin_mod, "schedule_company") as schedule:
        await admin_mod.FilterLayerAdminService(pool, MagicMock()).put_name_rule(
            NameRuleIn(raw_name="Степень защиты", action="map", attribute_id=1200), "human")
    sqls = [c.args[0] for c in conn.fetchval.await_args_list + conn.fetch.await_args_list]
    writes = re.compile(r"(INSERT INTO|DELETE FROM|UPDATE)\s+mydb\.product_attributes", re.I)
    assert not any(writes.search(s) for s in sqls)
    assert sorted(c.args[1] for c in schedule.call_args_list) == [41, 80]


@pytest.mark.parametrize("kind", ["name-rules", "value-rules"])
def test_dictionary_rule_can_be_removed(admin, kind):
    with patch.object(admin_mod.FilterLayerAdminService, "delete_rule",
                      AsyncMock(return_value={"companies": 2})) as delete:
        r = admin.delete(f"/api/admin/filter-layer/{kind}/12")
    assert r.status_code == 200 and r.json() == {"companies": 2}
    assert delete.await_args.args == (kind.split("-")[0], 12)


def test_only_layer_rules_are_removable():
    from app.repositories import filter_layer_admin as repo

    # Прежние решения (со сведением при записи) удаляются только своим откатом.
    assert "layer_only" in repo._DELETE_NAME_RULE_SQL and "layer_only" in repo._DELETE_VALUE_RULE_SQL
