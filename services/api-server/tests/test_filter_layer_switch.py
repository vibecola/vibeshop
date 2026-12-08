"""Переключатель слоя: запись без сведения, решения не трогают товары (NEC-634).

Когда слой включён, характеристики товара пишутся как прислал поставщик —
это и есть «карточка прежняя». Старые ручки решений, которые перевешивают
товары, отказывают; откат прежних решений работает и возвращает карточки.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.models.attribute_normalization import Decision, NameDecision
from app.repositories import attribute_value_undo as undo_mod
from app.repositories import products as products_repo
from app.services import attribute_normalization as norm


class _Conn:
    def __init__(self, fetch_result=None):
        self.sqls: list[str] = []
        self._fetch = fetch_result or []

    async def fetch(self, sql, *args):
        self.sqls.append(sql)
        return self._fetch

    async def fetchrow(self, sql, *args):
        self.sqls.append(sql)
        return None

    async def execute(self, sql, *args):
        self.sqls.append(sql)


@pytest.mark.asyncio
async def test_names_are_not_mapped_when_the_layer_is_on():
    conn = _Conn()
    with patch.object(products_repo, "layer_enabled", AsyncMock(return_value=True)), \
         patch.object(products_repo, "lock_for_value_writes", AsyncMock()), \
         patch.object(products_repo, "_attribute_ids_by_names", AsyncMock(return_value={"Ширина (см)": 11})):
        out = await products_repo._resolve_names(conn, [("Ширина (см)", "45")])
    # Своя характеристика поставщика и его значение, а не наша «Ширина» = 450.
    assert out == {("Ширина (см)", "45"): (11, "45")}
    assert products_repo._NAME_MAPPING_SQL not in conn.sqls


@pytest.mark.asyncio
async def test_names_are_still_mapped_while_the_layer_is_off():
    conn = _Conn()
    with patch.object(products_repo, "layer_enabled", AsyncMock(return_value=False)), \
         patch.object(products_repo, "lock_for_value_writes", AsyncMock()), \
         patch.object(products_repo, "_attribute_ids_by_names", AsyncMock(return_value={"Ширина (см)": 11})):
        await products_repo._resolve_names(conn, [("Ширина (см)", "45")])
    assert products_repo._NAME_MAPPING_SQL in conn.sqls


@pytest.mark.asyncio
async def test_values_are_not_mapped_when_the_layer_is_on():
    conn = _Conn()
    with patch.object(products_repo, "layer_enabled", AsyncMock(return_value=True)), \
         patch.object(products_repo, "lock_for_value_writes", AsyncMock()):
        await products_repo._resolve_value_ids(conn, [(53, "Хром;белый")])
    assert products_repo._WHOLE_MAPPING_SQL not in conn.sqls
    assert products_repo._PARTS_SQL not in conn.sqls


def _service():
    return norm.AttributeNormalizationService(MagicMock(), MagicMock())


@pytest.mark.asyncio
async def test_value_decision_is_refused_when_the_layer_is_on():
    with patch.object(norm, "layer_enabled", AsyncMock(return_value=True)):
        with pytest.raises(HTTPException) as e:
            await _service().decide(Decision(value_id=1, action="map", canonical_value_ids=[2]), "human")
    assert e.value.status_code == 409


@pytest.mark.asyncio
async def test_name_decision_is_refused_when_the_layer_is_on():
    with patch.object(norm, "layer_enabled", AsyncMock(return_value=True)):
        with pytest.raises(HTTPException) as e:
            await _service().decide_name(NameDecision(attribute_id=1, action="map", target_attribute_id=2), "human")
    assert e.value.status_code == 409


class _UndoConn(_Conn):
    def __init__(self, mapping):
        super().__init__()
        self.mapping = mapping
        self.calls: list[tuple[str, tuple]] = []

    async def fetchrow(self, sql, *args):
        self.calls.append((sql, args))
        return self.mapping

    async def fetchval(self, sql, *args):
        self.calls.append((sql, args))
        return 777

    async def fetch(self, sql, *args):
        self.calls.append((sql, args))
        return [{"company_id": 6, "product_id": 15096}]

    async def execute(self, sql, *args):
        self.calls.append((sql, args))


@pytest.mark.asyncio
async def test_value_undo_relinks_exactly_the_recorded_products():
    conn = _UndoConn({"id": 5, "attribute_id": 959, "raw_key": "500 мм", "action": "map",
                      "canonical_value_ids": [21022], "product_ids": [15096, 15097]})
    touched = await undo_mod.undo_value_mapping(conn, 5)
    assert touched == [(6, 15096)]
    sql, args = next(c for c in conn.calls if c[0] is undo_mod._RELINK_SQL)
    # Только записанные товары и только с каноническим значением решения.
    assert args == (777, [15096, 15097], [21022])
    assert any(c[0] is undo_mod._DELETE_MAPPING_SQL for c in conn.calls)
    _, value_args = next(c for c in conn.calls if c[0] is undo_mod._RESTORE_VALUE_SQL)
    assert value_args[:2] == (959, "500 мм")


@pytest.mark.asyncio
async def test_value_undo_of_unknown_decision_is_404():
    with pytest.raises(LookupError):
        await undo_mod.undo_value_mapping(_UndoConn(None), 5)


@pytest.mark.asyncio
async def test_value_undo_restores_a_dropped_value_for_its_products():
    conn = _UndoConn({"id": 6, "attribute_id": 53, "raw_key": "любой", "action": "not_value",
                      "canonical_value_ids": [], "product_ids": [1, 2]})
    await undo_mod.undo_value_mapping(conn, 6)
    _, args = next(c for c in conn.calls if c[0] is undo_mod._RELINK_SQL)
    assert args == (777, [1, 2], [])
