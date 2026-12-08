"""CRUD and bidirectional synchronization for Typesense stopword sets."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Literal

from typesense.exceptions import ObjectNotFound

from app.exceptions import TypesensePushError
from app.models.typesense_stopwords import (
    TypesenseStopwordSet,
    TypesenseStopwordSyncResponse,
    TypesenseStopwordSyncResult,
)
from app.repositories.typesense_stopwords import TypesenseStopwordRepository
from app.typesense.client import get_typesense_client
from app.utils.logging import get_logger

logger = get_logger("services.typesense_stopwords")


class TypesenseStopwordService:
    def __init__(
        self,
        repo: TypesenseStopwordRepository,
        *,
        client_factory: Callable[[], object] = get_typesense_client,
    ) -> None:
        self._repo = repo
        self._client_factory = client_factory

    @staticmethod
    def _value_from_typesense(item: dict) -> dict:
        value = {"stopwords": list(item.get("stopwords") or [])}
        if item.get("locale") is not None:
            value["locale"] = item["locale"]
        return value

    @staticmethod
    def _response_row(
        name: str,
        value: dict,
        *,
        in_db: bool,
        in_typesense: bool | None = None,
        values_match: bool | None = None,
    ) -> TypesenseStopwordSet:
        return TypesenseStopwordSet(
            id=name,
            **value,
            in_db=in_db,
            in_typesense=in_typesense,
            values_match=values_match,
        )

    async def _ts_list(self) -> dict[str, dict]:
        client = self._client_factory()
        response = await asyncio.to_thread(client.stopwords.retrieve)
        return {
            item["id"]: self._value_from_typesense(item)
            for item in response.get("stopwords", [])
            if item.get("id")
        }

    async def _ts_put(self, name: str, value: dict) -> dict:
        client = self._client_factory()
        response = await asyncio.to_thread(
            client.stopwords.upsert,
            name,
            {key: item for key, item in value.items() if item is not None},
        )
        return self._value_from_typesense(response)

    async def _ts_delete(self, name: str) -> bool:
        client = self._client_factory()
        try:
            await asyncio.to_thread(client.stopwords[name].delete)
        except ObjectNotFound:
            return False
        return True

    async def get(self, name: str) -> TypesenseStopwordSet | None:
        row = await self._repo.get(name)
        if row is None:
            return None
        return self._response_row(name, row["value"], in_db=True)

    async def upsert(
        self,
        name: str,
        value: dict,
        *,
        updated_by: int | None,
    ) -> TypesenseStopwordSet:
        row = await self._repo.upsert(name, value, updated_by=updated_by)
        try:
            canonical = await self._ts_put(name, value)
        except Exception as exc:
            logger.error(
                f"[{name}] стоп-слова сохранены в БД, но push в Typesense упал: {exc}"
            )
            raise TypesensePushError(
                f"Набор '{name}' сохранён в БД, но не дошёл до Typesense: {exc}. "
                "Повторите запрос или запустите синхронизацию."
            ) from exc
        marked = await self._repo.mark_synced(name, value, canonical)
        return self._response_row(
            name,
            row["value"],
            in_db=True,
            in_typesense=True,
            values_match=marked,
        )

    async def delete(self, name: str) -> bool:
        deleted_from_db = await self._repo.delete(name)
        deleted_from_typesense = await self._ts_delete(name)
        return deleted_from_db or deleted_from_typesense

    async def list_all(self, source: str = "both") -> list[TypesenseStopwordSet]:
        db_rows = (
            {row["name"]: row for row in await self._repo.list_all()}
            if source in {"both", "db"}
            else {}
        )
        ts_rows = await self._ts_list() if source in {"both", "typesense"} else {}

        if source == "db":
            return [
                self._response_row(name, row["value"], in_db=True)
                for name, row in db_rows.items()
            ]
        if source == "typesense":
            return [
                self._response_row(
                    name, value, in_db=False, in_typesense=True
                )
                for name, value in ts_rows.items()
            ]

        return [
            self._response_row(
                name,
                db_rows[name]["value"] if name in db_rows else ts_rows[name],
                in_db=name in db_rows,
                in_typesense=name in ts_rows,
                values_match=(
                    db_rows[name].get("typesense_value") is not None
                    and db_rows[name]["typesense_value"] == ts_rows[name]
                    if name in db_rows and name in ts_rows
                    else None
                ),
            )
            for name in sorted(set(db_rows) | set(ts_rows))
        ]

    async def sync(
        self,
        *,
        source: Literal["db", "typesense"],
        delete_missing: bool = False,
    ) -> TypesenseStopwordSyncResponse:
        db_rows = {
            row["name"]: row for row in await self._repo.list_all()
        }
        ts_rows = await self._ts_list()
        results: list[TypesenseStopwordSyncResult] = []

        if source == "db":
            for name, row in db_rows.items():
                if (
                    name in ts_rows
                    and row.get("typesense_value") is not None
                    and row["typesense_value"] == ts_rows[name]
                ):
                    results.append(
                        TypesenseStopwordSyncResult(name=name, action="skipped")
                    )
                    continue
                try:
                    canonical = await self._ts_put(name, row["value"])
                    await self._repo.mark_synced(name, row["value"], canonical)
                    results.append(
                        TypesenseStopwordSyncResult(name=name, action="upserted")
                    )
                except Exception as exc:
                    results.append(
                        TypesenseStopwordSyncResult(
                            name=name, action="error", error=str(exc)
                        )
                    )

            for name in sorted(ts_rows.keys() - db_rows.keys()):
                if not delete_missing:
                    results.append(
                        TypesenseStopwordSyncResult(name=name, action="skipped")
                    )
                    continue
                try:
                    await self._ts_delete(name)
                    results.append(
                        TypesenseStopwordSyncResult(name=name, action="deleted")
                    )
                except Exception as exc:
                    results.append(
                        TypesenseStopwordSyncResult(
                            name=name, action="error", error=str(exc)
                        )
                    )
        else:
            for name, value in ts_rows.items():
                row = db_rows.get(name)
                if (
                    row is not None
                    and row.get("typesense_value") is not None
                    and row["typesense_value"] == value
                ):
                    results.append(
                        TypesenseStopwordSyncResult(name=name, action="skipped")
                    )
                    continue
                try:
                    await self._repo.upsert(
                        name,
                        value,
                        updated_by=None,
                        typesense_value=value,
                    )
                    results.append(
                        TypesenseStopwordSyncResult(name=name, action="upserted")
                    )
                except Exception as exc:
                    results.append(
                        TypesenseStopwordSyncResult(
                            name=name, action="error", error=str(exc)
                        )
                    )

            for name in sorted(db_rows.keys() - ts_rows.keys()):
                if not delete_missing:
                    results.append(
                        TypesenseStopwordSyncResult(name=name, action="skipped")
                    )
                    continue
                try:
                    await self._repo.delete(name)
                    results.append(
                        TypesenseStopwordSyncResult(name=name, action="deleted")
                    )
                except Exception as exc:
                    results.append(
                        TypesenseStopwordSyncResult(
                            name=name, action="error", error=str(exc)
                        )
                    )

        return TypesenseStopwordSyncResponse(
            source=source,
            results=results,
            total_upserted=sum(result.action == "upserted" for result in results),
            total_deleted=sum(result.action == "deleted" for result in results),
            total_errors=sum(result.action == "error" for result in results),
        )