"""Установки по данным магазинов: хранение суточных чисел и состояния тянучки.

Таблицы — миграция 175. Числа тут NULLable насквозь: у App Store и Google Play
разный набор колонок, и ноль вместо отсутствующего числа врал бы ровно там, где
на него смотрят.
"""
from __future__ import annotations

from datetime import date

import asyncpg

#: Счётчики суток. Белый список: имена полей подставляются в SQL.
_COUNTERS = ("installs", "first_downloads", "deletions", "devices")


class StoreInstallsRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    # ---------------------------------------------------------------- данные

    async def upsert_days(
        self, platform: str, days: list[dict], *, overwrite: bool = True
    ) -> int:
        """Перезаписывает сутки целиком, а не докладывает к ним.

        Оба магазина уточняют свежие дни задним числом (у Apple это прямо
        сказано: день считается закрытым через двое суток). Прибавление к
        имеющемуся числу удваивало бы установки на каждом повторном заходе,
        поэтому здесь именно замена.

        `overwrite=False` — только заполнить пустое: недостающие сутки и
        незаполненные в них поля. Так пишет снапшот истории Apple: сутки, что
        есть и у ежедневной подписки, у неё свежее, и снапшот, дочитанный
        позже, не должен их откатывать.
        """
        if not days:
            return 0

        # Пишутся только переданные поля: у iOS установки и удаления приезжают
        # из разных отчётов Apple в одну строку суток, и запись одного отчёта
        # не должна обнулять числа другого. Имена полей — из белого списка.
        fields = [f for f in _COUNTERS if f in days[0]]
        if overwrite:
            updates = [f"{f} = EXCLUDED.{f}" for f in fields]
            # Отметка файла — у отчёта с установками: строка суток одна, а
            # отчётов у iOS два, и удаления, записанные вторыми, выдавали бы
            # свой срез за источник установок.
            if "installs" in fields:
                updates.append("source_ref = EXCLUDED.source_ref")
        else:
            # Отметку файла снапшот не трогает: строка уже чья-то.
            updates = [
                f"{f} = COALESCE(mydb.app_store_installs.{f}, EXCLUDED.{f})"
                for f in fields
            ]
        updates.append("synced_at = NOW()")
        columns = ", ".join(fields)
        placeholders = ", ".join(f"${i + 3}" for i in range(len(fields)))
        await self.pool.executemany(
            f"""
            INSERT INTO mydb.app_store_installs (
                platform, day, {columns}, source_ref, synced_at
            )
            VALUES ($1, $2, {placeholders}, ${len(fields) + 3}, NOW())
            ON CONFLICT (platform, day) DO UPDATE SET {", ".join(updates)}
            """,
            [
                (
                    platform,
                    d["day"],
                    *(d.get(f) for f in fields),
                    d.get("source_ref", ""),
                )
                for d in days
            ],
        )
        return len(days)

    async def read_range(self, date_from: date, date_to: date) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT platform, day, installs, first_downloads, deletions, devices
            FROM mydb.app_store_installs
            WHERE day BETWEEN $1 AND $2
            ORDER BY day, platform
            """,
            date_from,
            date_to,
        )
        return [dict(r) for r in rows]

    async def coverage(self) -> list[dict]:
        """За какие сутки вообще есть числа — по платформам.

        Нужно экрану, а не отчёту: пустой график за выбранный период означает
        либо «установок не было», либо «данные за этот период ещё не приехали»,
        и без границ покрытия отличить одно от другого нельзя.
        """
        rows = await self.pool.fetch(
            """
            SELECT platform, MIN(day) AS first_day, MAX(day) AS last_day,
                   COUNT(*) AS days
            FROM mydb.app_store_installs
            GROUP BY platform
            """
        )
        return [dict(r) for r in rows]

    # -------------------------------------------------------------- состояние

    async def get_state(self, source: str) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT source, request_id, report_id, last_instance,
                   last_synced_at, last_error
            FROM mydb.app_store_report_state
            WHERE source = $1
            """,
            source,
        )
        return dict(row) if row else None

    async def all_states(self) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT source, request_id, report_id, last_instance,
                   last_synced_at, last_error
            FROM mydb.app_store_report_state
            ORDER BY source
            """
        )
        return [dict(r) for r in rows]

    async def save_state(
        self,
        source: str,
        *,
        request_id: str | None = None,
        report_id: str | None = None,
        last_instance: str | None = None,
        synced: bool = False,
        error: str | None = None,
    ) -> None:
        """Пишет только переданные поля.

        `COALESCE($n, столбец)` вместо перезаписи нулями: заход, который упал на
        скачивании, не должен стирать id подписки — без него следующий завёл бы
        в аккаунте Apple вторую.

        `error` пишется всегда, в том числе `NULL`: удачный заход обязан гасить
        прошлую ошибку, иначе экран будет показывать её вечно.
        """
        await self.pool.execute(
            """
            INSERT INTO mydb.app_store_report_state (
                source, request_id, report_id, last_instance,
                last_synced_at, last_error
            )
            VALUES ($1, $2, $3, $4, CASE WHEN $5 THEN NOW() END, $6)
            ON CONFLICT (source) DO UPDATE SET
                request_id = COALESCE($2, mydb.app_store_report_state.request_id),
                report_id = COALESCE($3, mydb.app_store_report_state.report_id),
                last_instance = COALESCE($4, mydb.app_store_report_state.last_instance),
                last_synced_at = CASE
                    WHEN $5 THEN NOW()
                    ELSE mydb.app_store_report_state.last_synced_at
                END,
                last_error = $6
            """,
            source,
            request_id,
            report_id,
            last_instance,
            synced,
            error,
        )
