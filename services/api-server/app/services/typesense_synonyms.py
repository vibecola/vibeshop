"""CRUD and bidirectional synchronization for Typesense synonyms."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Literal
from urllib.parse import quote

from typesense.exceptions import ObjectNotFound

from app.exceptions import TypesensePushError
from app.models.typesense_synonyms import (
    TypesenseSynonymRow,
    TypesenseSynonymSyncResponse,
    TypesenseSynonymSyncResult,
)
from app.repositories.typesense_synonyms import TypesenseSynonymRepository
from app.typesense.client import get_typesense_client
from app.utils.logging import get_logger

logger = get_logger("services.typesense_synonyms")


class TypesenseSynonymService:
    def __init__(
        self,
        repo: TypesenseSynonymRepository,
        *,
        client_factory: Callable[[], object] = get_typesense_client,
    ) -> None:
        self._repo = repo
        self._client_factory = client_factory

    @staticmethod
    def _set_name(collection: str) -> str:
        # This is also the name used by Typesense v30 when migrating legacy
        # collection-scoped synonyms.
        return f"{collection}_synonyms_index"

    @staticmethod
    def _set_items_path(set_name: str, name: str | None = None) -> str:
        base = f"/synonym_sets/{quote(set_name, safe='')}/items"
        return f"{base}/{quote(name, safe='')}" if name is not None else base

    @classmethod
    def _items_path(cls, collection: str, name: str | None = None) -> str:
        return cls._set_items_path(cls._set_name(collection), name)

    async def _ensure_collection_link(self, client: object, collection: str) -> None:
        collection_path = f"/collections/{quote(collection, safe='')}"
        schema = await asyncio.to_thread(
            client.api_call.get, collection_path, entity_type=dict
        )
        set_name = self._set_name(collection)
        linked_sets = list(schema.get("synonym_sets") or [])
        if set_name in linked_sets:
            return
        await asyncio.to_thread(
            client.api_call.patch,
            collection_path,
            entity_type=dict,
            body={"synonym_sets": [*linked_sets, set_name]},
        )

    async def _ts_put_set(self, set_name: str, name: str, value: dict) -> object:
        client = self._client_factory()
        clean = {key: item for key, item in value.items() if item is not None}
        item = {"id": name, **clean}
        try:
            await asyncio.to_thread(
                client.api_call.put,
                self._set_items_path(set_name, name),
                entity_type=dict,
                body=item,
            )
        except ObjectNotFound:
            await asyncio.to_thread(
                client.api_call.put,
                f"/synonym_sets/{quote(set_name, safe='')}",
                entity_type=dict,
                body={"items": [item]},
            )
        return client

    async def _ts_put(self, collection: str, name: str, value: dict) -> None:
        client = await self._ts_put_set(self._set_name(collection), name, value)
        await self._ensure_collection_link(client, collection)

    async def _ts_delete_set(self, set_name: str, name: str) -> None:
        client = self._client_factory()
        try:
            await asyncio.to_thread(
                client.api_call.delete,
                self._set_items_path(set_name, name),
                entity_type=dict,
            )
        except ObjectNotFound:
            return

    async def _ts_delete(self, collection: str, name: str) -> None:
        await self._ts_delete_set(self._set_name(collection), name)

    async def _ts_list(self, collection: str) -> dict[str, dict]:
        client = self._client_factory()
        try:
            response = await asyncio.to_thread(
                client.api_call.get,
                self._items_path(collection),
                entity_type=list,
            )
        except ObjectNotFound:
            return {}
        items = response.get("items", []) if isinstance(response, dict) else response
        result: dict[str, dict] = {}
        for synonym in items:
            name = synonym.get("id")
            if not name:
                continue
            result[name] = {
                key: value
                for key, value in synonym.items()
                if key in {"synonyms", "root", "locale", "symbols_to_index"}
                and value is not None
            }
        return result

    async def _ts_list_all(self) -> list[tuple[str, str, dict]]:
        client = self._client_factory()
        try:
            response = await asyncio.to_thread(
                client.api_call.get,
                "/synonym_sets",
                entity_type=list,
            )
        except ObjectNotFound:
            return []
        synonym_sets = (
            response.get("synonym_sets", response.get("sets", []))
            if isinstance(response, dict)
            else response
        )
        result: list[tuple[str, str, dict]] = []
        for synonym_set in synonym_sets:
            set_name = synonym_set.get("name")
            if not set_name:
                continue
            for synonym in synonym_set.get("items") or []:
                name = synonym.get("id")
                if not name:
                    continue
                value = {
                    key: item
                    for key, item in synonym.items()
                    if key in {"synonyms", "root", "locale", "symbols_to_index"}
                    and item is not None
                }
                result.append((set_name, name, value))
        return result

    async def _ts_collection_links(self) -> dict[str, list[str]]:
        client = self._client_factory()
        response = await asyncio.to_thread(
            client.api_call.get,
            "/collections",
            entity_type=list,
        )
        collections = (
            response.get("collections", []) if isinstance(response, dict) else response
        )
        result: dict[str, list[str]] = {}
        for schema in collections:
            collection = schema.get("name")
            if not collection:
                continue
            for set_name in schema.get("synonym_sets") or []:
                result.setdefault(set_name, []).append(collection)
        return {
            set_name: sorted(collection_names)
            for set_name, collection_names in result.items()
        }

    async def upsert_set_item(
        self, set_name: str, name: str, value: dict
    ) -> TypesenseSynonymRow:
        await self._ts_put_set(set_name, name, value)
        links = await self._ts_collection_links()
        return TypesenseSynonymRow(
            name=name,
            value=value,
            in_db=False,
            in_typesense=True,
            typesense_set=set_name,
            linked_collections=links.get(set_name, []),
        )

    async def delete_set_item(self, set_name: str, name: str) -> None:
        await self._ts_delete_set(set_name, name)

    async def set_collection_link(
        self,
        set_name: str,
        collection: str,
        *,
        linked: bool,
    ) -> list[str]:
        client = self._client_factory()
        collection_path = f"/collections/{quote(collection, safe='')}"
        schema = await asyncio.to_thread(
            client.api_call.get, collection_path, entity_type=dict
        )
        current = list(schema.get("synonym_sets") or [])
        updated = list(current)
        if linked and set_name not in updated:
            updated.append(set_name)
        elif not linked:
            updated = [item for item in updated if item != set_name]
        if updated != current:
            await asyncio.to_thread(
                client.api_call.patch,
                collection_path,
                entity_type=dict,
                body={"synonym_sets": updated},
            )
        return updated

    async def get(self, collection: str, name: str) -> dict | None:
        return await self._repo.get(collection, name)

    async def upsert(
        self,
        collection: str,
        name: str,
        value: dict,
        *,
        updated_by: int | None,
    ) -> dict:
        row = await self._repo.upsert(
            collection, name, value, updated_by=updated_by
        )
        try:
            await self._ts_put(collection, name, value)
        except Exception as exc:
            logger.error(
                f"[{collection}/{name}] синоним сохранён в БД, "
                f"но push в Typesense упал: {exc}"
            )
            raise TypesensePushError(
                f"Синоним '{name}' сохранён в БД, но не дошёл до Typesense: "
                f"{exc}. Повторите запрос или запустите синхронизацию."
            ) from exc
        return row

    async def delete(self, collection: str, name: str) -> None:
        await self._repo.delete(collection, name)
        await self._ts_delete(collection, name)

    async def list_synonyms(
        self, collection: str, source: str = "both"
    ) -> list[TypesenseSynonymRow]:
        db_rows = (
            {row["name"]: row["value"] for row in await self._repo.list_all(collection)}
            if source in {"both", "db"}
            else {}
        )
        if source in {"both", "typesense"}:
            all_ts_rows, collection_links = await asyncio.gather(
                self._ts_list_all(), self._ts_collection_links()
            )
        else:
            all_ts_rows, collection_links = [], {}
        canonical_set = self._set_name(collection)
        ts_rows = {
            name: value
            for set_name, name, value in all_ts_rows
            if set_name == canonical_set
        }
        external_ts_rows = [
            (set_name, name, value)
            for set_name, name, value in all_ts_rows
            if set_name != canonical_set
        ]

        if source == "db":
            return [
                TypesenseSynonymRow(
                    collection=collection, name=name, value=value, in_db=True
                )
                for name, value in db_rows.items()
            ]
        if source == "typesense":
            return [
                TypesenseSynonymRow(
                    collection=collection,
                    name=name,
                    value=value,
                    in_db=False,
                    in_typesense=True,
                    typesense_set=set_name,
                    linked_collections=collection_links.get(set_name, []),
                )
                for set_name, name, value in sorted(
                    all_ts_rows, key=lambda row: (row[0], row[1])
                )
            ]

        rows = [
            TypesenseSynonymRow(
                collection=collection,
                name=name,
                value=db_rows.get(name, ts_rows.get(name, {})),
                in_db=name in db_rows,
                in_typesense=name in ts_rows,
                values_match=(
                    db_rows[name] == ts_rows[name]
                    if name in db_rows and name in ts_rows
                    else None
                ),
                typesense_set=canonical_set if name in ts_rows else None,
                linked_collections=collection_links.get(canonical_set, []),
            )
            for name in sorted(set(db_rows) | set(ts_rows))
        ]
        rows.extend(
            TypesenseSynonymRow(
                collection=collection,
                name=name,
                value=value,
                in_db=False,
                in_typesense=True,
                typesense_set=set_name,
                linked_collections=collection_links.get(set_name, []),
            )
            for set_name, name, value in sorted(
                external_ts_rows, key=lambda row: (row[0], row[1])
            )
        )
        return rows

    async def sync(
        self,
        collection: str,
        *,
        source: Literal["db", "typesense"],
        delete_missing: bool = False,
    ) -> TypesenseSynonymSyncResponse:
        db_rows = {
            row["name"]: row["value"]
            for row in await self._repo.list_all(collection)
        }
        ts_rows = await self._ts_list(collection)
        source_rows, target_rows = (
            (db_rows, ts_rows) if source == "db" else (ts_rows, db_rows)
        )
        results: list[TypesenseSynonymSyncResult] = []

        # An explicit source of truth also resolves changed values, not only missing rows.
        for name, value in source_rows.items():
            if target_rows.get(name) == value:
                results.append(
                    TypesenseSynonymSyncResult(name=name, action="skipped")
                )
                continue
            try:
                if source == "db":
                    await self._ts_put(collection, name, value)
                else:
                    await self._repo.upsert(
                        collection, name, value, updated_by=None
                    )
                results.append(
                    TypesenseSynonymSyncResult(name=name, action="upserted")
                )
            except Exception as exc:
                results.append(
                    TypesenseSynonymSyncResult(
                        name=name, action="error", error=str(exc)
                    )
                )

        for name in sorted(target_rows.keys() - source_rows.keys()):
            if not delete_missing:
                results.append(
                    TypesenseSynonymSyncResult(name=name, action="skipped")
                )
                continue
            try:
                if source == "db":
                    await self._ts_delete(collection, name)
                else:
                    await self._repo.delete(collection, name)
                results.append(
                    TypesenseSynonymSyncResult(name=name, action="deleted")
                )
            except Exception as exc:
                results.append(
                    TypesenseSynonymSyncResult(
                        name=name, action="error", error=str(exc)
                    )
                )

        if source_rows or (target_rows and not delete_missing):
            try:
                await self._ensure_collection_link(
                    self._client_factory(), collection
                )
            except Exception as exc:
                results.append(
                    TypesenseSynonymSyncResult(
                        name="__collection_link__",
                        action="error",
                        error=str(exc),
                    )
                )

        return TypesenseSynonymSyncResponse(
            collection=collection,
            source=source,
            results=results,
            total_upserted=sum(r.action == "upserted" for r in results),
            total_deleted=sum(r.action == "deleted" for r in results),
            total_errors=sum(r.action == "error" for r in results),
        )
