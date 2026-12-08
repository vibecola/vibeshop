"""Ручки спецификации характеристик: дерево, набор категории, словарь значений.

Разбор решений — docs/plans/2026-09-08-category-attributes-design.md.
"""
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

os.environ['JWT_SECRET_KEY'] = 'test_jwt_secret_key_for_testing_only_32chars'
os.environ['ADMIN_TOKEN'] = 'test_admin_token_for_testing'

from app.database import get_db_pool
from app.main import app
from app.models import UserType
from app.models.catalog_attributes import (
    CatalogAttributesTree,
    CatalogCategoryNode,
    CatalogSpec,
    CatalogSpecAttribute,
    CatalogSpecCategory,
    CategoryAttributeBinding,
    CategoryAttributeNode,
    DictionaryAttribute,
    kind_of,
)
from app.redis import get_redis
from app.repositories.categories import CategoryRepository, _decode_jsonb
from app.services.categories import CategoryService
from app.utils import security

mock_pool = MagicMock()
mock_pool.close = AsyncMock()

mock_redis = AsyncMock()
mock_redis.get = AsyncMock(return_value=None)
mock_redis.set = AsyncMock()
mock_redis.delete = AsyncMock()
mock_redis.smembers = AsyncMock(return_value=set())
mock_redis.srem = AsyncMock()
mock_redis.sadd = AsyncMock()
mock_redis.close = AsyncMock()
mock_redis.pipeline = AsyncMock(return_value=None)


async def mock_connect_db():
    return mock_pool


@pytest.fixture
def client():
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    with patch("app.main.connect_db", mock_connect_db):
        with patch("app.main.create_redis_pool", AsyncMock(return_value=mock_redis)):
            with TestClient(app) as c:
                yield c
    app.dependency_overrides.clear()


async def mock_admin_user():
    return {"id": 1, "username": "admin", "user_type": UserType.ADMIN}


async def mock_plain_user():
    return {"id": 2, "username": "user", "user_type": UserType.SPECIALIST}


def as_admin() -> None:
    """Все ручки спецификации проверяют `require_admin` из admin_auth.

    Она спрашивает `get_current_user_optional`, а не `get_current_user`: без
    куки её ещё может пропустить X-Service-Token. Подмена `get_current_user`
    здесь ничего не даёт, тест ловил бы 401 там, где проверяет 403.
    """
    app.dependency_overrides[security.get_current_user_optional] = mock_admin_user


def as_plain() -> None:
    app.dependency_overrides[security.get_current_user_optional] = mock_plain_user


# --- Вид характеристики ---

def test_kind_follows_value_type():
    assert kind_of("number").value == "number"
    assert kind_of("enum").value == "enum"
    assert kind_of("color").value == "color"
    assert kind_of("bool").value == "bool"


def test_unknown_value_type_falls_back_to_text():
    """Неизвестный тип не должен попадать в фильтры: text туда не идёт."""
    assert kind_of("что-то новое").value == "text"


# --- Дерево ---

@patch("app.services.categories.CategoryService.get_spec_tree", new_callable=AsyncMock)
def test_tree_requires_admin(mock_tree, client):
    as_plain()
    resp = client.get("/api/admin/catalog-attributes/tree")
    assert resp.status_code == 403
    mock_tree.assert_not_called()


@patch("app.services.categories.CategoryService.get_spec_tree", new_callable=AsyncMock)
def test_tree_returns_nodes_with_their_own_attributes(mock_tree, client):
    as_admin()
    mock_tree.return_value = CatalogAttributesTree(
        categories=[
            CatalogCategoryNode(
                id=22, name="Освещение", parent_id=None, depth=1,
                is_leaf=False, is_verified=True, product_count=0,
                attributes=[
                    CategoryAttributeNode(
                        attribute_id=7, name="Цвет", value_type="color",
                        kind=kind_of("color"), unit=None, filter_type="color",
                        is_required=True, sort_order=0,
                        values_total=323, values_canonical=12, filled_count=0,
                    )
                ],
            ),
            CatalogCategoryNode(
                id=171, name="Лампочки", parent_id=22, depth=2,
                is_leaf=True, is_verified=True, product_count=182,
                attributes=[],
            ),
        ]
    )

    resp = client.get("/api/admin/catalog-attributes/tree")
    assert resp.status_code == 200
    body = resp.json()

    assert [c["id"] for c in body["categories"]] == [22, 171]
    # Унаследованное не разворачивается: у листа свой набор пуст, «Цвет»
    # остаётся объявленным на предке, и экран поднимается по parent_id сам.
    assert body["categories"][1]["attributes"] == []
    assert body["categories"][1]["parent_id"] == 22


@patch("app.services.categories.CategoryService.get_spec_tree", new_callable=AsyncMock)
def test_tree_sends_counts_not_percent(mock_tree, client):
    """Долю считает экран: у категории без товаров она неизвестна, а не ноль."""
    as_admin()
    mock_tree.return_value = CatalogAttributesTree(
        categories=[
            CatalogCategoryNode(
                id=1, name="Пустая", parent_id=None, depth=1,
                is_leaf=True, is_verified=True, product_count=0,
                attributes=[
                    CategoryAttributeNode(
                        attribute_id=3, name="Ширина", value_type="number",
                        kind=kind_of("number"), unit="мм", filter_type="range",
                        is_required=True, sort_order=0,
                        values_total=0, values_canonical=0, filled_count=0,
                    )
                ],
            )
        ]
    )

    attr = client.get("/api/admin/catalog-attributes/tree").json()["categories"][0]["attributes"][0]
    assert "filled_count" in attr
    assert "filled_percent" not in attr


@patch("app.services.categories.CategoryService.get_spec_tree", new_callable=AsyncMock)
def test_tree_carries_the_dictionary_with_product_counts(mock_tree, client):
    """Подсказка «встречается в товарах» стоит на этом числе."""
    as_admin()
    mock_tree.return_value = CatalogAttributesTree(
        categories=[],
        dictionary=[
            DictionaryAttribute(
                id=2, name="Цвет изделия", value_type="color",
                kind=kind_of("color"), unit=None, product_count=3020,
            )
        ],
    )

    body = client.get("/api/admin/catalog-attributes/tree").json()
    assert body["dictionary"][0]["name"] == "Цвет изделия"
    assert body["dictionary"][0]["product_count"] == 3020
    assert body["dictionary"][0]["kind"] == "color"


@pytest.mark.asyncio
async def test_spec_tree_service_fills_the_dictionary():
    repo = MagicMock(spec=CategoryRepository)
    repo.get_spec_tree = AsyncMock(return_value=[])
    repo.get_dictionary_usage = AsyncMock(return_value=[{
        "id": 3, "name": "Цветовая температура, К", "value_type": "color",
        "unit": None, "product_count": 1752,
    }])

    tree = await CategoryService(repo, AsyncMock()).get_spec_tree()

    assert tree.dictionary[0].product_count == 1752
    assert tree.dictionary[0].kind.value == "color"


@pytest.mark.asyncio
async def test_spec_tree_service_carries_leaf_fill_and_pending_values():
    """Унаследованная строка показывает товары листа, а кнопка «Значения» — очередь."""
    repo = MagicMock(spec=CategoryRepository)
    repo.get_dictionary_usage = AsyncMock(return_value=[])
    repo.get_spec_tree = AsyncMock(return_value=[{
        "id": 572, "name": "Рулонные обои", "parent_id": 24, "depth": 3,
        "is_leaf": True, "is_verified": True, "product_count": 5772,
        # jsonb_object_agg отдаёт ключи строками
        "filled": {"53": 5513, "985": 5656},
        "attributes": [{
            "attribute_id": 53, "name": "Цвет", "value_type": "color", "unit": None,
            "filter_type": "color", "is_required": True, "sort_order": 0,
            "values_total": 47, "values_canonical": 31, "values_pending": 16, "filled_count": 5513,
        }],
    }])

    node = (await CategoryService(repo, AsyncMock()).get_spec_tree()).categories[0]

    assert node.filled == {53: 5513, 985: 5656}
    assert node.attributes[0].values_pending == 16


@pytest.mark.asyncio
async def test_spec_tree_query_counts_fill_per_node_and_pending_values():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[{
        "id": 1, "name": "Пустая", "parent_id": None, "depth": 1, "is_leaf": True,
        "is_verified": True, "product_count": 0, "attributes": "[]", "filled": None,
    }])

    rows = await CategoryRepository(pool).get_spec_tree()

    # У категории без товаров заполненности нет: пустой объект, а не None.
    assert rows[0]["filled"] == {}
    sql = pool.fetch.call_args.args[0]
    assert "jsonb_object_agg" in sql
    # Очередь и заполненность — по одному проходу связей, и только по важным.
    assert "links AS MATERIALIZED" in sql
    assert "WHERE NOT is_canonical" in sql
    assert "FROM mydb.category_attributes" in sql


@pytest.mark.asyncio
async def test_dictionary_usage_counts_products_through_values():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[{
        "id": 2, "name": "Цвет изделия", "value_type": "color",
        "unit": None, "product_count": 3020,
    }])

    rows = await CategoryRepository(pool).get_dictionary_usage()

    assert rows[0]["product_count"] == 3020
    assert "product_attributes" in pool.fetch.call_args.args[0]


# --- Набор категории ---

@patch("app.services.categories.CategoryService.set_attributes", new_callable=AsyncMock)
def test_put_attributes_requires_admin(mock_set, client):
    as_plain()
    resp = client.put("/api/categories/171/attributes", json={"attributes": []})
    assert resp.status_code == 403
    mock_set.assert_not_called()


@patch("app.services.categories.CategoryService.set_attributes", new_callable=AsyncMock)
def test_put_attributes_saves_whole_set(mock_set, client):
    as_admin()
    resp = client.put(
        "/api/categories/171/attributes",
        json={
            "attributes": [
                {"attribute_id": 12, "is_required": True, "sort_order": 0},
                {"attribute_id": 7, "is_required": False, "sort_order": 1},
            ]
        },
    )
    assert resp.status_code == 204

    category_id, bindings = mock_set.call_args.args
    assert category_id == 171
    assert [b.attribute_id for b in bindings] == [12, 7]
    assert [b.is_required for b in bindings] == [True, False]


@patch("app.services.categories.CategoryService.set_attributes", new_callable=AsyncMock)
def test_empty_set_clears_the_category(mock_set, client):
    """Пустой набор — это «здесь ничего не обязательно», а не «не трогай»."""
    as_admin()
    resp = client.put("/api/categories/171/attributes", json={"attributes": []})
    assert resp.status_code == 204
    assert mock_set.call_args.args == (171, [])


def test_binding_is_required_by_default():
    """Всё, что внесено в категорию, и есть требование: экран поле не шлёт."""
    assert CategoryAttributeBinding(attribute_id=5).is_required is True


@patch("app.services.categories.CategoryService.set_attributes", new_callable=AsyncMock)
def test_put_without_is_required_saves_required(mock_set, client):
    as_admin()
    resp = client.put(
        "/api/categories/171/attributes",
        json={"attributes": [{"attribute_id": 12, "sort_order": 0}]},
    )
    assert resp.status_code == 204
    assert mock_set.call_args.args[1][0].is_required is True


# --- Словарь значений ---

@patch(
    "app.services.attributes.AttributeService.get_attribute_values_with_usage",
    new_callable=AsyncMock,
)
def test_values_usage_requires_admin(mock_usage, client):
    as_plain()
    resp = client.get("/api/attributes/5/values/usage")
    assert resp.status_code == 403
    mock_usage.assert_not_called()


@patch(
    "app.services.attributes.AttributeService.get_attribute_values_with_usage",
    new_callable=AsyncMock,
)
def test_values_usage_passes_category_through(mock_usage, client):
    as_admin()
    mock_usage.return_value = [
        {"id": 1, "display_value": "Лофт", "color_hex": None,
         "numeric_value": None, "is_canonical": True, "product_count": 528},
    ]

    resp = client.get("/api/attributes/5/values/usage?category_id=171")
    assert resp.status_code == 200
    assert mock_usage.call_args.args == (5, 171)
    assert resp.json()[0]["product_count"] == 528


@patch("app.services.attributes.AttributeService.update_value", new_callable=AsyncMock)
def test_marking_value_canonical_requires_admin(mock_update, client):
    as_plain()
    resp = client.patch("/api/attributes/values/1", json={"is_canonical": True})
    assert resp.status_code == 403
    mock_update.assert_not_called()


@patch("app.services.attributes.AttributeService.update_value", new_callable=AsyncMock)
def test_value_can_be_dropped_from_the_dictionary(mock_update, client):
    """`false` обязан доехать до сервиса: значение выводят из словаря так же,
    как вводят, а `if value.is_canonical` проглотил бы снятие."""
    as_admin()
    mock_update.return_value = {
        "id": 1, "attribute_id": 5, "display_value": "Испанский дворик",
        "color_hex": None, "numeric_value": None, "base_color_id": None,
        "is_canonical": False, "created_at": "2026-09-08T00:00:00",
    }

    resp = client.patch("/api/attributes/values/1", json={"is_canonical": False})
    assert resp.status_code == 200
    assert mock_update.call_args.args[1].is_canonical is False
    assert resp.json()["is_canonical"] is False


# --- Выгрузка для нейронки ---

@patch("app.services.categories.CategoryService.get_catalog_spec", new_callable=AsyncMock)
def test_catalog_spec_needs_the_service_token(mock_spec, client):
    resp = client.get("/internal/catalog-spec")
    assert resp.status_code == 403
    mock_spec.assert_not_called()


@patch("app.services.categories.CategoryService.get_catalog_spec", new_callable=AsyncMock)
def test_catalog_spec_carries_units_and_dictionaries(mock_spec, client):
    mock_spec.return_value = CatalogSpec(
        categories=[
            CatalogSpecCategory(
                id=171, name="Лампочки", path=["Освещение", "Лампочки"],
                attributes=[
                    CatalogSpecAttribute(
                        name="Мощность", kind=kind_of("number"), unit="Вт",
                        required=True, values=[],
                    ),
                    CatalogSpecAttribute(
                        name="Цоколь", kind=kind_of("enum"), unit=None,
                        required=True, values=["E14", "E27", "GU10"],
                    ),
                ],
            )
        ]
    )

    resp = client.get(
        "/internal/catalog-spec",
        headers={"X-Admin-Token": "test_admin_token_for_testing"},
    )
    assert resp.status_code == 200
    category = resp.json()["categories"][0]

    assert category["path"] == ["Освещение", "Лампочки"]
    # Единица живёт отдельно от имени: в базе характеристика называлась
    # «Мощность, Вт», и рядом с ней жила «Мощность» как другой объект.
    assert category["attributes"][0]["name"] == "Мощность"
    assert category["attributes"][0]["unit"] == "Вт"
    assert category["attributes"][1]["values"] == ["E14", "E27", "GU10"]


# --- jsonb из агрегата ---
#
# Пул приложения регистрирует декодер jsonb (app/database.py::init_db), поэтому
# jsonb_agg приезжает готовым списком. Проверочный скрипт ходил своим пулом без
# кодека, получал строку — и json.loads в репозитории работал у него и падал в
# приложении: TypeError: the JSON object must be str, bytes or bytearray, not list.

def test_decoded_jsonb_passes_through():
    """Пул с кодеком отдаёт список — трогать его не надо."""
    rows = [{"name": "Цвет"}]
    assert _decode_jsonb(rows) is rows


def test_jsonb_string_is_parsed():
    """Пул без кодека отдаёт ту же колонку строкой."""
    assert _decode_jsonb('[{"name": "Цвет"}]') == [{"name": "Цвет"}]


def test_missing_jsonb_becomes_empty_list():
    """У узла без объявленных характеристик агрегат пуст, а не отсутствует."""
    assert _decode_jsonb(None) == []


@pytest.mark.asyncio
async def test_spec_tree_survives_the_app_pool():
    """Форма строки ровно та, что отдаёт пул приложения: attributes уже список."""
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[{
        "id": 171, "name": "Лампочки", "parent_id": 22, "depth": 2,
        "is_verified": True, "is_leaf": True, "product_count": 182,
        "attributes": [{
            "attribute_id": 12, "name": "Мощность", "value_type": "number",
            "unit": "Вт", "filter_type": "range", "is_required": True,
            "sort_order": 0, "values_total": 0, "values_canonical": 0,
            "filled_count": 12,
        }],
        "filled": {"12": 12},
    }])

    rows = await CategoryRepository(pool).get_spec_tree()
    assert rows[0]["attributes"][0]["name"] == "Мощность"
    assert rows[0]["filled"] == {"12": 12}


@pytest.mark.asyncio
async def test_spec_for_leaves_survives_the_app_pool():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[{
        "id": 171, "name": "Лампочки", "path": ["Освещение", "Лампочки"],
        "attributes": [{
            "name": "Цоколь", "value_type": "enum", "unit": None,
            "required": True, "values": ["E14", "E27"],
        }],
    }])

    rows = await CategoryRepository(pool).get_spec_for_leaves()
    assert rows[0]["attributes"][0]["values"] == ["E14", "E27"]
