"""Две двери к решениям по значениям характеристик (NEC-591).

`/internal/attribute-normalization/*` — для скилла нейронки, по `X-Admin-Token`,
решения записываются как `ai`, очередь без `skip`. `/api/admin/attribute-normalization/*`
— для экрана словаря, по админской сессии, решения как `human`, очередь со `skip`.
Логика одна — `AttributeNormalizationService`; здесь проверяется только, кто
куда пускает и что сервис получает.
"""
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ["JWT_SECRET_KEY"] = "test_jwt_secret_key_for_testing_only_32chars"
os.environ["ADMIN_TOKEN"] = "test_admin_token_for_testing"

from app.config import settings
from app.database import get_db_pool
from app.main import app
from app.models import UserType
from app.redis import get_redis
from app.services.attribute_normalization import AttributeNormalizationService
from app.utils import security

mock_pool = MagicMock()
mock_pool.close = AsyncMock()
mock_redis = AsyncMock()


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


async def _admin():
    return {"id": 1, "username": "admin", "user_type": UserType.ADMIN}


async def _plain():
    return {"id": 2, "username": "company", "user_type": UserType.COMPANY}


def _token():
    return {"X-Admin-Token": settings.ADMIN_TOKEN}


QUEUE_ITEM = {
    "value_id": 5, "display_value": "краасный", "product_count": 2, "skipped": False,
    "attribute": {"id": 53, "name": "Цвет", "kind": "color", "unit": None, "is_multi": True},
    "canon": [{"id": 1, "display_value": "Красный"}],
    "examples": [{"product_id": 10, "name": "Диван", "category": "Диваны"}],
}


def test_internal_requires_token(client):
    assert client.get("/internal/attribute-normalization/queue").status_code in (401, 403)
    resp = client.post("/internal/attribute-normalization/decide", json={"value_id": 5, "action": "skip"})
    assert resp.status_code in (401, 403)


def test_internal_queue_hides_skipped(client):
    with patch.object(AttributeNormalizationService, "queue", AsyncMock(return_value=[QUEUE_ITEM])) as queue:
        resp = client.get("/internal/attribute-normalization/queue?limit=10", headers=_token())
    assert resp.status_code == 200
    assert resp.json() == [QUEUE_ITEM]
    assert queue.await_args.kwargs == {"include_skipped": False, "attribute_id": None, "limit": 10, "offset": 0}


def test_internal_decide_is_recorded_as_ai(client):
    with patch.object(AttributeNormalizationService, "decide", AsyncMock(return_value={"products": 2})) as decide:
        resp = client.post(
            "/internal/attribute-normalization/decide",
            json={"value_id": 5, "action": "map", "canonical_value_ids": [1]},
            headers=_token(),
        )
    assert resp.status_code == 200 and resp.json() == {"products": 2}
    decision, decided_by = decide.await_args.args
    assert (decision.value_id, decision.action, decision.canonical_value_ids, decided_by) == (5, "map", [1], "ai")


def test_admin_requires_admin(client):
    app.dependency_overrides[security.get_current_user_optional] = _plain
    assert client.get("/api/admin/attribute-normalization/queue").status_code == 403
    assert client.get("/api/admin/attribute-normalization/mappings?attribute_id=53").status_code == 403


def test_admin_queue_shows_skipped_and_decide_is_human(client):
    app.dependency_overrides[security.get_current_user_optional] = _admin
    with patch.object(AttributeNormalizationService, "queue", AsyncMock(return_value=[])) as queue, \
         patch.object(AttributeNormalizationService, "decide", AsyncMock(return_value={"products": 0})) as decide:
        assert client.get("/api/admin/attribute-normalization/queue?attribute_id=53").status_code == 200
        resp = client.post("/api/admin/attribute-normalization/decide", json={"value_id": 5, "action": "canonize"})
    assert resp.status_code == 200
    assert queue.await_args.kwargs["include_skipped"] is True
    assert queue.await_args.kwargs["attribute_id"] == 53
    assert decide.await_args.args[1] == "human"


def test_admin_mappings(client):
    app.dependency_overrides[security.get_current_user_optional] = _admin
    row = {"id": 1, "raw_key": "краасный", "action": "map", "canonical_value_ids": [1],
           "decided_by": "ai", "product_count": 3, "created_at": "2026-09-24T10:00:00+00:00"}
    with patch.object(AttributeNormalizationService, "mappings", AsyncMock(return_value=[row])) as mappings:
        resp = client.get("/api/admin/attribute-normalization/mappings?attribute_id=53")
    assert resp.status_code == 200
    assert resp.json()[0]["raw_key"] == "краасный"
    mappings.assert_awaited_once_with(53)


def test_service_errors_pass_through(client):
    app.dependency_overrides[security.get_current_user_optional] = _admin
    with patch.object(AttributeNormalizationService, "decide",
                      AsyncMock(side_effect=HTTPException(status_code=400, detail="Значение не из канона"))):
        resp = client.post("/api/admin/attribute-normalization/decide",
                           json={"value_id": 5, "action": "map", "canonical_value_ids": [9]})
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Значение не из канона"


# ── имена характеристик (NEC-590) ───────────────────────────────────────────

NAME_QUEUE = {
    "canon": [{"id": 959, "name": "Ширина", "kind": "number", "unit": "мм"}],
    "items": [{
        "attribute_id": 1111, "name": "Ширина (см)", "kind": "text", "unit": None,
        "product_count": 3277, "value_count": 40, "skipped": False,
        "values": [{"display_value": "45", "product_count": 120}],
        "categories": [{"name": "Диваны", "product_count": 900}],
        "suggestion": {"target_attribute_id": 959, "source_unit": "см", "factor": "10"},
    }],
}


def test_internal_name_doors_require_token(client):
    assert client.get("/internal/attribute-normalization/name-queue").status_code in (401, 403)
    resp = client.post("/internal/attribute-normalization/name-decide", json={"attribute_id": 5, "action": "skip"})
    assert resp.status_code in (401, 403)


def test_internal_name_queue_hides_skipped_and_decide_is_ai(client):
    with patch.object(AttributeNormalizationService, "name_queue", AsyncMock(return_value=NAME_QUEUE)) as queue, \
         patch.object(AttributeNormalizationService, "decide_name", AsyncMock(return_value={"products": 3})) as decide:
        got = client.get("/internal/attribute-normalization/name-queue?limit=10&search=шир", headers=_token())
        resp = client.post(
            "/internal/attribute-normalization/name-decide",
            json={"attribute_id": 1111, "action": "map", "target_attribute_id": 959, "source_unit": "см"},
            headers=_token(),
        )
    assert got.status_code == 200 and got.json() == NAME_QUEUE
    assert queue.await_args.kwargs == {"include_skipped": False, "search": "шир", "limit": 10, "offset": 0}
    assert resp.status_code == 200 and resp.json() == {"products": 3}
    decision, decided_by = decide.await_args.args
    assert (decision.attribute_id, decision.action, decision.target_attribute_id) == (1111, "map", 959)
    assert (decision.source_unit, decision.factor, decided_by) == ("см", None, "ai")


def test_admin_name_doors_require_admin(client):
    app.dependency_overrides[security.get_current_user_optional] = _plain
    assert client.get("/api/admin/attribute-normalization/name-queue").status_code == 403
    assert client.get("/api/admin/attribute-normalization/name-mappings").status_code == 403
    assert client.delete("/api/admin/attribute-normalization/name-mappings/7").status_code == 403
    resp = client.post("/api/admin/attribute-normalization/name-decide", json={"attribute_id": 5, "action": "keep"})
    assert resp.status_code == 403


def test_admin_name_queue_shows_skipped_decide_is_human_and_undo(client):
    app.dependency_overrides[security.get_current_user_optional] = _admin
    row = {"id": 7, "raw_name": "Ширина (см)", "action": "map", "attribute_id": 959,
           "attribute_name": "Ширина", "factor": "10", "source_unit": "см", "decided_by": "ai",
           "product_count": 3277, "created_at": "2026-10-09T10:00:00+00:00"}
    service = AttributeNormalizationService
    with patch.object(service, "name_queue", AsyncMock(return_value=NAME_QUEUE)) as queue, \
         patch.object(service, "decide_name", AsyncMock(return_value={"products": 0})) as decide, \
         patch.object(service, "name_mappings", AsyncMock(return_value=[row])) as mappings, \
         patch.object(service, "undo_name", AsyncMock(return_value={"products": 5})) as undo:
        assert client.get("/api/admin/attribute-normalization/name-queue").status_code == 200
        decided = client.post(
            "/api/admin/attribute-normalization/name-decide",
            json={"attribute_id": 1111, "action": "map", "target_attribute_id": 959, "factor": 10},
        )
        listed = client.get("/api/admin/attribute-normalization/name-mappings?attribute_id=959")
        undone = client.delete("/api/admin/attribute-normalization/name-mappings/7")
    assert queue.await_args.kwargs["include_skipped"] is True
    assert decided.status_code == 200 and decide.await_args.args[1] == "human"
    assert listed.status_code == 200 and listed.json()[0]["raw_name"] == "Ширина (см)"
    mappings.assert_awaited_once_with(959)
    assert undone.status_code == 200 and undone.json() == {"products": 5}
    undo.assert_awaited_once_with(7)


def test_bad_name_decision_is_422(client):
    for body in (
        {"attribute_id": 5, "action": "delete"},
        {"attribute_id": 5, "action": "map", "target_attribute_id": 9, "factor": 0},
    ):
        resp = client.post("/internal/attribute-normalization/name-decide", json=body, headers=_token())
        assert resp.status_code == 422


def test_bad_action_is_422(client):
    resp = client.post("/internal/attribute-normalization/decide",
                       json={"value_id": 5, "action": "delete"}, headers=_token())
    assert resp.status_code == 422
