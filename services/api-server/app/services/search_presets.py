"""Сервис пресетов поиска. Источник правды — БД, Typesense — зеркало.

Каждое изменение синхронно пушится в Typesense сырым api_call — ресурса
client.presets в typesense-python 2.0.0 нет. Порядок в upsert: сначала БД, потом
Typesense. Если пуш упал, строка в БД остаётся (живой поиск работает по старому
пресету), наверх летит TypesensePushError → роутер отдаёт 502.
"""
from __future__ import annotations

import asyncio
from typing import Callable

from app.exceptions import TypesensePushError
from app.models.search_presets import (
    PresetSyncResponse,
    PresetSyncResult,
    SearchPresetRow,
)
from app.repositories.search_presets import SearchPresetRepository
from app.typesense.client import get_typesense_client
from app.utils.logging import get_logger

logger = get_logger("services.search_presets")


class SearchPresetService:
    def __init__(
        self,
        repo: SearchPresetRepository,
        *,
        client_factory: Callable[[], object] = get_typesense_client,
    ) -> None:
        self._repo = repo
        self._client_factory = client_factory

    # ─── Typesense-примитивы (sync api_call, обёрнутый в to_thread) ──────────

    async def _ts_put(self, name: str, value: dict) -> None:
        # None-поля выбрасываем здесь, а не у вызывающих: это единственная точка
        # записи в Typesense, и через неё идёт в том числе resync из БД, где могли
        # осесть null от старых сохранений. Typesense принимает такой пресет молча,
        # а потом отвечает 400 "search parameters are malformed" на каждый поиск.
        clean = {k: v for k, v in value.items() if v is not None}
        client = self._client_factory()
        await asyncio.to_thread(
            client.api_call.put,
            f"/presets/{name}",
            entity_type=dict,
            body={"value": clean},
        )

    async def _ts_delete(self, name: str) -> None:
        client = self._client_factory()
        try:
            await asyncio.to_thread(
                client.api_call.delete, f"/presets/{name}", entity_type=dict
            )
        except Exception as e:
            # Идемпотентность: нет пресета в Typesense — не ошибка
            logger.info(f"[{name}] удаление пресета из Typesense: {e}")

    async def _ts_list(self) -> dict[str, dict]:
        client = self._client_factory()
        resp = await asyncio.to_thread(
            client.api_call.get, "/presets", entity_type=dict
        )
        return {p["name"]: p.get("value", {}) for p in resp.get("presets", [])}

    # ─── CRUD ────────────────────────────────────────────────────────────────

    async def get(self, name: str) -> dict | None:
        return await self._repo.get(name)

    async def upsert(self, name: str, value: dict, *, updated_by: int | None) -> dict:
        row = await self._repo.upsert(name, value, updated_by=updated_by)
        try:
            await self._ts_put(name, value)
        except Exception as e:
            logger.error(f"[{name}] пресет сохранён в БД, пуш в Typesense упал: {e}")
            raise TypesensePushError(
                f"Пресет '{name}' сохранён в БД, но не доехал до Typesense: {e}. "
                "Повторите или запустите resync."
            ) from e
        return row

    async def delete(self, name: str) -> None:
        await self._repo.delete(name)
        await self._ts_delete(name)

    # ─── List / sync ───────────────────────────────────────────────────────

    async def list_presets(self, source: str = "both") -> list[SearchPresetRow]:
        db_rows = {r["name"]: r["value"] for r in await self._repo.list_all()} \
            if source in ("both", "db") else {}
        ts_rows = await self._ts_list() if source in ("both", "typesense") else {}

        if source == "db":
            return [SearchPresetRow(name=n, value=v, in_db=True) for n, v in db_rows.items()]
        if source == "typesense":
            return [SearchPresetRow(name=n, value=v, in_db=False, in_typesense=True)
                    for n, v in ts_rows.items()]

        out: list[SearchPresetRow] = []
        for name in sorted(set(db_rows) | set(ts_rows)):
            in_db = name in db_rows
            in_ts = name in ts_rows
            # True/False только когда есть с чем сравнивать (обе стороны);
            # иначе None — «сравнение неприменимо», а не «различаются».
            match = db_rows[name] == ts_rows[name] if (in_db and in_ts) else None
            out.append(SearchPresetRow(
                name=name,
                value=db_rows.get(name, ts_rows.get(name, {})),
                in_db=in_db,
                in_typesense=in_ts,
                values_match=match,
            ))
        return out

    async def resync(self, *, delete_missing: bool = False) -> PresetSyncResponse:
        """Синхронизировать Typesense из БД.

        Без delete_missing добавляет только отсутствующие в Typesense пресеты.
        С delete_missing полностью зеркалирует БД: обновляет пресеты и удаляет лишние.
        """
        db_rows = {r["name"]: r["value"] for r in await self._repo.list_all()}
        ts_rows = await self._ts_list()
        results: list[PresetSyncResult] = []

        names_to_upsert = db_rows if delete_missing else {
            name: value for name, value in db_rows.items() if name not in ts_rows
        }
        for name, value in names_to_upsert.items():
            try:
                await self._ts_put(name, value)
                results.append(PresetSyncResult(name=name, action="upserted"))
            except Exception as e:
                results.append(PresetSyncResult(name=name, action="error", error=str(e)))

        if not delete_missing:
            results.extend(
                PresetSyncResult(name=name, action="skipped")
                for name in sorted(db_rows.keys() & ts_rows.keys())
            )
            return _tally(results)

        for name in sorted(ts_rows.keys() - db_rows.keys()):
            try:
                await self._ts_delete(name)
                results.append(PresetSyncResult(name=name, action="deleted"))
            except Exception as e:
                results.append(PresetSyncResult(name=name, action="error", error=str(e)))

        return _tally(results)

    async def import_from_typesense(
        self, *, delete_missing: bool = False
    ) -> PresetSyncResponse:
        """Синхронизировать БД из Typesense.

        Без delete_missing добавляет только отсутствующие в БД пресеты.
        С delete_missing полностью зеркалирует Typesense: обновляет пресеты и удаляет лишние.
        Значения сохраняются как есть, без Pydantic-валидации, чтобы импортировать любой
        существующий пресет Typesense.
        """
        ts_rows = await self._ts_list()
        db_rows = {r["name"]: r["value"] for r in await self._repo.list_all()}
        results: list[PresetSyncResult] = []

        names_to_upsert = ts_rows if delete_missing else {
            name: value for name, value in ts_rows.items() if name not in db_rows
        }
        for name, value in names_to_upsert.items():
            try:
                await self._repo.upsert(name, value, updated_by=None)
                results.append(PresetSyncResult(name=name, action="upserted"))
            except Exception as e:
                results.append(PresetSyncResult(name=name, action="error", error=str(e)))

        if not delete_missing:
            results.extend(
                PresetSyncResult(name=name, action="skipped")
                for name in sorted(ts_rows.keys() & db_rows.keys())
            )
            return _tally(results)

        for name in sorted(db_rows.keys() - ts_rows.keys()):
            try:
                await self._repo.delete(name)
                results.append(PresetSyncResult(name=name, action="deleted"))
            except Exception as e:
                results.append(PresetSyncResult(name=name, action="error", error=str(e)))

        return _tally(results)


def _tally(results: list[PresetSyncResult]) -> PresetSyncResponse:
    return PresetSyncResponse(
        results=results,
        total_upserted=sum(1 for r in results if r.action == "upserted"),
        total_deleted=sum(1 for r in results if r.action == "deleted"),
        total_errors=sum(1 for r in results if r.action == "error"),
    )
