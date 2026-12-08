"""Хранение обращений «сообщить о проблеме» из мобильного приложения."""
from collections import defaultdict

import asyncpg

_COLUMNS = """
    id, account_id, email, body, status,
    platform, os_version, app_version, build_number,
    device_model, device_id, city_id,
    resolved_at, resolved_by, created_at
"""


class AppFeedbackRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def create(self, *, fields: dict, media: list[dict]) -> dict:
        """Обращение с фотографиями одной транзакцией.

        Транзакция здесь не про гонки, а про целостность: обращение без своих
        фотографий — это жалоба «вот скриншот», к которой скриншота нет, и
        разбирать её невозможно.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                row = await conn.fetchrow(
                    f"""
                    INSERT INTO support.app_feedback (
                        account_id, email, body,
                        platform, os_version, app_version, build_number,
                        device_model, device_id, city_id
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                    RETURNING {_COLUMNS}
                    """,
                    fields.get("account_id"),
                    fields.get("email"),
                    fields["body"],
                    fields.get("platform"),
                    fields.get("os_version"),
                    fields.get("app_version"),
                    fields.get("build_number"),
                    fields.get("device_model"),
                    fields.get("device_id"),
                    fields.get("city_id"),
                )
                for order, item in enumerate(media):
                    await conn.execute(
                        """
                        INSERT INTO support.app_feedback_media
                            (feedback_id, url, thumbnail_url, sort_order)
                        VALUES ($1, $2, $3, $4)
                        """,
                        row["id"],
                        item["url"],
                        item.get("thumbnail_url"),
                        order,
                    )
        return dict(row)

    async def list_feedback(
        self, *, status: str | None, limit: int, offset: int
    ) -> tuple[list[dict], int]:
        """Страница обращений и общее число под тем же фильтром.

        `status=None` — «все»: фильтр по статусу выражается наличием параметра,
        а не третьим значением статуса, которого в БД нет.
        """
        where = "WHERE status = $1" if status else ""
        params: list = [status] if status else []

        total = await self.pool.fetchval(
            f"SELECT COUNT(*) FROM support.app_feedback {where}", *params
        )
        rows = await self.pool.fetch(
            f"""
            SELECT {_COLUMNS}
            FROM support.app_feedback
            {where}
            ORDER BY id DESC
            LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}
            """,
            *params, limit, offset,
        )
        items = [dict(row) for row in rows]
        media = await self._media_for([item["id"] for item in items])
        for item in items:
            item["media"] = media.get(item["id"], [])
        return items, total or 0

    async def _media_for(self, feedback_ids: list[int]) -> dict[int, list[dict]]:
        """Фотографии пачкой на всю страницу, а не по запросу на обращение."""
        if not feedback_ids:
            return {}
        rows = await self.pool.fetch(
            """
            SELECT feedback_id, url, thumbnail_url
            FROM support.app_feedback_media
            WHERE feedback_id = ANY($1::bigint[])
            ORDER BY feedback_id, sort_order, id
            """,
            feedback_ids,
        )
        grouped: dict[int, list[dict]] = defaultdict(list)
        for row in rows:
            grouped[row["feedback_id"]].append(
                {"url": row["url"], "thumbnail_url": row["thumbnail_url"]}
            )
        return grouped

    async def set_status(
        self, feedback_id: int, *, status: str, admin_id: int | None
    ) -> dict | None:
        """Сменить статус. Возврат None — обращения нет (роутер отдаст 404).

        `resolved_at`/`resolved_by` проставляются только при переходе в
        `resolved` и обнуляются при возврате в `new`: иначе «закрыл вчера
        админом N» пережило бы отмену и врало бы в списке.

        `$2::text` во всех трёх местах — не украшение. Без явного приведения
        Postgres выводит тип параметра дважды и по-разному: из `status = $2` —
        `character varying` (тип колонки), из `$2 = 'resolved'` — `text`, и
        asyncpg падает на подготовке запроса с `AmbiguousParameterError`.
        Поймать это может только живая база: подстановка в мок-пуле проходит
        любой SQL.
        """
        row = await self.pool.fetchrow(
            f"""
            UPDATE support.app_feedback
            SET status = $2::text,
                resolved_at = CASE WHEN $2::text = 'resolved' THEN NOW() END,
                resolved_by = CASE WHEN $2::text = 'resolved' THEN $3::int END
            WHERE id = $1
            RETURNING {_COLUMNS}
            """,
            feedback_id, status, admin_id,
        )
        if not row:
            return None
        item = dict(row)
        item["media"] = (await self._media_for([item["id"]])).get(item["id"], [])
        return item
