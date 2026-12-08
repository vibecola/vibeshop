"""Значения только для поиска (NEC-627).

Главное правило — выведенное нами не попадает туда, где его примут за слова
производителя: ни в attr_* (выпущенные сборки показывают их на карточке), ни в
карточку, кабинет, импорт, выгрузку. Здесь: подмешивание в индексатор, сторож
читателей таблицы, сервис и ручка.
"""
import os
import re
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ["JWT_SECRET_KEY"] = "test_jwt_secret_key_for_testing_only_32chars"
os.environ["ADMIN_TOKEN"] = "test_admin_token_for_testing"

from app.config import settings
from app.database import get_db_pool
from app.main import app
from app.models.search_hints import SearchHint, SearchHintsReplace
from app.services import search_hints as svc_module
from app.services.search_hints import SearchHintsService
from app.typesense import reindex, sync
from app.typesense.indexer import product_to_doc

APP = Path(__file__).resolve().parents[1] / "app"


def _row(**kw) -> dict:
    return {"id": 1, "name": "Карниз", "price": 100, "is_published": True, "category_id": 5,
            "category_name": "Лепнина", "company_id": 7, **kw}


# ─── Индексатор ──────────────────────────────────────────────────────────────


def test_hints_go_to_filter_fields_only():
    doc = product_to_doc(_row(
        search_attributes={"Цвет": {"v": ["Белый"], "n": []}},
        search_hints={"Ширина": {"v": ["100"], "n": [100]}, "Высота": {"v": ["70"], "n": [70]}},
    ))
    assert doc["fn_shirina"] == [100.0] and doc["f_shirina"] == ["100"]
    assert doc["fn_vysota"] == [70.0]
    # На карточку старых сборок — только производитель.
    assert doc["attr_tsvet"] == "Белый"
    assert not any(k in doc for k in ("attr_shirina", "attr_vysota"))


def test_hint_values_join_an_existing_filter_field_without_duplicates():
    # «Цвет» из «Цвета арматуры»: у товара может быть другой цветовой фильтр
    # с тем же именем поля только если характеристики разные; значения сливаются.
    doc = product_to_doc(_row(
        search_attributes={"Цвет": {"v": ["Белый"], "n": []}},
        search_hints={"Цвет": {"v": ["Белый", "Чёрный"], "n": []}},
    ))
    assert doc["f_tsvet"] == ["Белый", "Чёрный"]


def test_no_hints_changes_nothing():
    plain = product_to_doc(_row(search_attributes={"Цвет": {"v": ["Белый"], "n": []}}))
    with_none = product_to_doc(_row(search_attributes={"Цвет": {"v": ["Белый"], "n": []}}, search_hints=None))
    assert plain == with_none


def test_every_product_index_query_reads_hints_only_where_the_manufacturer_is_silent():
    sql = sync._SEARCH_ATTRIBUTES_SQL
    assert "AS search_hints" in sql and "mydb.product_search_hints" in sql
    # Подсказка не перекрывает и не дополняет характеристику, которая у товара
    # есть от производителя.
    assert re.search(r"NOT EXISTS \(.*av_h\.attribute_id = h\.attribute_id", sql, re.S)
    queries = [v for k, v in vars(sync).items() if k.endswith("_QUERY") and isinstance(v, str)]
    queries += [v for k, v in vars(reindex).items() if k.endswith("_QUERY") and isinstance(v, str)]
    with_attrs = [q for q in queries if "AS search_attributes" in q]
    assert len(with_attrs) >= 5
    assert all("AS search_hints" in q for q in with_attrs)


def test_only_the_indexer_reads_the_hints_table():
    sql_use = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+(?:mydb\.)?product_search_hints\b", re.I)
    readers = {
        str(p.relative_to(APP)).replace("\\", "/")
        for p in APP.rglob("*.py")
        if sql_use.search(p.read_text(encoding="utf-8"))
    }
    # Индексатор читает, репозиторий пишет. Карточка, кабинет, импорт, выгрузка,
    # лента — нет: там должно быть только то, что указал производитель.
    assert readers == {"typesense/sync.py", "repositories/search_hints.py"}


# ─── Сервис ──────────────────────────────────────────────────────────────────


def _pool(conn):
    acquire = MagicMock()
    acquire.__aenter__ = AsyncMock(return_value=conn)
    acquire.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=acquire)
    return pool


@pytest.mark.asyncio
async def test_replace_reindexes_touched_products_per_company():
    conn = MagicMock()
    service = SearchHintsService(_pool(conn))
    body = SearchHintsReplace(
        origin="name",
        items=[SearchHint(product_id=101, attribute_id=959, value="100")],
        product_ids=[102],
    )
    with patch.object(svc_module.SearchHintsRepository, "replace",
                      AsyncMock(return_value=(1, 0, 2, [(7, 101), (7, 102), (9, 201)]))) as replace, \
         patch.object(svc_module, "reindex_company_product_ids", AsyncMock()) as reindex_ids:
        result = await service.replace(body)
        await svc_module.drain_background()

    assert result == {"written": 1, "skipped": 0, "removed": 2, "products": 3}
    replace.assert_awaited_once_with(conn, "name", body.items, [102])
    assert sorted((c.args[1], c.args[2]) for c in reindex_ids.await_args_list) == [(7, [101, 102]), (9, [201])]


@pytest.mark.asyncio
async def test_delete_origin_reindexes_what_it_removed():
    service = SearchHintsService(_pool(MagicMock()))
    with patch.object(svc_module.SearchHintsRepository, "delete_origin",
                      AsyncMock(return_value=(3, [(7, 101)]))), \
         patch.object(svc_module, "reindex_company_product_ids", AsyncMock()) as reindex_ids:
        result = await service.delete_origin("name")
        await svc_module.drain_background()
    assert result == {"written": 0, "skipped": 0, "removed": 3, "products": 1}
    assert [(c.args[1], c.args[2]) for c in reindex_ids.await_args_list] == [(7, [101])]


# ─── Ручка ───────────────────────────────────────────────────────────────────

mock_pool = MagicMock()
mock_pool.close = AsyncMock()


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _token():
    return {"X-Admin-Token": settings.ADMIN_TOKEN}


BODY = {"origin": "compound:1086", "items": [{"product_id": 1, "attribute_id": 959, "value": " 1219 "}]}


def test_requires_admin_token(client):
    assert client.put("/internal/search-hints", json=BODY).status_code == 403
    assert client.delete("/internal/search-hints/name").status_code == 403
    assert client.get("/internal/search-hints").status_code == 403


def test_not_under_api(client):
    assert client.put("/api/internal/search-hints", json=BODY, headers=_token()).status_code in (404, 405)


def test_replace_passes_the_body_to_the_service(client):
    with patch.object(SearchHintsService, "replace",
                      AsyncMock(return_value={"written": 1, "skipped": 0, "removed": 0, "products": 1})) as replace:
        r = client.put("/internal/search-hints", json=BODY, headers=_token())
    assert r.status_code == 200 and r.json()["written"] == 1
    (body,) = replace.await_args.args
    assert body.origin == "compound:1086" and body.items[0].value == "1219"


@pytest.mark.parametrize("bad", [
    {**BODY, "origin": "Name"},                                   # заглавные
    {**BODY, "origin": "name; drop"},
    {**BODY, "items": [{"product_id": 1, "attribute_id": 959, "value": "  "}]},
    {**BODY, "items": [{"product_id": 0, "attribute_id": 959, "value": "1"}]},
    {**BODY, "items": [{"product_id": 1, "attribute_id": 959, "value": "1", "source": "x"}]},
    {**BODY, "extra": 1},
])
def test_bad_body_is_422(client, bad):
    assert client.put("/internal/search-hints", json=bad, headers=_token()).status_code == 422


def test_delete_origin_route(client):
    with patch.object(SearchHintsService, "delete_origin",
                      AsyncMock(return_value={"written": 0, "skipped": 0, "removed": 5, "products": 2})) as delete:
        r = client.delete("/internal/search-hints/name", headers=_token())
    assert r.status_code == 200 and r.json()["removed"] == 5
    delete.assert_awaited_once_with("name")


# ─── Репозиторий: замена разницей ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_replace_removes_only_stale_rows_and_inserts_only_new():
    from app.repositories import search_hints as repo_module

    calls = []

    class Conn:
        def transaction(self):
            tx = MagicMock()
            tx.__aenter__ = AsyncMock(return_value=None)
            tx.__aexit__ = AsyncMock(return_value=False)
            return tx

        async def fetch(self, sql, *args):
            calls.append((sql, args))
            if sql is repo_module._VALID_SQL:
                return [{"product_id": 1, "attribute_id": 53, "value_text": "Белый"}]
            if sql is repo_module._REMOVE_STALE_SQL:
                return []
            if sql is repo_module._INSERT_SQL:
                return []  # значение уже было — повтор ничего не вставил
            return []

    items = [SearchHint(product_id=1, attribute_id=53, value="Белый"),
             SearchHint(product_id=1, attribute_id=99999, value="x")]
    written, skipped, removed, touched = await repo_module.SearchHintsRepository.replace(Conn(), "name", items, [2])
    assert (written, skipped, removed, touched) == (0, 1, 0, [])
    sqls = [c[0] for c in calls]
    assert sqls == [repo_module._VALID_SQL, repo_module._REMOVE_STALE_SQL, repo_module._INSERT_SQL]
    # Снимается только то, чего нет среди годных значений, и только у товаров прохода.
    _, (origin, scope, pids, aids, vals) = calls[1]
    assert origin == "name" and scope == [1, 2] and (pids, aids, vals) == ([1], [53], ["Белый"])
