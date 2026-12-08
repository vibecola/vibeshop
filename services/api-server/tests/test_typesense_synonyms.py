from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from app.exceptions import TypesensePushError
from app.models.typesense_synonyms import TypesenseSynonymValue
from app.repositories.typesense_synonyms import TypesenseSynonymRepository
from app.services.typesense_synonyms import TypesenseSynonymService


def _service(*, response=None, all_sets=None, collections=None, put_error=None):
    repo = AsyncMock()
    client = MagicMock()
    raw_response = response or {"synonyms": []}
    items = (
        raw_response.get("synonyms", [])
        if isinstance(raw_response, dict)
        else raw_response
    )

    def get(path, **kwargs):
        if path == "/collections":
            return collections or []
        if path.startswith("/collections/"):
            return {"synonym_sets": []}
        if path == "/synonym_sets":
            return (
                all_sets
                if all_sets is not None
                else [{"name": "products_synonyms_index", "items": items}]
            )
        return items

    client.api_call.get.side_effect = get
    client.api_call.put.side_effect = put_error
    return TypesenseSynonymService(repo, client_factory=lambda: client), repo, client


def test_synonym_value_normalizes_terms():
    value = TypesenseSynonymValue(synonyms=[" диван ", "софа"])
    assert value.synonyms == ["диван", "софа"]


def test_one_way_synonym_allows_single_replacement():
    value = TypesenseSynonymValue(root="телефон", synonyms=["смартфон"])
    assert value.root == "телефон"


def test_multi_way_synonym_requires_two_terms():
    with pytest.raises(ValidationError):
        TypesenseSynonymValue(synonyms=["диван"])


@pytest.mark.asyncio
async def test_upsert_writes_db_then_typesense():
    service, repo, client = _service()
    value = {"synonyms": ["диван", "софа"]}
    repo.upsert.return_value = {
        "collection": "products",
        "name": "sofa",
        "value": value,
    }

    await service.upsert("products", "sofa", value, updated_by=7)

    repo.upsert.assert_awaited_once_with(
        "products", "sofa", value, updated_by=7
    )
    client.api_call.put.assert_called_once_with(
        "/synonym_sets/products_synonyms_index/items/sofa",
        entity_type=dict,
        body={"id": "sofa", **value},
    )
    client.api_call.patch.assert_called_once_with(
        "/collections/products",
        entity_type=dict,
        body={"synonym_sets": ["products_synonyms_index"]},
    )


@pytest.mark.asyncio
async def test_upsert_failure_keeps_db_row_and_raises():
    service, repo, _ = _service(put_error=RuntimeError("unavailable"))
    value = {"synonyms": ["диван", "софа"]}
    repo.upsert.return_value = {
        "collection": "products",
        "name": "sofa",
        "value": value,
    }

    with pytest.raises(TypesensePushError):
        await service.upsert("products", "sofa", value, updated_by=7)

    repo.upsert.assert_awaited_once()


@pytest.mark.asyncio
async def test_list_both_reports_drift_and_typesense_only_rows():
    db_value = {"synonyms": ["диван", "софа"]}
    ts_value = {"synonyms": ["диван", "канапе"]}
    service, repo, _ = _service(
        response={
            "synonyms": [
                {"id": "shared", **ts_value},
                {"id": "ts-only", "synonyms": ["стол", "столик"]},
            ]
        }
    )
    repo.list_all.return_value = [
        {"collection": "products", "name": "shared", "value": db_value}
    ]

    rows = await service.list_synonyms("products")
    by_name = {row.name: row for row in rows}

    assert by_name["shared"].values_match is False
    assert by_name["ts-only"].in_db is False
    assert by_name["ts-only"].in_typesense is True


@pytest.mark.asyncio
async def test_list_both_includes_items_from_unlinked_synonym_sets():
    service, repo, _ = _service(
        all_sets=[
            {
                "name": "products_synonyms_index",
                "items": [
                    {"id": "linked", "synonyms": ["sofa", "couch"]},
                ],
            },
            {
                "name": "unlinked-set",
                "items": [
                    {"id": "orphan", "synonyms": ["table", "desk"]},
                ],
            },
        ]
    )
    repo.list_all.return_value = []

    rows = await service.list_synonyms("products")
    by_name = {row.name: row for row in rows}

    assert by_name["linked"].typesense_set == "products_synonyms_index"
    assert by_name["orphan"].typesense_set == "unlinked-set"
    assert by_name["orphan"].in_db is False
    assert by_name["orphan"].in_typesense is True


@pytest.mark.asyncio
async def test_list_reports_collections_linked_to_each_synonym_set():
    service, repo, _ = _service(
        all_sets=[
            {
                "name": "shared-set",
                "items": [{"id": "shared", "synonyms": ["sofa", "couch"]}],
            }
        ],
        collections=[
            {"name": "products", "synonym_sets": ["shared-set"]},
            {"name": "articles", "synonym_sets": ["shared-set"]},
        ],
    )
    repo.list_all.return_value = []

    rows = await service.list_synonyms("products")

    assert rows[0].linked_collections == ["articles", "products"]


@pytest.mark.asyncio
async def test_upsert_external_set_item_writes_directly_to_typesense():
    service, repo, client = _service()
    value = {"synonyms": ["table", "desk"]}

    row = await service.upsert_set_item("shared-set", "furniture", value)

    client.api_call.put.assert_called_once_with(
        "/synonym_sets/shared-set/items/furniture",
        entity_type=dict,
        body={"id": "furniture", **value},
    )
    repo.upsert.assert_not_awaited()
    assert row.typesense_set == "shared-set"


@pytest.mark.asyncio
async def test_delete_external_set_item_deletes_from_own_set():
    service, repo, client = _service()

    await service.delete_set_item("shared-set", "furniture")

    client.api_call.delete.assert_called_once_with(
        "/synonym_sets/shared-set/items/furniture", entity_type=dict
    )
    repo.delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_bind_and_unbind_set_preserve_other_collection_links():
    service, _, client = _service()
    client.api_call.get.side_effect = lambda path, **kwargs: {
        "synonym_sets": ["existing-set"]
    }

    linked = await service.set_collection_link("shared-set", "products", linked=True)
    unlinked = await service.set_collection_link(
        "existing-set", "products", linked=False
    )

    assert linked == ["existing-set", "shared-set"]
    assert unlinked == []
    assert client.api_call.patch.call_args_list[0].kwargs["body"] == {
        "synonym_sets": ["existing-set", "shared-set"]
    }
    assert client.api_call.patch.call_args_list[1].kwargs["body"] == {
        "synonym_sets": []
    }


@pytest.mark.asyncio
async def test_sync_db_as_source_overwrites_drift_and_prunes_target():
    db_value = {"synonyms": ["диван", "софа"]}
    service, repo, client = _service(
        response={
            "synonyms": [
                {"id": "shared", "synonyms": ["диван", "канапе"]},
                {"id": "orphan", "synonyms": ["стол", "столик"]},
            ]
        }
    )
    repo.list_all.return_value = [
        {"collection": "products", "name": "shared", "value": db_value}
    ]

    response = await service.sync(
        "products", source="db", delete_missing=True
    )

    assert response.total_upserted == 1
    assert response.total_deleted == 1
    client.api_call.put.assert_called_once()
    client.api_call.delete.assert_called_once_with(
        "/synonym_sets/products_synonyms_index/items/orphan", entity_type=dict
    )


@pytest.mark.asyncio
async def test_sync_typesense_as_source_updates_db_without_pruning():
    value = {"synonyms": ["диван", "софа"]}
    service, repo, _ = _service(
        response={"synonyms": [{"id": "shared", **value}]}
    )
    repo.list_all.return_value = [
        {
            "collection": "products",
            "name": "shared",
            "value": {"synonyms": ["диван", "канапе"]},
        },
        {
            "collection": "products",
            "name": "db-only",
            "value": {"synonyms": ["стол", "столик"]},
        },
    ]

    response = await service.sync(
        "products", source="typesense", delete_missing=False
    )

    repo.upsert.assert_awaited_once_with(
        "products", "shared", value, updated_by=None
    )
    repo.delete.assert_not_awaited()
    assert response.total_upserted == 1


@pytest.mark.asyncio
async def test_repository_uses_collection_and_name_as_key():
    pool = AsyncMock()
    pool.fetchrow.return_value = {
        "collection": "products",
        "name": "sofa",
        "value": {"synonyms": ["диван", "софа"]},
    }
    repository = TypesenseSynonymRepository(pool)

    await repository.get("products", "sofa")

    assert pool.fetchrow.await_args.args[1:] == ("products", "sofa")
