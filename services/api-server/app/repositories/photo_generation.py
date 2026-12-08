from datetime import datetime

import asyncpg

from app.exceptions import NotFoundError
from app.models.photo_generation import PhotoGenerationRequestCreate


class InsufficientBalanceError(Exception):
    pass


class BalanceBelowReservedError(Exception):
    pass


class PhotoGenerationRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def list_active_styles_by_scope(self, scope: str) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT id, name, slug, sort_order, image_url, thumbnail_url
            FROM ai.photo_styles
            WHERE is_active = TRUE AND scope = $1
            ORDER BY sort_order, id
            """,
            scope,
        )
        return [dict(row) for row in rows]

    async def get_style(self, style_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, name, slug, sort_order, image_url, thumbnail_url
            FROM ai.photo_styles
            WHERE id = $1
            """,
            style_id,
        )
        return dict(row) if row else None

    async def get_style_by_scope(self, style_id: int, scope: str) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, name, slug, sort_order, image_url, thumbnail_url
            FROM ai.photo_styles
            WHERE id = $1 AND scope = $2
            """,
            style_id,
            scope,
        )
        return dict(row) if row else None

    async def set_style_image_url(
        self,
        style_id: int,
        image_url: str | None,
        thumbnail_url: str | None,
    ) -> dict | None:
        row = await self.pool.fetchrow(
            """
            UPDATE ai.photo_styles
            SET image_url = $2, thumbnail_url = $3
            WHERE id = $1
            RETURNING id, name, slug, sort_order, image_url, thumbnail_url
            """,
            style_id,
            image_url,
            thumbnail_url,
        )
        return dict(row) if row else None

    async def list_active_building_types(self) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT id, name, slug, sort_order, image_url, thumbnail_url
            FROM ai.building_types
            WHERE is_active = TRUE
            ORDER BY sort_order, id
            """
        )
        return [dict(row) for row in rows]

    async def get_building_type(self, building_type_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, name, slug, sort_order, image_url, thumbnail_url
            FROM ai.building_types
            WHERE id = $1
            """,
            building_type_id,
        )
        return dict(row) if row else None

    async def set_building_type_image_url(
        self,
        building_type_id: int,
        image_url: str | None,
        thumbnail_url: str | None,
    ) -> dict | None:
        row = await self.pool.fetchrow(
            """
            UPDATE ai.building_types
            SET image_url = $2, thumbnail_url = $3
            WHERE id = $1
            RETURNING id, name, slug, sort_order, image_url, thumbnail_url
            """,
            building_type_id,
            image_url,
            thumbnail_url,
        )
        return dict(row) if row else None

    async def list_public_before_after_photos(self) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT before_image_url AS before, after_image_url AS after
            FROM ai.before_after_photos
            WHERE is_active = TRUE AND deleted_at IS NULL
            ORDER BY sort_order, id
            """
        )
        return [dict(row) for row in rows]

    async def list_admin_before_after_photos(self) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT id, before_image_url AS before, after_image_url AS after,
                   sort_order, is_active, created_at, updated_at
            FROM ai.before_after_photos
            WHERE deleted_at IS NULL
            ORDER BY sort_order, id
            """
        )
        return [dict(row) for row in rows]

    async def get_before_after_photo(self, photo_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, before_image_url, before_thumbnail_url,
                   after_image_url, after_thumbnail_url,
                   before_image_url AS before, after_image_url AS after,
                   sort_order, is_active, created_at, updated_at
            FROM ai.before_after_photos
            WHERE id = $1 AND deleted_at IS NULL
            """,
            photo_id,
        )
        return dict(row) if row else None

    async def create_before_after_photo(
        self,
        *,
        before_image_url: str,
        before_thumbnail_url: str | None,
        after_image_url: str,
        after_thumbnail_url: str | None,
        sort_order: int,
        is_active: bool,
    ) -> dict:
        row = await self.pool.fetchrow(
            """
            INSERT INTO ai.before_after_photos
                (
                    before_image_url, before_thumbnail_url,
                    after_image_url, after_thumbnail_url,
                    sort_order, is_active
                )
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING id, before_image_url AS before, after_image_url AS after,
                      sort_order, is_active, created_at, updated_at
            """,
            before_image_url,
            before_thumbnail_url,
            after_image_url,
            after_thumbnail_url,
            sort_order,
            is_active,
        )
        return dict(row)

    async def update_before_after_photo(
        self,
        *,
        photo_id: int,
        before_image_url: str,
        before_thumbnail_url: str | None,
        after_image_url: str,
        after_thumbnail_url: str | None,
        sort_order: int,
        is_active: bool,
    ) -> dict | None:
        row = await self.pool.fetchrow(
            """
            UPDATE ai.before_after_photos
            SET before_image_url = $2,
                before_thumbnail_url = $3,
                after_image_url = $4,
                after_thumbnail_url = $5,
                sort_order = $6,
                is_active = $7,
                updated_at = NOW()
            WHERE id = $1 AND deleted_at IS NULL
            RETURNING id, before_image_url AS before, after_image_url AS after,
                      sort_order, is_active, created_at, updated_at
            """,
            photo_id,
            before_image_url,
            before_thumbnail_url,
            after_image_url,
            after_thumbnail_url,
            sort_order,
            is_active,
        )
        return dict(row) if row else None

    async def soft_delete_before_after_photo(self, photo_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            UPDATE ai.before_after_photos
            SET deleted_at = NOW(), updated_at = NOW()
            WHERE id = $1 AND deleted_at IS NULL
            RETURNING before_image_url, before_thumbnail_url,
                      after_image_url, after_thumbnail_url
            """,
            photo_id,
        )
        return dict(row) if row else None

    async def list_public_presets(self) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT id, mode, room_id, style_id, building_type_id,
                   image_url AS photo, thumbnail_url AS thumbnail
            FROM ai.photo_generation_presets
            WHERE is_active = TRUE AND deleted_at IS NULL
            ORDER BY sort_order, id
            """
        )
        return [dict(row) for row in rows]

    async def list_admin_presets(self) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT id, mode, room_id, style_id, building_type_id,
                   image_url AS photo, thumbnail_url AS thumbnail,
                   sort_order, is_active, created_at, updated_at
            FROM ai.photo_generation_presets
            WHERE deleted_at IS NULL
            ORDER BY sort_order, id
            """
        )
        return [dict(row) for row in rows]

    async def get_preset(self, preset_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, mode, room_id, style_id, building_type_id,
                   image_url, thumbnail_url,
                   image_url AS photo, thumbnail_url AS thumbnail,
                   sort_order, is_active, created_at, updated_at
            FROM ai.photo_generation_presets
            WHERE id = $1 AND deleted_at IS NULL
            """,
            preset_id,
        )
        return dict(row) if row else None

    async def create_preset(
        self,
        *,
        mode: str,
        room_id: int | None,
        building_type_id: int | None,
        style_id: int,
        image_url: str,
        thumbnail_url: str | None,
        sort_order: int,
        is_active: bool,
    ) -> dict:
        row = await self.pool.fetchrow(
            """
            INSERT INTO ai.photo_generation_presets
                (
                    mode, room_id, building_type_id, style_id,
                    image_url, thumbnail_url, sort_order, is_active
                )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            RETURNING id, mode, room_id, style_id, building_type_id,
                      image_url AS photo, thumbnail_url AS thumbnail,
                      sort_order, is_active, created_at, updated_at
            """,
            mode,
            room_id,
            building_type_id,
            style_id,
            image_url,
            thumbnail_url,
            sort_order,
            is_active,
        )
        return dict(row)

    async def update_preset(
        self,
        *,
        preset_id: int,
        mode: str,
        room_id: int | None,
        building_type_id: int | None,
        style_id: int,
        image_url: str,
        thumbnail_url: str | None,
        sort_order: int,
        is_active: bool,
    ) -> dict | None:
        row = await self.pool.fetchrow(
            """
            UPDATE ai.photo_generation_presets
            SET mode = $2,
                room_id = $3,
                building_type_id = $4,
                style_id = $5,
                image_url = $6,
                thumbnail_url = $7,
                sort_order = $8,
                is_active = $9,
                updated_at = NOW()
            WHERE id = $1 AND deleted_at IS NULL
            RETURNING id, mode, room_id, style_id, building_type_id,
                      image_url AS photo, thumbnail_url AS thumbnail,
                      sort_order, is_active, created_at, updated_at
            """,
            preset_id,
            mode,
            room_id,
            building_type_id,
            style_id,
            image_url,
            thumbnail_url,
            sort_order,
            is_active,
        )
        return dict(row) if row else None

    async def soft_delete_preset(self, preset_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            UPDATE ai.photo_generation_presets
            SET deleted_at = NOW(), updated_at = NOW()
            WHERE id = $1 AND deleted_at IS NULL
            RETURNING image_url, thumbnail_url
            """,
            preset_id,
        )
        return dict(row) if row else None

    async def list_public_project_placeholders(self) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT id, image_url AS photo
            FROM ai.photo_generation_project_placeholders
            WHERE is_active = TRUE AND deleted_at IS NULL
            ORDER BY sort_order, id
            """
        )
        return [dict(row) for row in rows]

    async def list_admin_project_placeholders(self) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT id, image_url AS photo, sort_order, is_active, created_at, updated_at
            FROM ai.photo_generation_project_placeholders
            WHERE deleted_at IS NULL
            ORDER BY sort_order, id
            """
        )
        return [dict(row) for row in rows]

    async def create_project_placeholder(
        self,
        *,
        image_url: str,
        thumbnail_url: str | None,
        sort_order: int,
        is_active: bool,
    ) -> dict:
        row = await self.pool.fetchrow(
            """
            INSERT INTO ai.photo_generation_project_placeholders
                (image_url, thumbnail_url, sort_order, is_active)
            VALUES ($1, $2, $3, $4)
            RETURNING id, image_url AS photo, sort_order, is_active, created_at, updated_at
            """,
            image_url,
            thumbnail_url,
            sort_order,
            is_active,
        )
        return dict(row)

    async def soft_delete_project_placeholder(self, project_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            UPDATE ai.photo_generation_project_placeholders
            SET deleted_at = NOW(), updated_at = NOW()
            WHERE id = $1 AND deleted_at IS NULL
            RETURNING image_url, thumbnail_url
            """,
            project_id,
        )
        return dict(row) if row else None

    async def list_active_rooms(self) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT id, name, sort_order, image_url, thumbnail_url
            FROM mydb.rooms
            ORDER BY sort_order, id
            """
        )
        return [dict(row) for row in rows]

    async def get_active_style(self, style_id: int, scope: str) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, name, slug, sort_order, image_url, thumbnail_url
            FROM ai.photo_styles
            WHERE id = $1 AND is_active = TRUE AND scope = $2
            """,
            style_id,
            scope,
        )
        return dict(row) if row else None

    async def get_active_building_type(self, building_type_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, name, slug, sort_order, image_url, thumbnail_url
            FROM ai.building_types
            WHERE id = $1 AND is_active = TRUE
            """,
            building_type_id,
        )
        return dict(row) if row else None

    async def get_room(self, room_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, name, sort_order, image_url, thumbnail_url
            FROM mydb.rooms
            WHERE id = $1
            """,
            room_id,
        )
        return dict(row) if row else None

    async def get_existing_product_ids(self, product_ids: list[int]) -> set[int]:
        if not product_ids:
            return set()
        rows = await self.pool.fetch(
            "SELECT id FROM mydb.products WHERE id = ANY($1::int[]) AND deleted_at IS NULL",
            product_ids,
        )
        return {row["id"] for row in rows}

    async def get_product_image_counts(self, product_ids: list[int]) -> dict[int, int]:
        """Кол-во изображений по каждому product_id (для валидации примерки)."""
        if not product_ids:
            return {}
        rows = await self.pool.fetch(
            """
            SELECT product_id, COUNT(*)::int AS cnt
            FROM mydb.product_images
            WHERE product_id = ANY($1::int[])
            GROUP BY product_id
            """,
            product_ids,
        )
        return {row["product_id"]: row["cnt"] for row in rows}

    async def folder_exists(self, *, account_id: int, folder_id: int) -> bool:
        row = await self.pool.fetchval(
            """
            SELECT 1
            FROM customer.photo_folders
            WHERE id = $1 AND account_id = $2 AND deleted_at IS NULL
            """,
            folder_id,
            account_id,
        )
        return bool(row)

    async def get_generation_price(self) -> int | None:
        price = await self.pool.fetchval(
            "SELECT price FROM ai.photo_generation_pricing WHERE id = 1"
        )
        return int(price) if price is not None else None

    async def get_pricing(self) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT price, updated_by, created_at, updated_at
            FROM ai.photo_generation_pricing
            WHERE id = 1
            """
        )
        return dict(row) if row else None

    async def set_generation_price(
        self,
        *,
        price: int,
        admin_user_id: int | None,
    ) -> dict:
        row = await self.pool.fetchrow(
            """
            INSERT INTO ai.photo_generation_pricing (id, price, updated_by, updated_at)
            VALUES (1, $1, $2, NOW())
            ON CONFLICT (id) DO UPDATE
            SET price = EXCLUDED.price,
                updated_by = EXCLUDED.updated_by,
                updated_at = NOW()
            RETURNING price, updated_by, created_at, updated_at
            """,
            price,
            admin_user_id,
        )
        return dict(row)

    # --- prompt templates ---

    async def get_prompt_template(
        self,
        *,
        scope: str,
        room_id: int | None,
        building_type_id: int | None,
        style_id: int,
    ) -> str | None:
        if scope == "interior":
            return await self.pool.fetchval(
                """
                SELECT prompt FROM ai.photo_prompt_templates
                WHERE scope = 'interior' AND room_id = $1 AND style_id = $2
                  AND is_active = TRUE
                """,
                room_id,
                style_id,
            )
        return await self.pool.fetchval(
            """
            SELECT prompt FROM ai.photo_prompt_templates
            WHERE scope = 'architecture' AND building_type_id = $1 AND style_id = $2
              AND is_active = TRUE
            """,
            building_type_id,
            style_id,
        )

    async def get_redesign_prompt_context(
        self,
        *,
        scope: str,
        room_id: int | None,
        building_type_id: int | None,
        style_id: int,
    ) -> dict:
        """Названия и описания стиля и комнаты/типа здания (миграция 189).

        Возвращает style_name, style_prompt, target_name, target_prompt; любое
        из них может быть None. Описания — из ai.photo_prompt_parts.
        """
        if scope == "interior":
            row = await self.pool.fetchrow(
                """
                SELECT s.name AS style_name,
                       sp.prompt AS style_prompt,
                       r.name AS target_name,
                       tp.prompt AS target_prompt
                FROM ai.photo_styles s
                LEFT JOIN ai.photo_prompt_parts sp
                       ON sp.kind = 'style' AND sp.ref_id = s.id
                LEFT JOIN mydb.rooms r ON r.id = $2
                LEFT JOIN ai.photo_prompt_parts tp
                       ON tp.kind = 'room' AND tp.ref_id = r.id
                WHERE s.id = $1
                """,
                style_id,
                room_id,
            )
        else:
            row = await self.pool.fetchrow(
                """
                SELECT s.name AS style_name,
                       sp.prompt AS style_prompt,
                       b.name AS target_name,
                       tp.prompt AS target_prompt
                FROM ai.photo_styles s
                LEFT JOIN ai.photo_prompt_parts sp
                       ON sp.kind = 'style' AND sp.ref_id = s.id
                LEFT JOIN ai.building_types b ON b.id = $2
                LEFT JOIN ai.photo_prompt_parts tp
                       ON tp.kind = 'building_type' AND tp.ref_id = b.id
                WHERE s.id = $1
                """,
                style_id,
                building_type_id,
            )
        return dict(row) if row else {}

    async def list_prompt_parts(self) -> list[dict]:
        """Все стили, комнаты и типы зданий с их описаниями (или без них)."""
        rows = await self.pool.fetch(
            """
            SELECT 'style' AS kind, s.id AS ref_id, s.name, s.scope::text AS scope,
                   p.prompt, p.updated_by, p.updated_at, 0 AS kind_order, s.sort_order
            FROM ai.photo_styles s
            LEFT JOIN ai.photo_prompt_parts p ON p.kind = 'style' AND p.ref_id = s.id
            WHERE s.is_active = TRUE
            UNION ALL
            SELECT 'room', r.id, r.name, 'interior',
                   p.prompt, p.updated_by, p.updated_at, 1, r.sort_order
            FROM mydb.rooms r
            LEFT JOIN ai.photo_prompt_parts p ON p.kind = 'room' AND p.ref_id = r.id
            UNION ALL
            SELECT 'building_type', b.id, b.name, 'architecture',
                   p.prompt, p.updated_by, p.updated_at, 2, b.sort_order
            FROM ai.building_types b
            LEFT JOIN ai.photo_prompt_parts p
                   ON p.kind = 'building_type' AND p.ref_id = b.id
            WHERE b.is_active = TRUE
            ORDER BY kind_order, scope, sort_order, ref_id
            """
        )
        return [dict(r) for r in rows]

    async def prompt_part_target_name(self, *, kind: str, ref_id: int) -> dict | None:
        """Имя и scope того, к чему относится описание; None — такого нет."""
        if kind == "style":
            query = "SELECT name, scope::text AS scope FROM ai.photo_styles WHERE id = $1"
        elif kind == "room":
            query = "SELECT name, 'interior' AS scope FROM mydb.rooms WHERE id = $1"
        else:
            query = (
                "SELECT name, 'architecture' AS scope FROM ai.building_types WHERE id = $1"
            )
        row = await self.pool.fetchrow(query, ref_id)
        return dict(row) if row else None

    async def upsert_prompt_part(
        self, *, kind: str, ref_id: int, prompt: str, updated_by: int | None
    ) -> dict:
        row = await self.pool.fetchrow(
            """
            INSERT INTO ai.photo_prompt_parts (kind, ref_id, prompt, updated_by, updated_at)
            VALUES ($1, $2, $3, $4, NOW())
            ON CONFLICT (kind, ref_id) DO UPDATE
                SET prompt = EXCLUDED.prompt,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
            RETURNING kind, ref_id, prompt, updated_by, updated_at
            """,
            kind,
            ref_id,
            prompt,
            updated_by,
        )
        return dict(row)

    async def delete_prompt_part(self, *, kind: str, ref_id: int) -> None:
        await self.pool.execute(
            "DELETE FROM ai.photo_prompt_parts WHERE kind = $1 AND ref_id = $2",
            kind,
            ref_id,
        )

    async def get_product_prompt_facts(
        self, product_ids: list[int], attribute_ids: list[int]
    ) -> dict[int, dict]:
        """Что известно о товарах для промпта: имя, категория, нужные атрибуты.

        attributes — {attribute_id: [display_value, ...]} в порядке карточки.
        Удалённые товары в результат не попадают.
        """
        if not product_ids:
            return {}
        rows = await self.pool.fetch(
            """
            SELECT p.id, p.name, g.category_id, c.name AS category_name
            FROM mydb.products p
            JOIN mydb.productgroup g ON g.id = p.group_id
            LEFT JOIN mydb.categories c ON c.id = g.category_id
            WHERE p.id = ANY($1::int[]) AND p.deleted_at IS NULL
            """,
            product_ids,
        )
        facts: dict[int, dict] = {
            row["id"]: {
                "name": row["name"],
                "category_id": row["category_id"],
                "category_name": row["category_name"],
                "attributes": {},
            }
            for row in rows
        }
        if not facts:
            return facts
        attr_rows = await self.pool.fetch(
            """
            SELECT pa.product_id, v.attribute_id, v.display_value
            FROM mydb.product_attributes pa
            JOIN mydb.attribute_values v ON v.id = pa.attribute_value_id
            WHERE pa.product_id = ANY($1::int[])
              AND v.attribute_id = ANY($2::int[])
            ORDER BY pa.product_id, pa.sort_order, pa.id
            """,
            list(facts),
            attribute_ids,
        )
        for row in attr_rows:
            facts[row["product_id"]]["attributes"].setdefault(
                row["attribute_id"], []
            ).append(row["display_value"])
        return facts

    async def get_generation_settings(self) -> dict | None:
        """Настройки генерации (синглтон, миграция 135).

        None — строки нет (миграция не применена); вызывающий считает
        генерацию включённой.
        """
        row = await self.pool.fetchrow(
            """
            SELECT generation_enabled, updated_by, updated_at
            FROM ai.photo_generation_settings
            WHERE singleton = TRUE
            """
        )
        return dict(row) if row else None

    async def update_generation_settings(
        self, *, generation_enabled: bool, updated_by: int | None
    ) -> dict:
        row = await self.pool.fetchrow(
            """
            INSERT INTO ai.photo_generation_settings
                (singleton, generation_enabled, updated_by, updated_at)
            VALUES (TRUE, $1, $2, NOW())
            ON CONFLICT (singleton) DO UPDATE
                SET generation_enabled = EXCLUDED.generation_enabled,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
            RETURNING generation_enabled, updated_by, updated_at
            """,
            generation_enabled,
            updated_by,
        )
        return dict(row)

    async def get_prompt_setting(self, key: str) -> str | None:
        return await self.pool.fetchval(
            "SELECT value FROM ai.photo_prompt_settings WHERE key = $1",
            key,
        )

    async def list_prompt_settings(self) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT key, value, updated_by, updated_at
            FROM ai.photo_prompt_settings
            ORDER BY key
            """
        )
        return [dict(r) for r in rows]

    async def upsert_prompt_setting(
        self, *, key: str, value: str, updated_by: int | None
    ) -> dict:
        row = await self.pool.fetchrow(
            """
            INSERT INTO ai.photo_prompt_settings (key, value, updated_by, updated_at)
            VALUES ($1, $2, $3, NOW())
            ON CONFLICT (key) DO UPDATE
                SET value = EXCLUDED.value,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
            RETURNING key, value, updated_by, updated_at
            """,
            key,
            value,
            updated_by,
        )
        return dict(row)

    async def get_product_names(self, product_ids: list[int]) -> dict[int, str]:
        if not product_ids:
            return {}
        rows = await self.pool.fetch(
            "SELECT id, name FROM mydb.products WHERE id = ANY($1::int[]) AND deleted_at IS NULL",
            product_ids,
        )
        return {row["id"]: row["name"] for row in rows}

    async def get_tryon_catalog_products(self, product_ids: list[int]) -> dict[int, dict]:
        rows = await self.pool.fetch(
            """
            SELECT p.id, p.name, (
                SELECT pi.image_url
                FROM mydb.product_images pi
                WHERE pi.product_id = p.id
                ORDER BY pi.sort_order, pi.id
                LIMIT 1
            ) AS image_url
            FROM mydb.products p
            WHERE p.id = ANY($1::int[]) AND p.deleted_at IS NULL
            """,
            product_ids,
        )
        return {row["id"]: dict(row) for row in rows}

    async def get_job_product_image_urls(self, job_id: int) -> list[str]:
        """Относительные пути главных снимков товаров job в стабильном порядке.

        Для каждого товара берём изображение с минимальным sort_order. Порядок
        строк — по product_id (детерминированный). Возвращаемые пути —
        относительные; в абсолютные превращает вызывающий код перед GPTunnel.
        """
        rows = await self.pool.fetch(
            """
            SELECT DISTINCT ON (jp.product_id) pi.image_url
            FROM customer.photo_generation_job_products jp
            JOIN mydb.product_images pi ON pi.product_id = jp.product_id
            WHERE jp.generation_job_id = $1
            ORDER BY jp.product_id, pi.sort_order, pi.id
            """,
            job_id,
        )
        return [row["image_url"] for row in rows if row["image_url"]]

    async def get_job_tryon_product_image_urls(self, job_id: int) -> list[str]:
        """Главные фото товаров примерки, по одному на товар, в порядке первого
        появления товара в placements (jp.id).

        Товар в нескольких рамках показываем модели один раз: каждая лишняя
        копия съедала место из десяти входных картинок модели. Какая рамка
        к какой картинке — пишет промпт (`tryon_product_image_numbers`, та же
        нумерация). Берём только строки с заданным боксом (box_x IS NOT NULL).
        """
        rows = await self.pool.fetch(
            """
            SELECT jp.product_id, (
                SELECT pi.image_url
                FROM mydb.product_images pi
                WHERE pi.product_id = jp.product_id
                ORDER BY pi.sort_order, pi.id
                LIMIT 1
            ) AS image_url
            FROM customer.photo_generation_job_products jp
            WHERE jp.generation_job_id = $1 AND jp.box_x IS NOT NULL
            ORDER BY jp.id
            """,
            job_id,
        )
        seen: set[int] = set()
        urls: list[str] = []
        for row in rows:
            if row["product_id"] in seen:
                continue
            seen.add(row["product_id"])
            if row["image_url"]:
                urls.append(row["image_url"])
        return urls

    async def list_prompt_templates(self) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT id, scope, room_id, building_type_id, style_id, prompt,
                   is_active, updated_by, created_at, updated_at
            FROM ai.photo_prompt_templates
            ORDER BY scope, style_id, room_id NULLS FIRST, building_type_id NULLS FIRST
            """
        )
        return [dict(r) for r in rows]

    async def get_prompt_template_by_id(self, template_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT id, scope, room_id, building_type_id, style_id, prompt,
                   is_active, updated_by, created_at, updated_at
            FROM ai.photo_prompt_templates WHERE id = $1
            """,
            template_id,
        )
        return dict(row) if row else None

    async def create_prompt_template(self, *, data, updated_by: int) -> dict:
        row = await self.pool.fetchrow(
            """
            INSERT INTO ai.photo_prompt_templates
                (scope, room_id, building_type_id, style_id, prompt, is_active, updated_by)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            RETURNING id, scope, room_id, building_type_id, style_id, prompt,
                      is_active, updated_by, created_at, updated_at
            """,
            data.scope,
            data.room_id,
            data.building_type_id,
            data.style_id,
            data.prompt,
            data.is_active,
            updated_by,
        )
        return dict(row)

    async def update_prompt_template(
        self,
        *,
        template_id: int,
        prompt: str | None,
        is_active: bool | None,
        updated_by: int,
    ) -> dict | None:
        row = await self.pool.fetchrow(
            """
            UPDATE ai.photo_prompt_templates
            SET prompt = COALESCE($2, prompt),
                is_active = COALESCE($3, is_active),
                updated_by = $4,
                updated_at = NOW()
            WHERE id = $1
            RETURNING id, scope, room_id, building_type_id, style_id, prompt,
                      is_active, updated_by, created_at, updated_at
            """,
            template_id,
            prompt,
            is_active,
            updated_by,
        )
        return dict(row) if row else None

    async def delete_prompt_template(self, template_id: int) -> bool:
        result = await self.pool.execute(
            "DELETE FROM ai.photo_prompt_templates WHERE id = $1", template_id
        )
        return result.endswith("1")

    async def get_balance(self, *, account_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT a.balance,
                   a.reserved_balance,
                   a.balance - a.reserved_balance AS available_balance,
                   -- Минимум пополнения отдаём вместе с балансом, чтобы
                   -- приложение не ходило за ним отдельным запросом.
                   -- LEFT JOIN, а не CROSS: если миграция 134/135 не применена,
                   -- баланс всё равно должен отдаваться (поля = NULL, сервис
                   -- подставит дефолты).
                   s.topup_min_kopecks,
                   s.topup_enabled,
                   -- Рубильники отдаём вместе с балансом, чтобы приложение
                   -- пряталo кнопки заранее, а не ловило 503 после ввода суммы.
                   g.generation_enabled
            FROM customer.oauth_accounts a
            LEFT JOIN payments.settings s ON s.singleton = TRUE
            LEFT JOIN ai.photo_generation_settings g ON g.singleton = TRUE
            WHERE a.id = $1
            """,
            account_id,
        )
        return dict(row) if row else None

    async def count_generated_photos_today(self) -> int:
        """Сколько фото сгенерировано за текущие сутки (по всем аккаунтам)."""
        value = await self.pool.fetchval(
            """
            SELECT COUNT(*)
            FROM customer.generated_photos
            WHERE deleted_at IS NULL
              AND created_at >= date_trunc('day', NOW())
            """
        )
        return int(value or 0)

    async def list_transactions(
        self,
        *,
        account_id: int,
        page: int,
        page_size: int,
    ) -> tuple[list[dict], int]:
        offset = (page - 1) * page_size
        rows = await self.pool.fetch(
            """
            SELECT id, amount, type, status, description, meta, created_at
            FROM customer.transactions
            WHERE account_id = $1
            ORDER BY created_at DESC, id DESC
            LIMIT $2 OFFSET $3
            """,
            account_id,
            page_size,
            offset,
        )
        total = await self.pool.fetchval(
            "SELECT COUNT(*) FROM customer.transactions WHERE account_id = $1",
            account_id,
        )
        return [dict(row) for row in rows], int(total or 0)

    async def set_balance(
        self,
        *,
        account_id: int,
        target_balance: int,
        admin_user_id: int | None,
        reason: str | None,
        idempotency_key: str,
    ) -> dict:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                account = await conn.fetchrow(
                    """
                    SELECT balance, reserved_balance
                    FROM customer.oauth_accounts
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    account_id,
                )
                if account is None:
                    raise NotFoundError("Account not found")
                if target_balance < account["reserved_balance"]:
                    raise BalanceBelowReservedError()

                previous_balance = account["balance"]
                delta = target_balance - previous_balance
                transaction_id = None

                if delta != 0:
                    tx_type = "credit" if delta > 0 else "debit"
                    tx = await conn.fetchrow(
                        """
                        INSERT INTO customer.transactions
                            (
                                idempotency_key, account_id, amount, type,
                                status, description, meta
                            )
                        VALUES ($1, $2, $3, $4, 'completed', $5, $6::jsonb)
                        RETURNING id
                        """,
                        idempotency_key,
                        account_id,
                        delta,
                        tx_type,
                        "Админское изменение баланса",
                        {
                            "operation": "admin_balance_set",
                            "admin_user_id": admin_user_id,
                            "previous_balance": previous_balance,
                            "target_balance": target_balance,
                            "reason": reason,
                        },
                    )
                    transaction_id = tx["id"]

                    await conn.execute(
                        """
                        UPDATE customer.oauth_accounts
                        SET balance = $2,
                            version = version + 1,
                            updated_at = NOW()
                        WHERE id = $1
                        """,
                        account_id,
                        target_balance,
                    )

                return {
                    "account_id": account_id,
                    "previous_balance": previous_balance,
                    "balance": target_balance,
                    "reserved_balance": account["reserved_balance"],
                    "available_balance": target_balance - account["reserved_balance"],
                    "delta": delta,
                    "transaction_id": transaction_id,
                }

    async def create_generation_job_with_reservation(
        self,
        *,
        account_id: int,
        data: PhotoGenerationRequestCreate,
        product_ids: list[int],
        cost_amount: int,
        # Легаси-колонка от эпохи заглушки: новые job'ы её не заполняют.
        placeholder_source_url: str | None = None,
        idempotency_key: str,
        resolved_prompt: str | None = None,
        provider: str | None = None,
        source_image_url: str | None = None,
        markup_image_url: str | None = None,
    ) -> dict:
        try:
            async with self.pool.acquire() as conn:
                async with conn.transaction():
                    existing = await conn.fetchrow(
                        """
                        SELECT id, status
                        FROM customer.photo_generation_jobs
                        WHERE account_id = $1 AND idempotency_key = $2
                        """,
                        account_id,
                        idempotency_key,
                    )
                    if existing:
                        return dict(existing)

                    account = await conn.fetchrow(
                        """
                        SELECT balance, reserved_balance
                        FROM customer.oauth_accounts
                        WHERE id = $1
                        FOR UPDATE
                        """,
                        account_id,
                    )
                    if account is None:
                        raise NotFoundError("Account not found")
                    if account["balance"] - account["reserved_balance"] < cost_amount:
                        raise InsufficientBalanceError()

                    account_updated = await conn.fetchrow(
                        """
                        UPDATE customer.oauth_accounts
                        SET reserved_balance = reserved_balance + $2,
                            version = version + 1,
                            updated_at = NOW()
                        WHERE id = $1
                          AND balance >= 0
                          AND reserved_balance >= 0
                          AND balance - reserved_balance >= $2
                        RETURNING id
                        """,
                        account_id,
                        cost_amount,
                    )
                    if account_updated is None:
                        raise InsufficientBalanceError()

                    tx = await conn.fetchrow(
                        """
                        INSERT INTO customer.transactions
                            (idempotency_key, account_id, amount, type, status, description, meta)
                        VALUES ($1, $2, $3, 'debit', 'pending', $4, $5::jsonb)
                        RETURNING id
                        """,
                        f"{idempotency_key}:reserve",
                        account_id,
                        -cost_amount,
                        "Резерв средств на генерацию фото",
                        {
                            "generation_type": data.generation_type,
                            "mode": data.mode,
                            "room_id": data.room_id,
                            "building_type_id": data.building_type_id,
                            "style_id": data.style_id,
                            "product_ids": product_ids,
                        },
                    )

                    row = await conn.fetchrow(
                        """
                        INSERT INTO customer.photo_generation_jobs
                            (
                                idempotency_key, account_id, transaction_id, folder_id,
                                generation_type, mode, room_id, building_type_id, style_id,
                                status, provider, placeholder_source_url, cost_amount,
                                prompt, resolved_prompt, meta
                            )
                        VALUES (
                            $1, $2, $3, $4, $5, $6, $7, $8, $9, 'pending', $10, $11, $12,
                            $13, $14, $15::jsonb
                        )
                        RETURNING id, status
                        """,
                        idempotency_key,
                        account_id,
                        tx["id"],
                        data.folder_id,
                        data.generation_type,
                        data.mode,
                        data.room_id,
                        data.building_type_id,
                        data.style_id,
                        provider,
                        placeholder_source_url,
                        cost_amount,
                        data.prompt,
                        resolved_prompt,
                        {
                            "generation_type": data.generation_type,
                            "product_ids": product_ids,
                            "prompt": data.prompt,
                            "placements": [pl.model_dump() for pl in data.placements],
                            "source_image_url": source_image_url,
                            "markup_image_url": markup_image_url,
                        },
                    )

                    if data.placements:
                        await conn.execute(
                            """
                            INSERT INTO customer.photo_generation_job_products
                                (generation_job_id, product_id, box_x, box_y, box_w, box_h)
                            SELECT $1, p.product_id, p.box_x, p.box_y, p.box_w, p.box_h
                            FROM unnest(
                                $2::int[], $3::numeric[], $4::numeric[],
                                $5::numeric[], $6::numeric[]
                            ) AS p(product_id, box_x, box_y, box_w, box_h)
                            """,
                            row["id"],
                            [pl.product_id for pl in data.placements],
                            [pl.box.x for pl in data.placements],
                            [pl.box.y for pl in data.placements],
                            [pl.box.w for pl in data.placements],
                            [pl.box.h for pl in data.placements],
                        )
                    elif product_ids:
                        await conn.execute(
                            """
                            INSERT INTO customer.photo_generation_job_products
                                (generation_job_id, product_id)
                            SELECT $1, p.product_id
                            FROM unnest($2::int[]) AS p(product_id)
                            ON CONFLICT DO NOTHING
                            """,
                            row["id"],
                            product_ids,
                        )

                    return dict(row)
        except asyncpg.UniqueViolationError:
            existing = await self.pool.fetchrow(
                """
                SELECT id, status
                FROM customer.photo_generation_jobs
                WHERE account_id = $1 AND idempotency_key = $2
                """,
                account_id,
                idempotency_key,
            )
            if existing:
                return dict(existing)
            raise

    async def mark_job_processing(self, *, account_id: int, job_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            UPDATE customer.photo_generation_jobs
            SET status = 'processing',
                started_at = COALESCE(started_at, NOW()),
                provider = COALESCE(provider, 'placeholder'),
                provider_status = 'processing'
            WHERE id = $1 AND account_id = $2 AND status = 'pending'
            RETURNING id, account_id, transaction_id, cost_amount,
                      placeholder_source_url, provider, resolved_prompt, meta
            """,
            job_id,
            account_id,
        )
        return dict(row) if row else None

    async def complete_job_with_photo(
        self,
        *,
        account_id: int,
        job_id: int,
        image_url: str,
        thumbnail_url: str | None,
        source_url: str,
    ) -> dict:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                job = await conn.fetchrow(
                    """
                    SELECT id, transaction_id, cost_amount, folder_id
                    FROM customer.photo_generation_jobs
                    WHERE id = $1 AND account_id = $2 AND status = 'processing'
                    FOR UPDATE
                    """,
                    job_id,
                    account_id,
                )
                if job is None:
                    raise NotFoundError("Generation job not found")

                await conn.fetchrow(
                    """
                    SELECT id
                    FROM customer.oauth_accounts
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    account_id,
                )
                account_updated = await conn.fetchrow(
                    """
                    UPDATE customer.oauth_accounts
                    SET balance = balance - $2,
                        reserved_balance = reserved_balance - $2,
                        version = version + 1,
                        updated_at = NOW()
                    WHERE id = $1
                      AND balance >= $2
                      AND reserved_balance >= $2
                    RETURNING id
                    """,
                    account_id,
                    job["cost_amount"],
                )
                if account_updated is None:
                    raise RuntimeError("Reserved balance is lower than generation cost")

                await conn.execute(
                    """
                    UPDATE customer.transactions
                    SET status = 'completed'
                    WHERE id = $1 AND account_id = $2 AND status = 'pending'
                    """,
                    job["transaction_id"],
                    account_id,
                )

                photo = await conn.fetchrow(
                    """
                    INSERT INTO customer.generated_photos
                        (
                            account_id, generation_job_id, folder_id, image_url,
                            thumbnail_url, source_url
                        )
                    VALUES ($1, $2, $3, $4, $5, $6)
                    RETURNING id, generation_job_id, folder_id, image_url, thumbnail_url,
                              source_url, created_at
                    """,
                    account_id,
                    job_id,
                    job["folder_id"],
                    image_url,
                    thumbnail_url,
                    source_url,
                )

                await conn.execute(
                    """
                    UPDATE customer.photo_generation_jobs
                    SET status = 'completed',
                        provider_status = 'completed',
                        completed_at = NOW()
                    WHERE id = $1 AND account_id = $2
                    """,
                    job_id,
                    account_id,
                )
                return dict(photo)

    async def fail_job_and_release(
        self,
        *,
        account_id: int,
        job_id: int,
        error_message: str,
        retryable: bool = True,
    ) -> bool:
        """Возвращает False, если job уже не в работе и менять было нечего.

        ``retryable`` ложится в meta: отдельной колонки признак не стоит, а
        `GET /jobs/{id}` отдаёт его клиенту.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                job = await conn.fetchrow(
                    """
                    SELECT id, transaction_id, cost_amount
                    FROM customer.photo_generation_jobs
                    WHERE id = $1
                      AND account_id = $2
                      AND status IN ('pending', 'processing')
                    FOR UPDATE
                    """,
                    job_id,
                    account_id,
                )
                if job is None:
                    return False

                await conn.fetchrow(
                    """
                    SELECT id
                    FROM customer.oauth_accounts
                    WHERE id = $1
                    FOR UPDATE
                    """,
                    account_id,
                )
                await conn.execute(
                    """
                    UPDATE customer.oauth_accounts
                    SET reserved_balance = reserved_balance - $2,
                        version = version + 1,
                        updated_at = NOW()
                    WHERE id = $1 AND reserved_balance >= $2
                    """,
                    account_id,
                    job["cost_amount"],
                )
                await conn.execute(
                    """
                    UPDATE customer.transactions
                    SET status = 'reversed'
                    WHERE id = $1 AND account_id = $2 AND status = 'pending'
                    """,
                    job["transaction_id"],
                    account_id,
                )
                await conn.execute(
                    """
                    UPDATE customer.photo_generation_jobs
                    SET status = 'failed',
                        provider_status = 'failed',
                        error_message = $3,
                        meta = COALESCE(meta, '{}'::jsonb)
                            || jsonb_build_object('retryable', $4::boolean),
                        completed_at = NOW()
                    WHERE id = $1 AND account_id = $2
                    """,
                    job_id,
                    account_id,
                    error_message[:2000],
                    retryable,
                )
                return True

    async def set_job_provider_request_id(
        self,
        *,
        account_id: int,
        job_id: int,
        provider_request_id: str,
    ) -> None:
        """Сохраняет id задачи провайдера (GPTunnel task_id) на job.

        Пишется сразу после создания задачи в GPTunnel, до поллинга, чтобы
        reaper мог дозабрать результат по нему после рестарта api-server.
        """
        await self.pool.execute(
            """
            UPDATE customer.photo_generation_jobs
            SET provider_request_id = $3
            WHERE id = $1 AND account_id = $2
            """,
            job_id,
            account_id,
            provider_request_id,
        )

    async def touch_job_provider_poll(self, *, account_id: int, job_id: int) -> None:
        """Обновляет heartbeat фонового опроса, чтобы reaper не забрал живую job."""
        await self.pool.execute(
            """
            UPDATE customer.photo_generation_jobs
            SET provider_polled_at = NOW(),
                provider_status = 'background_polling'
            WHERE id = $1
              AND account_id = $2
              AND status = 'processing'
            """,
            job_id,
            account_id,
        )

    async def list_stuck_processing_jobs(
        self,
        *,
        stale_after_seconds: int,
        limit: int,
    ) -> list[dict]:
        """Кандидаты на восстановление: job'ы, зависшие в 'processing' дольше
        stale_after_seconds (процесс-владелец умер при рестарте).

        Только чтение — никаких мутаций: решение (дозабрать/провалить) и
        изменение состояния делает сервис через complete_job_with_photo /
        fail_job_and_release, у каждого свой ``WHERE status='processing'`` гард.
        Порог берётся с запасом над максимальной длительностью живой генерации,
        поэтому в выборку не попадают реально выполняющиеся задачи.
        """
        rows = await self.pool.fetch(
            """
            SELECT id, account_id, provider, provider_request_id, meta,
                   EXTRACT(EPOCH FROM (NOW() - started_at))::bigint AS age_seconds
            FROM customer.photo_generation_jobs
            WHERE status = 'processing'
              AND COALESCE(provider_polled_at, started_at) < NOW() - make_interval(secs => $1)
            ORDER BY COALESCE(provider_polled_at, started_at)
            LIMIT $2
            """,
            stale_after_seconds,
            limit,
        )
        return [dict(row) for row in rows]

    async def list_orphaned_processing_jobs(
        self,
        *,
        started_before: datetime,
        limit: int,
    ) -> list[dict]:
        """Job'ы в 'processing', брошенные предыдущим процессом.

        Отличие от list_stuck_processing_jobs — граница не «давно не
        опрашивалась», а «начата и опрошена до старта этого процесса». Задача,
        которую этот процесс успел начать или подхватить, сюда не попадает.
        Только чтение, как и там.
        """
        rows = await self.pool.fetch(
            """
            SELECT id, account_id, provider, provider_request_id, meta,
                   EXTRACT(EPOCH FROM (NOW() - started_at))::bigint AS age_seconds
            FROM customer.photo_generation_jobs
            WHERE status = 'processing'
              AND COALESCE(provider_polled_at, started_at) < $1
            ORDER BY started_at
            LIMIT $2
            """,
            started_before,
            limit,
        )
        return [dict(row) for row in rows]

    async def list_admin_generation_jobs(
        self, *, job_id: int | None, before_id: int | None,
        generation_type: str | None, status: str | None, limit: int,
    ) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT j.id, j.generation_type, j.status, j.created_at, p.thumbnail_url
            FROM customer.photo_generation_jobs j
            LEFT JOIN customer.generated_photos p
              ON p.generation_job_id = j.id AND p.deleted_at IS NULL
            WHERE j.provider = 'gptunnel'
              AND ($1::bigint IS NULL OR j.id = $1)
              AND ($2::bigint IS NULL OR j.id < $2)
              AND ($3::text IS NULL OR j.generation_type = $3)
              AND ($4::text IS NULL OR j.status = $4)
            ORDER BY j.id DESC LIMIT $5
            """, job_id, before_id, generation_type, status, limit,
        )
        return [dict(row) for row in rows]

    async def get_admin_generation_job(self, job_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT j.id, j.generation_type, j.status, j.created_at, j.mode,
                   j.resolved_prompt, j.provider_request_id, j.meta, j.error_message,
                   p.thumbnail_url, p.image_url AS result_url,
                   p.generation_job_id IS NULL AND j.status = 'completed' AND EXISTS (
                       SELECT 1 FROM customer.generated_photos deleted
                       WHERE deleted.generation_job_id = j.id AND deleted.deleted_at IS NOT NULL
                   ) AS result_deleted
            FROM customer.photo_generation_jobs j
            LEFT JOIN customer.generated_photos p
              ON p.generation_job_id = j.id AND p.deleted_at IS NULL
            WHERE j.id = $1 AND j.provider = 'gptunnel'
            """, job_id,
        )
        return dict(row) if row is not None else None

    async def record_job_provider_input(
        self, *, account_id: int, job_id: int, provider_input: dict
    ) -> None:
        await self.pool.execute(
            """UPDATE customer.photo_generation_jobs
               SET meta = jsonb_set(meta, '{provider_input}', $3::jsonb)
               WHERE id = $1 AND account_id = $2 AND status = 'processing'""",
            job_id, account_id, provider_input,
        )

    async def get_job_status(self, *, account_id: int, job_id: int) -> dict | None:
        row = await self.pool.fetchrow(
            """
            SELECT
                j.status,
                (j.meta->>'retryable')::boolean AS retryable,
                p.image_url AS photo_image_url,
                p.thumbnail_url AS photo_thumbnail_url
            FROM customer.photo_generation_jobs j
            LEFT JOIN customer.generated_photos p
              ON p.generation_job_id = j.id AND p.deleted_at IS NULL
            WHERE j.id = $1 AND j.account_id = $2
            """,
            job_id,
            account_id,
        )
        if row is None:
            return None

        result = {"status": row["status"], "result": None}
        if row["status"] == "failed":
            result["retryable"] = row["retryable"]
        if row["photo_image_url"] is not None:
            result["result"] = {
                "image_url": row["photo_image_url"],
                "thumbnail_url": row["photo_thumbnail_url"],
            }
        return result

    async def list_generated_photos(
        self,
        *,
        account_id: int,
        folder_id: int | None,
        page: int,
        page_size: int,
    ) -> tuple[list[dict], int]:
        offset = (page - 1) * page_size
        where = ["account_id = $1", "deleted_at IS NULL"]
        params: list = [account_id]
        if folder_id is not None:
            params.append(folder_id)
            where.append(f"folder_id = ${len(params)}")
        condition = " AND ".join(where)
        rows = await self.pool.fetch(
            f"""
            SELECT id, generation_job_id, folder_id, image_url, thumbnail_url,
                   source_url, created_at
            FROM customer.generated_photos
            WHERE {condition}
            ORDER BY created_at DESC, id DESC
            LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}
            """,
            *params,
            page_size,
            offset,
        )
        total = await self.pool.fetchval(
            f"SELECT COUNT(*) FROM customer.generated_photos WHERE {condition}",
            *params,
        )
        return [dict(row) for row in rows], int(total or 0)

    async def soft_delete_photos(self, *, account_id: int, photo_ids: list[int]) -> int:
        rows = await self.pool.fetch(
            """
            UPDATE customer.generated_photos
            SET deleted_at = NOW(), folder_id = NULL
            WHERE account_id = $1
              AND id = ANY($2::bigint[])
              AND deleted_at IS NULL
            RETURNING id
            """,
            account_id,
            photo_ids,
        )
        return len(rows)

    async def create_folder(self, *, account_id: int, name: str) -> dict:
        row = await self.pool.fetchrow(
            """
            INSERT INTO customer.photo_folders (account_id, name)
            VALUES ($1, $2)
            RETURNING id, name, sort_order, 0 AS photo_count, created_at, updated_at
            """,
            account_id,
            name,
        )
        return dict(row)

    async def list_folders(self, *, account_id: int) -> list[dict]:
        rows = await self.pool.fetch(
            """
            SELECT f.id, f.name, f.sort_order, f.created_at, f.updated_at,
                   COUNT(p.id)::int AS photo_count
            FROM customer.photo_folders f
            LEFT JOIN customer.generated_photos p
              ON p.folder_id = f.id AND p.deleted_at IS NULL
            WHERE f.account_id = $1 AND f.deleted_at IS NULL
            GROUP BY f.id
            ORDER BY f.sort_order, f.id
            """,
            account_id,
        )
        return [dict(row) for row in rows]

    async def update_folder(self, *, account_id: int, folder_id: int, name: str) -> dict | None:
        row = await self.pool.fetchrow(
            """
            UPDATE customer.photo_folders
            SET name = $3, updated_at = NOW()
            WHERE id = $1 AND account_id = $2 AND deleted_at IS NULL
            RETURNING id, name, sort_order, 0 AS photo_count, created_at, updated_at
            """,
            folder_id,
            account_id,
            name,
        )
        return dict(row) if row else None

    async def delete_folder(self, *, account_id: int, folder_id: int) -> bool:
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                folder = await conn.fetchrow(
                    """
                    UPDATE customer.photo_folders
                    SET deleted_at = NOW(), updated_at = NOW()
                    WHERE id = $1 AND account_id = $2 AND deleted_at IS NULL
                    RETURNING id
                    """,
                    folder_id,
                    account_id,
                )
                if folder is None:
                    return False
                await conn.execute(
                    """
                    UPDATE customer.generated_photos
                    SET folder_id = NULL
                    WHERE account_id = $1 AND folder_id = $2 AND deleted_at IS NULL
                    """,
                    account_id,
                    folder_id,
                )
                return True

    async def move_photos_to_folder(
        self,
        *,
        account_id: int,
        folder_id: int,
        photo_ids: list[int],
    ) -> int:
        rows = await self.pool.fetch(
            """
            UPDATE customer.generated_photos
            SET folder_id = $2
            WHERE account_id = $1
              AND folder_id IS DISTINCT FROM $2
              AND id = ANY($3::bigint[])
              AND deleted_at IS NULL
            RETURNING id
            """,
            account_id,
            folder_id,
            photo_ids,
        )
        return len(rows)

    async def remove_photos_from_folder(
        self,
        *,
        account_id: int,
        folder_id: int,
        photo_ids: list[int],
    ) -> int:
        rows = await self.pool.fetch(
            """
            UPDATE customer.generated_photos
            SET folder_id = NULL
            WHERE account_id = $1
              AND folder_id = $2
              AND id = ANY($3::bigint[])
              AND deleted_at IS NULL
            RETURNING id
            """,
            account_id,
            folder_id,
            photo_ids,
        )
        return len(rows)
