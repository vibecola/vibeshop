"""Установки по данным магазинов: чтение собранного.

Отдельная ручка, а не колонка в `/admin/analytics/installs`, и это не вопрос
удобства. Там — наш счётчик: установка, связанная с компанией через `ref` в
партнёрской ссылке. Здесь — счётчик магазина: все установки, включая органику,
но без единого способа узнать компанию. Сложение этих чисел удвоило бы
реальность, а соседство в одной таблице предложило бы его сделать.

Данные лежат в `mydb`, куда их складывает тянучка (`services/store_installs.py`),
и берутся отсюда готовыми: оба магазина отдают файлы раз в сутки, качать их в
момент открытия экрана было бы мегабайтами на каждое нажатие фильтра.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.clients import play_reports
from app.config import settings
from app.database import get_db_pool
from app.repositories.store_installs import StoreInstallsRepository
from app.utils.admin_auth import AdminUserDep
from app.utils.logging import get_logger

router = APIRouter(tags=["App Installs"])
logger = get_logger("routers.store_installs")

# Потолок периода. Десять лет, а не год: «всё время» — законный вопрос к этому
# экрану, а строк тут две на сутки, так что длинный период ничего не стоит.
_MAX_RANGE_DAYS = 3660


def _parse_day(value: str, field: str) -> date:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{field}: ожидается дата вида YYYY-MM-DD",
        )


def _source_status(state: dict | None, configured: bool) -> dict:
    """Состояние источника словами, а не флагом.

    Экран обязан различать три вещи, которые все выглядят как пустой график:
    источник не настроен, источник настроен и ждёт первых данных, источник
    сломан. Третье без текста ошибки не чинится, поэтому он едет наружу как
    есть — ручка админская, прятать от админа её собственную поломку незачем.
    """
    if not configured:
        return {"state": "not_configured", "error": None, "last_synced_at": None}
    if state is None:
        return {"state": "waiting", "error": None, "last_synced_at": None}
    if state.get("last_error"):
        # Данные могли быть собраны раньше: ошибка последнего захода не
        # отменяет уже записанных суток, и экран показывает и то и другое.
        return {
            "state": "error",
            "error": state["last_error"],
            "last_synced_at": state.get("last_synced_at"),
        }
    if state.get("last_synced_at") is None:
        return {"state": "waiting", "error": None, "last_synced_at": None}
    return {
        "state": "ok",
        "error": None,
        "last_synced_at": state["last_synced_at"],
    }


@router.get(
    "/admin/analytics/store-installs",
    summary="Установки по данным App Store и Google Play",
    description=(
        "Счётчик самих магазинов: установки и удаления по суткам, отдельно iOS "
        "и Android. Разбивки по компаниям здесь нет и быть не может — магазин "
        "знает рекламную кампанию, а не нашу компанию. Складывать с "
        "`/admin/analytics/installs` нельзя: это второй счётчик тех же установок."
    ),
)
async def store_installs(
    _: AdminUserDep,
    date_to: Annotated[str, Query(description="YYYY-MM-DD, включительно")],
    date_from: Annotated[
        str | None,
        Query(
            description=(
                "YYYY-MM-DD, включительно. Не передан — с первых собранных суток "
                "(«за всё время»)"
            )
        ),
    ] = None,
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> dict:
    """Суточный ряд по платформам плюс итоги и состояние обоих источников."""
    end = _parse_day(date_to, "date_to")
    repo = StoreInstallsRepository(pool)
    coverage = {c["platform"]: c for c in await repo.coverage()}
    if date_from is None:
        # «За всё время» начинается с первых собранных суток любой платформы, а
        # не с условной даты: ряд от выдуманного начала рисовал бы месяцы дыр.
        firsts = [c["first_day"] for c in coverage.values() if c.get("first_day")]
        start = min(firsts) if firsts else end
        start = min(start, end)
    else:
        start = _parse_day(date_from, "date_from")
    if end < start:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="date_to раньше date_from",
        )
    if (end - start) > timedelta(days=_MAX_RANGE_DAYS):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Период длиннее {_MAX_RANGE_DAYS} дней",
        )

    rows = await repo.read_range(start, end)
    states = {s["source"]: s for s in await repo.all_states()}

    # Ряд собирается по суткам периода, а не по строкам из базы: пропущенный
    # день обязан остаться дырой в графике. Ноль на его месте рисовал бы провал
    # установок там, где на самом деле не доехал файл.
    by_day: dict[date, dict] = {}
    for row in rows:
        day = by_day.setdefault(row["day"], {"day": row["day"].isoformat()})
        day[row["platform"]] = {
            "installs": row["installs"],
            "first_downloads": row["first_downloads"],
            "deletions": row["deletions"],
            "devices": row["devices"],
        }

    days = []
    cursor = start
    while cursor <= end:
        entry = by_day.get(cursor) or {"day": cursor.isoformat()}
        entry.setdefault("ios", None)
        entry.setdefault("android", None)
        days.append(entry)
        cursor += timedelta(days=1)

    # Итог — сумма того, что есть. None у платформы без единых суток в периоде:
    # «не посчитано» и «ноль установок» тут разные ответы, и ноль на месте
    # первого был бы самым заметным враньём на экране.
    totals: dict[str, dict] = {}
    for platform in ("ios", "android"):
        present = [d[platform] for d in days if d.get(platform)]
        totals[platform] = {
            "installs": sum(p["installs"] or 0 for p in present) if present else None,
            "first_downloads": _sum_present(present, "first_downloads"),
            "deletions": _sum_present(present, "deletions"),
            "days": len(present),
        }

    return {
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "days": days,
        "totals": totals,
        "sources": {
            "app_store": {
                **_source_status(
                    states.get("app_store"), bool(settings.APPSTORE_API_PRIVATE_KEY)
                ),
                "coverage": _coverage_of(coverage.get("ios")),
                # Снапшот истории — своя подписка со своим состоянием. Отдельно,
                # а не в общем `state`: пока Apple его готовит, свежие сутки уже
                # приезжают, и «ждём» на весь источник было бы неправдой.
                "history": _source_status(
                    states.get("app_store_snapshot"),
                    bool(settings.APPSTORE_API_PRIVATE_KEY),
                ),
                # Удаления — из другого отчёта Apple, и ломаться он может сам по
                # себе. Два состояния (свежие сутки и история) сводятся к одному:
                # экрану нужно «удаления не едут», а не какая из подписок.
                "deletions": _worst_status(
                    _source_status(
                        states.get("app_store_deletions"),
                        bool(settings.APPSTORE_API_PRIVATE_KEY),
                    ),
                    _source_status(
                        states.get("app_store_deletions_snapshot"),
                        bool(settings.APPSTORE_API_PRIVATE_KEY),
                    ),
                ),
            },
            "google_play": {
                **_source_status(
                    states.get("google_play"), play_reports.is_configured()
                ),
                "coverage": _coverage_of(coverage.get("android")),
            },
        },
    }


_STATUS_RANK = {"error": 0, "not_configured": 1, "waiting": 2, "ok": 3}


def _worst_status(*statuses: dict) -> dict:
    return min(statuses, key=lambda s: _STATUS_RANK[s["state"]])


def _sum_present(present: list[dict], key: str) -> int | None:
    """Сумма поля по суткам; None, если ни в одних его нет.

    У Android нет первых загрузок вовсе, и ноль там читался бы как «ни одной».
    """
    values = [p[key] for p in present if p.get(key) is not None]
    return sum(values) if values else None


def _coverage_of(row: dict | None) -> dict | None:
    if not row or not row.get("first_day"):
        return None
    return {
        "first_day": row["first_day"].isoformat(),
        "last_day": row["last_day"].isoformat(),
        "days": row["days"],
    }
