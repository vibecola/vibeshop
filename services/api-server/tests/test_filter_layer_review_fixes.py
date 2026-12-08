"""Исправления по ревью ветки слоя фильтров (NEC-634)."""
import re
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.attribute_normalization import Decision
from app.repositories import filter_layer_admin
from app.repositories import products as products_repo
from app.services import attribute_normalization as norm
from app.services.filter_layer import recompute as mod
from app.services.filter_layer.recompute import FilterLayerService, ProductInput
from app.utils.filter_parse import Dictionaries, Pair, Target, key

MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "213_filter_layer.sql"


# C1: правило словаря слоя никогда не применяется при записи — даже при
# выключенном слое оно не должно переписать карточку.
def test_layer_only_rules_are_never_applied_at_write_time():
    for sql in (products_repo._NAME_MAPPING_SQL, products_repo._WHOLE_MAPPING_SQL, products_repo._PARTS_SQL):
        assert "NOT m.layer_only" in sql


def test_dictionary_endpoints_write_layer_only_rules():
    assert re.search(r"layer_only", filter_layer_admin._UPSERT_NAME_RULE_SQL)
    assert re.search(r"layer_only", filter_layer_admin._UPSERT_VALUE_RULE_SQL)


def test_migration_adds_the_layer_only_mark_to_both_mapping_tables():
    sql = MIGRATION.read_text(encoding="utf-8")
    for table in ("attribute_name_mappings", "attribute_value_mappings"):
        assert re.search(rf"ALTER TABLE mydb\.{table}\s+ADD COLUMN IF NOT EXISTS layer_only", sql)


# Канонизация товаров не трогает и нужна словарю — не закрыта переключателем.
@pytest.mark.asyncio
async def test_canonize_is_allowed_when_the_layer_is_on():
    conn = MagicMock()
    conn.fetchval = AsyncMock(return_value=1)
    tx = MagicMock()
    tx.__aenter__ = AsyncMock(return_value=None)
    tx.__aexit__ = AsyncMock(return_value=False)
    conn.transaction = MagicMock(return_value=tx)
    acquire = MagicMock()
    acquire.__aenter__ = AsyncMock(return_value=conn)
    acquire.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=acquire)
    service = norm.AttributeNormalizationService(pool, MagicMock())
    with patch.object(norm, "layer_enabled", AsyncMock(return_value=True)), \
         patch.object(norm, "invalidate_all_filter_cache", AsyncMock()):
        result = await service.decide(Decision(value_id=5, action="canonize"), "human")
    assert result == {"products": 0}


# I4: значение поставщика главнее правила по названию, даже если не разобралось.
def test_unparsed_supplier_value_still_beats_the_title_rule():
    targets = {53: Target(53, "Цвет", "color", None, {"черный": "Черный"})}
    d = Dictionaries(targets=targets, name_rules={}, name_keep=frozenset(), value_rules={}, company_units={},
                     compound={}, target_by_key={key(t.name): t.id for t in targets.values()})
    p = ProductInput(1, 260, "Светильник (WH, 36 deg)", None, [Pair(53, "Цвет", "Черный матовый")])
    rows, bad = mod.rows_for_product(p, 78, {260: {53}}, {}, d)
    assert rows == [] and [u.reason for u in bad] == ["value_unknown"]


class _Conn:
    def __init__(self, log):
        self.log = log

    def transaction(self):
        tx = MagicMock()

        async def enter():
            self.log.append("tx")
        tx.__aenter__ = AsyncMock(side_effect=enter)
        tx.__aexit__ = AsyncMock(return_value=False)
        return tx

    async def execute(self, sql, *args):
        self.log.append(("execute", sql, args))


def _pool(conn):
    acquire = MagicMock()
    acquire.__aenter__ = AsyncMock(return_value=conn)
    acquire.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=acquire)
    pool.fetch = AsyncMock(return_value=[])
    return pool


def _repo(log):
    targets = {959: Target(959, "Ширина", "number", "мм", {})}
    repo = MagicMock()
    repo.load_dictionaries = AsyncMock(return_value=Dictionaries(
        targets=targets, name_rules={}, name_keep=frozenset(), value_rules={}, company_units={(7, 959): "мм"},
        compound={}, target_by_key={"ширина": 959}))
    repo.section_targets = AsyncMock(return_value={100: {959}})
    repo.company_products = AsyncMock(return_value=[ProductInput(1, 100, "x", None, [Pair(959, "Ширина", "450")])])

    async def current(conn, ids):
        log.append("read")
        return {}
    repo.current_rows = AsyncMock(side_effect=current)
    repo.replace_rows = AsyncMock()
    repo.replace_queue = AsyncMock()
    return repo


# I2: пересчёт компании под замком компании, чтение и сравнение — в той же транзакции.
@pytest.mark.asyncio
async def test_recompute_reads_and_writes_under_the_company_lock():
    log: list = []
    with patch.object(mod, "FilterLayerRepository", return_value=_repo(log)), \
         patch.object(mod, "layer_enabled", AsyncMock(return_value=False)):
        await FilterLayerService(_pool(_Conn(log))).recompute_company(7, apply=True)
    lock = next(i for i, e in enumerate(log) if isinstance(e, tuple) and "pg_advisory_xact_lock" in e[1])
    assert log.index("tx") < lock < log.index("read")
    assert log[lock][2][-1] == 7


# I1: разбор — вне цикла событий.
@pytest.mark.asyncio
async def test_parsing_runs_off_the_event_loop():
    log: list = []
    with patch.object(mod, "FilterLayerRepository", return_value=_repo(log)), \
         patch.object(mod, "layer_enabled", AsyncMock(return_value=False)), \
         patch.object(mod.asyncio, "to_thread", AsyncMock(return_value=({1: {(959, "450", D(450), 959, "pair")}},
                                                                        {}, {}))) as to_thread:
        await FilterLayerService(_pool(_Conn(log))).recompute_company(7, apply=False)
    to_thread.assert_awaited_once()
