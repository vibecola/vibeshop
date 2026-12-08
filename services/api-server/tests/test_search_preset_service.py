"""Тесты сервиса пресетов (app/services/search_presets.py)."""
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.exceptions import TypesensePushError
from app.services.search_presets import SearchPresetService


def _make_service(*, ts_put=None, ts_get=None, ts_delete=None):
    repo = AsyncMock()
    client = MagicMock()
    client.api_call.put = MagicMock(side_effect=ts_put)
    client.api_call.get = MagicMock(return_value=ts_get or {"presets": []})
    client.api_call.delete = MagicMock(side_effect=ts_delete)
    svc = SearchPresetService(repo, client_factory=lambda: client)
    return svc, repo, client


_VALUE = {
    "collection": "products",
    "query_by": "name",
    "query_by_weights": "8",
}


@pytest.mark.asyncio
async def test_upsert_writes_db_then_pushes_typesense():
    svc, repo, client = _make_service()
    repo.upsert.return_value = {"name": "p1", "value": _VALUE}
    await svc.upsert("p1", _VALUE, updated_by=1)
    repo.upsert.assert_awaited_once()
    client.api_call.put.assert_called_once()
    endpoint = client.api_call.put.call_args.args[0]
    assert endpoint == "/presets/p1"


@pytest.mark.asyncio
async def test_upsert_push_failure_keeps_db_row_and_raises():
    """БД записана, Typesense упал → TypesensePushError (роутер отдаст 502)."""
    svc, repo, client = _make_service(ts_put=RuntimeError("boom"))
    repo.upsert.return_value = {"name": "p1", "value": _VALUE}
    with pytest.raises(TypesensePushError):
        await svc.upsert("p1", _VALUE, updated_by=1)
    repo.upsert.assert_awaited_once()  # БД-запись НЕ откатывается


@pytest.mark.asyncio
async def test_delete_removes_from_db_and_typesense():
    svc, repo, client = _make_service()
    repo.delete.return_value = True
    await svc.delete("p1")
    repo.delete.assert_awaited_once_with("p1")
    client.api_call.delete.assert_called_once()
    assert client.api_call.delete.call_args.args[0] == "/presets/p1"


@pytest.mark.asyncio
async def test_delete_ignores_typesense_404():
    """DELETE идемпотентен: пресета нет в Typesense — это не ошибка."""
    svc, repo, client = _make_service(ts_delete=RuntimeError("404"))
    repo.delete.return_value = False
    await svc.delete("p1")  # не должно бросить


@pytest.mark.asyncio
async def test_resync_without_delete_only_adds_missing_to_typesense():
    svc, repo, client = _make_service(
        ts_get={"presets": [{"name": "shared", "value": _VALUE},
                            {"name": "orphan", "value": _VALUE}]},
    )
    repo.list_all.return_value = [
        {"name": "shared", "value": _VALUE},
        {"name": "db_only", "value": _VALUE},
    ]
    resp = await svc.resync(delete_missing=False)
    put_names = [c.args[0] for c in client.api_call.put.call_args_list]
    assert put_names == ["/presets/db_only"]
    client.api_call.delete.assert_not_called()
    assert resp.total_upserted == 1
    assert resp.total_deleted == 0


@pytest.mark.asyncio
async def test_resync_with_delete_mirrors_db_to_typesense():
    svc, repo, client = _make_service(
        ts_get={"presets": [{"name": "shared", "value": _VALUE},
                            {"name": "orphan", "value": _VALUE}]},
    )
    repo.list_all.return_value = [{"name": "shared", "value": _VALUE}]
    resp = await svc.resync(delete_missing=True)
    put_names = [c.args[0] for c in client.api_call.put.call_args_list]
    del_names = [c.args[0] for c in client.api_call.delete.call_args_list]
    assert put_names == ["/presets/shared"]
    assert del_names == ["/presets/orphan"]
    assert resp.total_upserted == 1
    assert resp.total_deleted == 1


@pytest.mark.asyncio
async def test_import_without_delete_only_adds_missing_to_db():
    svc, repo, client = _make_service(
        ts_get={"presets": [{"name": "a", "value": _VALUE},
                            {"name": "b", "value": _VALUE}]},
    )
    repo.list_all.return_value = [
        {"name": "a", "value": _VALUE},
        {"name": "db_only", "value": _VALUE},
    ]
    resp = await svc.import_from_typesense(delete_missing=False)
    upserted = [c.args[0] for c in repo.upsert.call_args_list]
    assert upserted == ["b"]
    repo.delete.assert_not_awaited()
    assert resp.total_upserted == 1


@pytest.mark.asyncio
async def test_import_with_delete_mirrors_typesense_to_db():
    svc, repo, client = _make_service(
        ts_get={"presets": [{"name": "shared", "value": _VALUE}]},
    )
    repo.list_all.return_value = [
        {"name": "shared", "value": _VALUE},
        {"name": "db_only", "value": _VALUE},
    ]
    resp = await svc.import_from_typesense(delete_missing=True)
    repo.upsert.assert_awaited_once_with("shared", _VALUE, updated_by=None)
    repo.delete.assert_awaited_once_with("db_only")
    assert resp.total_upserted == 1
    assert resp.total_deleted == 1


@pytest.mark.asyncio
async def test_list_both_flags_divergence():
    """source=both: флаги in_db/in_typesense/values_match для расхождений."""
    svc, repo, client = _make_service(
        ts_get={"presets": [{"name": "shared", "value": _VALUE},
                            {"name": "ts_only", "value": _VALUE}]},
    )
    repo.list_all.return_value = [
        {"name": "shared", "value": _VALUE},
        {"name": "db_only", "value": _VALUE},
    ]
    rows = await svc.list_presets(source="both")
    by_name = {r.name: r for r in rows}
    assert by_name["shared"].in_db and by_name["shared"].in_typesense
    assert by_name["shared"].values_match is True
    assert by_name["db_only"].in_db and by_name["db_only"].in_typesense is False
    assert by_name["db_only"].values_match is None  # не с чем сравнивать
    assert by_name["ts_only"].in_db is False and by_name["ts_only"].in_typesense


@pytest.mark.asyncio
async def test_list_both_flags_value_divergence():
    """Пресет есть в обоих местах, но значения разошлись → values_match=False,
    а не None. Ловля рассинхрона — ради этого и выводим оба среза."""
    svc, repo, client = _make_service(
        ts_get={"presets": [{"name": "drift", "value": _VALUE | {"query_by_weights": "9"}}]},
    )
    repo.list_all.return_value = [{"name": "drift", "value": _VALUE}]
    rows = await svc.list_presets(source="both")
    drift = next(r for r in rows if r.name == "drift")
    assert drift.in_db and drift.in_typesense
    assert drift.values_match is False
