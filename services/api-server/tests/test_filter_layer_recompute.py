"""Пересчёт слоя фильтров: пишется только разница (NEC-634).

Ежедневный повтор по неизменившемуся каталогу не должен ни писать в базу, ни
гонять товары через Typesense.
"""
from dataclasses import replace
from decimal import Decimal as D
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.filter_layer import recompute as mod
from app.services.filter_layer.recompute import FilterLayerService, ProductInput, diff_products
from app.utils.filter_parse import Dictionaries, Pair, Row, Target, key

WIDTH, COLOR = 959, 53


def test_diff_ignores_unchanged_products():
    same = {1: {(WIDTH, "450", D(450), 2, "pair")}}
    assert diff_products(same, {1: {(WIDTH, "450", D(450), 2, "pair")}}) == set()


def test_diff_finds_changed_new_and_emptied_products():
    current = {1: {(WIDTH, "450", D(450), 2, "pair")}, 3: {(COLOR, "Белый", None, 53, "pair")}}
    new = {1: {(WIDTH, "600", D(600), 2, "pair")}, 2: {(COLOR, "Белый", None, 53, "pair")}}
    assert diff_products(current, new) == {1, 2, 3}


def _dicts() -> Dictionaries:
    targets = {WIDTH: Target(WIDTH, "Ширина", "number", "мм", {}),
               COLOR: Target(COLOR, "Цвет", "color", None, {"белый": "Белый"})}
    return Dictionaries(targets=targets, name_rules={}, name_keep=frozenset(), value_rules={},
                        company_units={}, compound={}, target_by_key={key(t.name): t.id for t in targets.values()})


PRODUCTS = [
    ProductInput(1, 100, "Диван", None, [Pair(COLOR, "Цвет", "белый"), Pair(WIDTH, "Ширина", "450")]),
    ProductInput(2, 100, "Диван", None, [Pair(COLOR, "Цвет", "Бирюза")]),
]


def _repo(current):
    repo = MagicMock()
    repo.load_dictionaries = AsyncMock(return_value=_dicts())
    repo.section_targets = AsyncMock(return_value={100: {WIDTH, COLOR}})
    repo.company_products = AsyncMock(return_value=PRODUCTS)
    repo.current_rows = AsyncMock(return_value=current)
    repo.replace_rows = AsyncMock()
    repo.replace_queue = AsyncMock()
    return repo


def _pool():
    conn = MagicMock()
    conn.execute = AsyncMock()
    tx = MagicMock()
    tx.__aenter__ = AsyncMock(return_value=None)
    tx.__aexit__ = AsyncMock(return_value=False)
    conn.transaction = MagicMock(return_value=tx)
    acquire = MagicMock()
    acquire.__aenter__ = AsyncMock(return_value=conn)
    acquire.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=acquire)
    pool.fetch = AsyncMock(return_value=[])
    return pool


@pytest.mark.asyncio
async def test_first_run_writes_and_reports_queue():
    repo = _repo({})
    with patch.object(mod, "FilterLayerRepository", return_value=repo), \
         patch.object(mod, "layer_enabled", AsyncMock(return_value=True)), \
         patch.object(mod, "reindex_company_product_ids", AsyncMock()) as reindex:
        result = await FilterLayerService(_pool()).recompute_company(7, apply=True)
    assert result.changed == 1 and result.products == 2
    assert result.queue == {"value_unknown": 1, "unit_unknown": 1}
    (_, pids, rows), _ = repo.replace_rows.await_args
    assert pids == [1] and [(pid, r.attribute_id, r.value_text) for pid, r in rows] == [(1, COLOR, "Белый")]
    repo.replace_queue.assert_awaited_once()
    reindex.assert_awaited_once()
    assert reindex.await_args.args[1:] == (7, [1])


@pytest.mark.asyncio
async def test_repeat_writes_nothing_and_reindexes_nothing():
    current = {1: {(COLOR, "Белый", None, COLOR, "pair")}}
    repo = _repo(current)
    with patch.object(mod, "FilterLayerRepository", return_value=repo), \
         patch.object(mod, "layer_enabled", AsyncMock(return_value=True)), \
         patch.object(mod, "reindex_company_product_ids", AsyncMock()) as reindex:
        result = await FilterLayerService(_pool()).recompute_company(7, apply=True)
    assert result.changed == 0
    repo.replace_rows.assert_not_awaited()
    reindex.assert_not_awaited()


@pytest.mark.asyncio
async def test_report_mode_writes_nothing():
    repo = _repo({})
    with patch.object(mod, "FilterLayerRepository", return_value=repo), \
         patch.object(mod, "layer_enabled", AsyncMock(return_value=True)), \
         patch.object(mod, "reindex_company_product_ids", AsyncMock()) as reindex:
        result = await FilterLayerService(_pool()).recompute_company(7, apply=False)
    assert result.changed == 1
    repo.replace_rows.assert_not_awaited()
    repo.replace_queue.assert_not_awaited()
    reindex.assert_not_awaited()


@pytest.mark.asyncio
async def test_switched_off_layer_is_written_but_not_reindexed():
    repo = _repo({})
    with patch.object(mod, "FilterLayerRepository", return_value=repo), \
         patch.object(mod, "layer_enabled", AsyncMock(return_value=False)), \
         patch.object(mod, "reindex_company_product_ids", AsyncMock()) as reindex:
        await FilterLayerService(_pool()).recompute_company(7, apply=True)
    repo.replace_rows.assert_awaited_once()
    reindex.assert_not_awaited()


@pytest.mark.asyncio
async def test_category_override_reindexes_only_changed_products_in_its_scope():
    repo = _repo({2: {(COLOR, "Белый", None, COLOR, "pair")}})
    pool = _pool()
    pool.fetch.return_value = [{"id": 2}]
    with patch.object(mod, "FilterLayerRepository", return_value=repo), \
         patch.object(mod, "layer_enabled", AsyncMock(return_value=False)), \
         patch.object(mod, "reindex_company_product_ids", AsyncMock()) as reindex:
        result = await FilterLayerService(pool).recompute_company(7, apply=True)
    assert result.changed == 2
    reindex.assert_awaited_once_with(pool, 7, [2])


def test_title_rule_value_never_overrides_the_manufacturer():
    rows, _ = mod.rows_for_product(
        ProductInput(1, 397, "Кровать", "Доступные размеры: 140 × 200 см",
                     [Pair(1337, "Ширина спального места, мм", "1600")]),
        7, {397: {1337}}, {}, _dicts_with_sleep())
    assert [r.value_text for r in rows if r.attribute_id == 1337] == ["1600"]


def _dicts_with_sleep() -> Dictionaries:
    d = _dicts()
    targets = {**d.targets, 1337: Target(1337, "Ширина спального места", "number", "мм", {})}
    from app.utils.filter_parse import NameRule
    return Dictionaries(targets=targets, name_rules={"ширина спального места, мм": NameRule(1337, D(1), None)},
                        name_keep=frozenset(), value_rules={}, company_units={}, compound={},
                        target_by_key={key(t.name): t.id for t in targets.values()})


def test_row_tuple_is_what_the_diff_compares():
    assert mod.row_key(Row(WIDTH, "450", D(450), 2, "pair")) == (WIDTH, "450", D(450), 2, "pair")


@pytest.mark.parametrize(
    ("raw", "approved", "expected"),
    [
        (["2200"], 2200, ["2200"]),
        (["2200", "2200"], 2200, ["2200"]),
        (["2300"], 2200, []),
        (["2200", "2300 мм"], 2200, []),
        (["2200 мм"], None, []),
        ([], 2200, []),
    ],
)
def test_supplier_sofa_width_requires_current_catalog_confirmation(raw, approved, expected):
    pairs = [Pair(WIDTH, "Ширина", value) for value in raw]
    pairs.append(Pair(COLOR, "Цвет", "белый"))
    product = ProductInput(1, 412, "Диван", None, pairs, verified_sofa_width_mm=approved)
    rows, bad = mod.rows_for_product(product, 41, {412: {WIDTH, COLOR}}, {}, _dicts())
    assert [r.value_text for r in rows if r.attribute_id == WIDTH] == expected
    assert [r.value_text for r in rows if r.attribute_id == COLOR] == ["Белый"]
    if expected:
        assert Row(WIDTH, "2200", D(2200), WIDTH, "catalog:son-and-sova") in rows
        assert all(u.target_attribute_id != WIDTH for u in bad)


def test_other_sofa_suppliers_keep_existing_width_rules():
    product = ProductInput(1, 412, "Диван", None, [Pair(WIDTH, "Ширина", "2300 мм")])
    rows, _ = mod.rows_for_product(product, 42, {412: {WIDTH}}, {}, _dicts())
    assert rows == [Row(WIDTH, "2300", D(2300), WIDTH, "pair")]


@pytest.mark.parametrize(
    ("category_id", "title", "pairs", "expected"),
    [
        (412, "Диван Модель", [Pair(810, "Комплектация", "Прямой, угловой, п-образный")],
         {"Прямой", "Угловой"}),
        (412, "Модульный диван Портленд с угловой отоманкой", [],
         {"Модульный", "С оттоманкой"}),
        (412, "Диван с левой оттоманкой", [], {"С оттоманкой"}),
        (412, "Диван с  угловой секцией", [], set()),
        (412, "Диван ПАРФЕ угловой", [Pair(961, "Вид", "С оттоманкой")],
         {"Угловой", "С оттоманкой"}),
        (412, "Диван ПАРФЕ прямой с кантом", [Pair(961, "Вид", "Прямой")], {"Прямой"}),
        (412, "Диван Сильвио прямой", [Pair(2001, "Тип дивана", "Угловой")], {"Угловой"}),
        (412, "Диван Модель", [Pair(43, "Материал", "Модульный")], set()),
        (397, "Модульный диван", [Pair(810, "Комплектация", "Прямой")], set()),
    ],
)
def test_sofa_type_comes_from_explicit_configurations_and_title(category_id, title, pairs, expected):
    sofa_type = 2001
    labels = ["Прямой", "Угловой", "Модульный", "С оттоманкой"]
    target = Target(sofa_type, "Тип дивана", "enum", None, {key(label): label for label in labels})
    d = _dicts()
    d = replace(d, targets={**d.targets, sofa_type: target},
                target_by_key={**d.target_by_key, "тип дивана": sofa_type})
    product = ProductInput(1, category_id, title, None, pairs)
    rows, _ = mod.rows_for_product(product, 43, {412: {sofa_type}, 397: {sofa_type}}, {}, d)
    assert {r.value_text for r in rows if r.attribute_id == sofa_type} == expected
    assert len({r.value_text for r in rows if r.attribute_id == sofa_type}) == len(rows)


@pytest.mark.asyncio
async def test_recompute_keeps_verified_width_and_drops_it_when_feed_changes():
    approved = (WIDTH, "2200", D(2200), WIDTH, "catalog:son-and-sova")
    repo = _repo({1: {approved}})
    repo.section_targets.return_value = {412: {WIDTH}}
    pairs = [Pair(WIDTH, "Ширина", "2200")]
    repo.company_products.return_value = [
        ProductInput(1, 412, "Диван", None, pairs, verified_sofa_width_mm=2200)
    ]
    with patch.object(mod, "FilterLayerRepository", return_value=repo), patch.object(
        mod, "layer_enabled", AsyncMock(return_value=False)
    ):
        service = FilterLayerService(_pool())
        first = await service.recompute_company(41, apply=True, product_ids=[1])
        assert first.changed == 0
        repo.replace_rows.assert_not_awaited()

        pairs[0] = Pair(WIDTH, "Ширина", "2300")
        second = await service.recompute_company(41, apply=True, product_ids=[1])

    assert second.changed == 1
    assert repo.replace_rows.await_args.args[1:] == ([1], [])
