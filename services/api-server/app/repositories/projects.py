import asyncio

import asyncpg

from app.utils.company_discount import apply_company_discount
from app.utils.logging import get_logger
from app.utils.project_product_sql import public_project_product_sql

logger = get_logger("repositories.projects")


class ProjectRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    # --- Public list ---

    async def list_projects(
        self,
        project_type: str | None = None,
        specialist_id: int | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        """
        Постраничный список опубликованных проектов с фильтрацией.

        Возвращает (items, total).
        Показываются только записи с is_active=true, is_published=true и deleted_at IS NULL.
        """
        conditions = ["i.is_active = true", "i.is_published = true", "i.deleted_at IS NULL"]
        params: list = []
        idx = 1

        if project_type is not None:
            conditions.append(f"i.type = ${idx}")
            params.append(project_type)
            idx += 1

        if specialist_id is not None:
            conditions.append(f"i.specialist_id = ${idx}")
            params.append(specialist_id)
            idx += 1

        where_clause = " AND ".join(conditions)

        count_query = f"SELECT COUNT(*) FROM mydb.projects i WHERE {where_clause}"
        total: int = await self.pool.fetchval(count_query, *params)

        list_query = f"""
            SELECT
                i.id,
                i.name,
                i.type,
                i.is_active,
                i.is_published,
                i.is_idea,
                i.specialist_id,
                i.author_name,
                i.created_by_admin,
                i.created_at,
                (SELECT ii.thumbnail_url FROM mydb.project_images ii
                 WHERE ii.project_id = i.id ORDER BY ii.sort_order ASC, ii.id ASC LIMIT 1) AS thumbnail_url,
                (SELECT s.full_name FROM mydb.specialists s
                 WHERE s.id = i.specialist_id AND s.deleted_at IS NULL AND s.is_published) AS specialist_name
            FROM mydb.projects i
            WHERE {where_clause}
            ORDER BY i.created_at DESC
            LIMIT ${idx} OFFSET ${idx + 1}
        """
        params.extend([limit, offset])
        rows = await self.pool.fetch(list_query, *params)

        return [dict(r) for r in rows], total

    async def list_my_projects(
        self,
        specialist_id: int,
        project_type: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        """
        Постраничный список всех проектов конкретного специалиста (все статусы).

        Показываются только записи с deleted_at IS NULL.
        Возвращает (items, total).
        """
        conditions = ["i.specialist_id = $1", "i.deleted_at IS NULL"]
        params: list = [specialist_id]
        idx = 2

        if project_type is not None:
            conditions.append(f"i.type = ${idx}")
            params.append(project_type)
            idx += 1

        where_clause = " AND ".join(conditions)

        count_query = f"SELECT COUNT(*) FROM mydb.projects i WHERE {where_clause}"
        total: int = await self.pool.fetchval(count_query, *params)

        list_query = f"""
            SELECT
                i.id,
                i.name,
                i.type,
                i.is_active,
                i.is_published,
                i.is_idea,
                i.specialist_id,
                i.author_name,
                i.created_by_admin,
                i.created_at,
                (SELECT ii.thumbnail_url FROM mydb.project_images ii
                 WHERE ii.project_id = i.id ORDER BY ii.sort_order ASC, ii.id ASC LIMIT 1) AS thumbnail_url,
                (SELECT s.full_name FROM mydb.specialists s
                 WHERE s.id = i.specialist_id AND s.deleted_at IS NULL) AS specialist_name
            FROM mydb.projects i
            WHERE {where_clause}
            ORDER BY i.created_at DESC
            LIMIT ${idx} OFFSET ${idx + 1}
        """
        params.extend([limit, offset])
        rows = await self.pool.fetch(list_query, *params)

        return [dict(r) for r in rows], total

    async def list_admin_projects(
        self,
        project_type: str | None = None,
        is_published: bool | None = None,
        created_by_admin: bool | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        """Список проектов для админки, включая черновики и неактивные записи."""
        conditions = ["i.deleted_at IS NULL"]
        params: list = []
        for column, value in (
            ("type", project_type),
            ("is_published", is_published),
            ("created_by_admin", created_by_admin),
        ):
            if value is not None:
                params.append(value)
                conditions.append(f"i.{column} = ${len(params)}")

        where_clause = " AND ".join(conditions)
        total = await self.pool.fetchval(
            f"SELECT COUNT(*) FROM mydb.projects i WHERE {where_clause}", *params
        )
        params.extend([limit, offset])
        rows = await self.pool.fetch(
            f"""
            SELECT
                i.id, i.name, i.type, i.is_active, i.is_published, i.is_idea,
                i.specialist_id, i.author_name, i.created_by_admin, i.created_at,
                (SELECT ii.thumbnail_url FROM mydb.project_images ii
                 WHERE ii.project_id = i.id
                 ORDER BY ii.sort_order ASC, ii.id ASC LIMIT 1) AS thumbnail_url,
                COALESCE(s.full_name, i.author_name) AS specialist_name
            FROM mydb.projects i
            LEFT JOIN mydb.specialists s
              ON s.id = i.specialist_id AND s.deleted_at IS NULL
            WHERE {where_clause}
            ORDER BY i.created_at DESC
            LIMIT ${len(params) - 1} OFFSET ${len(params)}
            """,
            *params,
        )
        return [dict(row) for row in rows], int(total)

    # --- Detail ---

    async def get_by_id(self, project_id: int) -> dict | None:
        """
        Получить проект по ID.

        Возвращает None, если запись не найдена, помечена как удалённая,
        не активна или не опубликована (используется для публичного эндпоинта).
        Включает specialist, attributes, products и images.
        """
        query = """
            SELECT
                i.id,
                i.name,
                i.description,
                i.type,
                i.is_active,
                i.is_published,
                i.is_idea,
                i.specialist_id,
                i.author_name,
                i.created_by_admin,
                i.created_at,
                i.updated_at,
                i.object_city_id,
                oc.name AS object_city_name,
                i.residential_complex_id,
                rc.name AS residential_complex_name,
                i.area_m2,
                i.rooms_count,
                i.object_type,
                i.realization
            FROM mydb.projects i
            LEFT JOIN mydb.cities oc ON oc.id = i.object_city_id
            LEFT JOIN mydb.residential_complexes rc ON rc.id = i.residential_complex_id
            WHERE i.id = $1
              AND i.deleted_at IS NULL
              AND i.is_active = true
              AND i.is_published = true
        """
        row = await self.pool.fetchrow(query, project_id)
        if not row:
            return None

        result = _with_object_place(dict(row))

        specialist, attributes, technologies, products, images = await asyncio.gather(
            self._get_specialist_card(result["specialist_id"], public_only=True),
            self._get_attributes(project_id),
            self._get_technologies(project_id),
            self._get_products(project_id, public_only=True),
            self._get_images(project_id),
        )
        if specialist is None and result.get("created_by_admin"):
            specialist = self._platform_author_card(result.get("author_name"))
        result["specialist"] = specialist
        result["attributes"] = attributes
        result["technologies"] = technologies
        result["products"] = products
        result["images"] = images

        return result

    async def get_by_id_raw(self, project_id: int) -> dict | None:
        """
        Получить проект по ID без фильтра по статусу (для владельца и администратора).

        Возвращает None только если запись не существует или помечена как удалённая.
        Не загружает связанные данные (specialist/attributes/products).
        Используется для проверки ownership перед операциями записи.
        """
        query = """
            SELECT
                i.id,
                i.name,
                i.description,
                i.type,
                i.is_active,
                i.is_published,
                i.is_idea,
                i.specialist_id,
                i.author_name,
                i.created_by_admin,
                i.created_at,
                i.updated_at,
                i.object_city_id,
                oc.name AS object_city_name,
                i.residential_complex_id,
                rc.name AS residential_complex_name,
                i.area_m2,
                i.rooms_count,
                i.object_type,
                i.realization
            FROM mydb.projects i
            LEFT JOIN mydb.cities oc ON oc.id = i.object_city_id
            LEFT JOIN mydb.residential_complexes rc ON rc.id = i.residential_complex_id
            WHERE i.id = $1
              AND i.deleted_at IS NULL
        """
        row = await self.pool.fetchrow(query, project_id)
        return _with_object_place(dict(row)) if row else None

    async def get_by_id_full(self, project_id: int) -> dict | None:
        """
        Получить полную карточку проекта по ID без фильтра по статусу.

        Используется после write-операций для возврата актуального состояния.
        Включает specialist, attributes и products.
        """
        query = """
            SELECT
                i.id,
                i.name,
                i.description,
                i.type,
                i.is_active,
                i.is_published,
                i.is_idea,
                i.specialist_id,
                i.author_name,
                i.created_by_admin,
                i.created_at,
                i.updated_at,
                i.object_city_id,
                oc.name AS object_city_name,
                i.residential_complex_id,
                rc.name AS residential_complex_name,
                i.area_m2,
                i.rooms_count,
                i.object_type,
                i.realization
            FROM mydb.projects i
            LEFT JOIN mydb.cities oc ON oc.id = i.object_city_id
            LEFT JOIN mydb.residential_complexes rc ON rc.id = i.residential_complex_id
            WHERE i.id = $1
              AND i.deleted_at IS NULL
        """
        row = await self.pool.fetchrow(query, project_id)
        if not row:
            return None

        result = _with_object_place(dict(row))

        specialist, attributes, technologies, products, images = await asyncio.gather(
            self._get_specialist_card(result["specialist_id"]),
            self._get_attributes(project_id),
            self._get_technologies(project_id),
            self._get_products(project_id),
            self._get_images(project_id),
        )
        if specialist is None and result.get("created_by_admin"):
            specialist = self._platform_author_card(result.get("author_name"))
        result["specialist"] = specialist
        result["attributes"] = attributes
        result["technologies"] = technologies
        result["products"] = products
        result["images"] = images

        return result

    @staticmethod
    def _platform_author_card(author_name: str | None) -> dict | None:
        """Карточка редакционного автора в формате specialist для мобильного клиента."""
        full_name = (author_name or "").strip()
        if not full_name:
            return None
        return {
            "id": 0,
            "full_name": full_name,
            "role": "expert",
            "avatar": "https://erablaga.ru/static/logo.png",
            "avatar_thumbnail": "https://erablaga.ru/static/logo.png",
            "is_verified": True,
            "experience_years": 0,
            "specializations": [],
        }

    async def _get_specialist_card(
        self, specialist_id: int | None, *, public_only: bool = False
    ) -> dict | None:
        """Получить краткую карточку специалиста для вложения в проект."""
        if specialist_id is None:
            return None

        query = """
            SELECT
                s.id,
                s.full_name,
                s.role,
                s.avatar,
                s.avatar_thumbnail,
                s.is_verified,
                s.experience_years,
                COALESCE(
                    (SELECT array_agg(sp.name)
                     FROM mydb.specialist_specializations ss
                     JOIN mydb.specializations sp ON sp.id = ss.specialization_id
                     WHERE ss.specialist_id = s.id
                    ), ARRAY[]::text[]
                ) AS specializations
            FROM mydb.specialists s
            WHERE s.id = $1
              AND s.deleted_at IS NULL
              AND (NOT $2::boolean OR s.is_published)
        """
        row = await self.pool.fetchrow(query, specialist_id, public_only)
        if not row:
            return None
        d = dict(row)
        d["specializations"] = list(d.get("specializations") or [])
        return d

    async def _get_attributes(self, project_id: int) -> list[dict]:
        """Получить атрибуты проекта с именами типов, отсортированные по sort_order."""
        query = """
            SELECT
                iat.id   AS type_id,
                iat.name AS type_name,
                ia.value
            FROM mydb.project_attributes ia
            JOIN mydb.project_attribute_types iat
                ON iat.id = ia.project_attribute_type_id
            WHERE ia.project_id = $1
            ORDER BY iat.sort_order ASC, iat.id ASC
        """
        rows = await self.pool.fetch(query, project_id)
        return [dict(r) for r in rows]

    async def _get_technologies(self, project_id: int) -> list[str]:
        """Получить технологии/материалы проекта."""
        rows = await self.pool.fetch(
            """
            SELECT name
            FROM mydb.project_technologies
            WHERE project_id = $1
            ORDER BY lower(name), name
            """,
            project_id,
        )
        return [r["name"] for r in rows]

    async def _get_products(self, project_id: int, public_only: bool = False) -> list[dict]:
        """
        Получить товары, связанные с проектом.

        Для каждого товара возвращает thumbnail_url из product_images
        (первое по sort_order считается обложкой). `public_only` — для
        публичной карточки: только товары, которые откроются по нажатию
        (public_project_product_sql); без него — все живые, для редакторов.
        """
        public_filter = f"AND {public_project_product_sql('p')}" if public_only else ""
        query = f"""
            SELECT
                p.id,
                p.name,
                p.sku,
                p.price,
                p.old_price,
                p.discount_percent,
                p.unit,
                (SELECT g.company_id FROM mydb.productgroup g WHERE g.id = p.group_id) AS company_id,
                (
                    SELECT COALESCE(pi.thumbnail_url, pi.image_url)
                    FROM mydb.product_images pi
                    WHERE pi.product_id = p.id
                    ORDER BY pi.sort_order ASC NULLS LAST, pi.id ASC
                    LIMIT 1
                ) AS thumbnail_url
            FROM mydb.project_products ip
            JOIN mydb.products p ON p.id = ip.product_id
            WHERE ip.project_id = $1
              AND p.deleted_at IS NULL
              {public_filter}
            ORDER BY p.name ASC
        """
        rows = await self.pool.fetch(query, project_id)
        return [apply_company_discount(r) for r in rows]

    async def _get_images(self, project_id: int) -> list[dict]:
        """Получить изображения проекта, отсортированные по sort_order, затем по id."""
        query = """
            SELECT id, image_url, thumbnail_url, sort_order
            FROM mydb.project_images
            WHERE project_id = $1
            ORDER BY sort_order ASC, id ASC
        """
        rows = await self.pool.fetch(query, project_id)
        return [dict(r) for r in rows]

    async def add_image(
        self, project_id: int, image_url: str, thumbnail_url: str, sort_order: int = 0
    ) -> dict:
        """Добавить изображение к проекту. Возвращает созданную запись."""
        row = await self.pool.fetchrow(
            """
            INSERT INTO mydb.project_images (project_id, image_url, thumbnail_url, sort_order)
            VALUES ($1, $2, $3, $4)
            RETURNING id, image_url, thumbnail_url, sort_order
            """,
            project_id,
            image_url,
            thumbnail_url,
            sort_order,
        )
        return dict(row)

    async def add_image_with_limit(
        self, project_id: int, image_url: str, thumbnail_url: str, max_images: int
    ) -> dict | None:
        """Одно фото — частный случай пачки. None, если лимит исчерпан."""
        added = await self.add_images_with_limit(
            project_id,
            [{"image_url": image_url, "thumbnail_url": thumbnail_url}],
            max_images,
        )
        return added[0] if added else None

    async def add_images_with_limit(
        self, project_id: int, images: list[dict], max_images: int
    ) -> list[dict] | None:
        """Добавить фото в конец, в переданном порядке, под блокировкой проекта.

        Блокировка — чтобы два параллельных сохранения не обошли лимит вдвоём:
        каждое видело бы 19 и добавляло своё. Всё или ничего: None, если вместе
        с уже привязанными выйдет больше `max_images`.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock($1, $2)", 42_001, project_id)
                count = await conn.fetchval(
                    "SELECT COUNT(*) FROM mydb.project_images WHERE project_id = $1",
                    project_id,
                )
                if count + len(images) > max_images:
                    return None
                rows = await conn.fetch(
                    """
                    WITH base AS (
                        SELECT COALESCE(MAX(sort_order), -1) AS top
                        FROM mydb.project_images
                        WHERE project_id = $1
                    )
                    INSERT INTO mydb.project_images (project_id, image_url, thumbnail_url, sort_order)
                    SELECT $1, t.image_url, t.thumbnail_url, base.top + t.ord
                    FROM unnest($2::text[], $3::text[]) WITH ORDINALITY
                         AS t(image_url, thumbnail_url, ord), base
                    RETURNING id, image_url, thumbnail_url, sort_order
                    """,
                    project_id,
                    [image["image_url"] for image in images],
                    [image["thumbnail_url"] for image in images],
                )
                return sorted((dict(row) for row in rows), key=lambda row: row["sort_order"])

    async def delete_image(self, image_id: int) -> bool:
        """Удалить изображение проекта по ID. Возвращает True, если запись была найдена и удалена."""
        result = await self.pool.execute(
            "DELETE FROM mydb.project_images WHERE id = $1",
            image_id,
        )
        return int(result.split()[-1]) > 0

    async def get_image_by_id(self, image_id: int) -> dict | None:
        """Получить изображение проекта по ID. Возвращает None, если не найдено."""
        row = await self.pool.fetchrow(
            "SELECT id, project_id, image_url, thumbnail_url, sort_order FROM mydb.project_images WHERE id = $1",
            image_id,
        )
        return dict(row) if row else None

    async def update_images_order(
        self, project_id: int, items: list[dict]
    ) -> list[dict]:
        """
        Обновить sort_order для изображений проекта в одной транзакции.

        items — список словарей с ключами id и sort_order.
        Игнорирует id, не принадлежащие данному project_id.
        Возвращает актуальный список изображений после обновления.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.executemany(
                    """
                    UPDATE mydb.project_images
                    SET sort_order = $1
                    WHERE id = $2 AND project_id = $3
                    """,
                    [(item["sort_order"], item["id"], project_id) for item in items],
                )
        return await self._get_images(project_id)

    # --- Specialist lookup ---

    async def get_specialist_by_user_id(self, user_id: int) -> dict | None:
        """Получить запись специалиста по user_id. Возвращает None, если не найдена или удалена."""
        query = """
            SELECT id, user_id
            FROM mydb.specialists
            WHERE user_id = $1
              AND deleted_at IS NULL
        """
        row = await self.pool.fetchrow(query, user_id)
        return dict(row) if row else None

    async def get_specialist_by_id(self, specialist_id: int) -> dict | None:
        """Найти действующего специалиста по ID."""
        row = await self.pool.fetchrow(
            """
            SELECT id, user_id
            FROM mydb.specialists
            WHERE id = $1 AND deleted_at IS NULL
            """,
            specialist_id,
        )
        return dict(row) if row else None

    async def get_residential_complex(self, rc_id: int) -> dict | None:
        """ЖК из справочника (для проверки поля проекта)."""
        row = await self.pool.fetchrow(
            "SELECT id, city_id, name, is_active FROM mydb.residential_complexes WHERE id = $1",
            rc_id,
        )
        return dict(row) if row else None

    async def city_exists(self, city_id: int) -> bool:
        return bool(await self.pool.fetchval("SELECT 1 FROM mydb.cities WHERE id = $1", city_id))

    # --- Project write operations ---

    async def create_project(self, data: dict) -> dict | None:
        """
        Создать новый проект.

        data — словарь с обязательными ключами: name, type.
        Опциональные: description, is_active, is_published, specialist_id.
        Возвращает полную карточку созданного проекта.
        """
        columns = list(data.keys())
        placeholders = [f"${i + 1}" for i in range(len(columns))]
        values = list(data.values())

        query = f"""
            INSERT INTO mydb.projects ({', '.join(columns)})
            VALUES ({', '.join(placeholders)})
            RETURNING id
        """
        project_id: int = await self.pool.fetchval(query, *values)
        return await self.get_by_id_full(project_id)

    async def update_project(
        self, project_id: int, fields: dict, mark_manual: bool = False
    ) -> dict | None:
        """
        Обновить проект по ID (только переданные поля).

        Автоматически обновляет updated_at через триггер БД.
        Возвращает None, если проект не найден или удалён.
        """
        if not fields and not mark_manual:
            return await self.get_by_id_full(project_id)

        set_parts = []
        params = []
        idx = 1
        for key, val in fields.items():
            set_parts.append(f"{key} = ${idx}")
            params.append(val)
            idx += 1
        if mark_manual:
            set_parts.append("manual_edited_at = now()")

        params.append(project_id)
        query = f"""
            UPDATE mydb.projects
            SET {', '.join(set_parts)}
            WHERE id = ${idx} AND deleted_at IS NULL
            RETURNING id
        """
        row = await self.pool.fetchrow(query, *params)
        if not row:
            return None
        return await self.get_by_id_full(project_id)

    async def mark_manual_edit(self, project_id: int) -> None:
        """Отметить self-service правку проекта его владельцем-специалистом."""
        await self.pool.execute(
            """
            UPDATE mydb.projects
            SET manual_edited_at = now()
            WHERE id = $1 AND deleted_at IS NULL
            """,
            project_id,
        )

    async def soft_delete_project(self, project_id: int) -> bool:
        """
        Мягкое удаление проекта: устанавливает deleted_at = NOW().

        Возвращает True, если запись была найдена и помечена. False — если не найдена.
        """
        query = """
            UPDATE mydb.projects
            SET deleted_at = NOW()
            WHERE id = $1 AND deleted_at IS NULL
        """
        result = await self.pool.execute(query, project_id)
        affected = int(result.split()[-1])
        return affected > 0

    # --- Product link operations ---

    async def validate_product_ids(self, product_ids: list[int]) -> list[int]:
        """
        Проверить, что все переданные product_id существуют в mydb.products.

        Возвращает список ID, которые НЕ найдены в БД (пустой список — всё ок).
        """
        rows = await self.pool.fetch(
            """
            SELECT id FROM mydb.products
            WHERE id = ANY($1::int[])
              AND deleted_at IS NULL
            """,
            product_ids,
        )
        found_ids = {r["id"] for r in rows}
        return [pid for pid in product_ids if pid not in found_ids]

    async def add_products_to_project(
        self, project_id: int, product_ids: list[int]
    ) -> int:
        """
        Добавить товары в проект. ON CONFLICT DO NOTHING.

        Возвращает количество фактически добавленных строк.
        """
        result = await self.pool.execute(
            """
            INSERT INTO mydb.project_products (project_id, product_id)
            SELECT $1, unnest($2::int[])
            ON CONFLICT DO NOTHING
            """,
            project_id,
            product_ids,
        )
        affected = int(result.split()[-1])
        return affected

    async def remove_product_from_project(
        self, project_id: int, product_id: int
    ) -> bool:
        """
        Удалить товар из проекта.

        Возвращает True, если связь была найдена и удалена. False — если не существовала.
        """
        result = await self.pool.execute(
            """
            DELETE FROM mydb.project_products
            WHERE project_id = $1 AND product_id = $2
            """,
            project_id,
            product_id,
        )
        affected = int(result.split()[-1])
        return affected > 0

    async def replace_products(
        self, project_id: int, product_ids: list[int]
    ) -> list[dict]:
        """
        Полностью заменить список товаров проекта: DELETE + INSERT в одной транзакции.

        Возвращает актуальный список товаров после замены.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "DELETE FROM mydb.project_products WHERE project_id = $1",
                    project_id,
                )
                if product_ids:
                    # Убираем дубликаты из product_ids, если они есть
                    unique_product_ids = list(dict.fromkeys(product_ids))
                    await conn.executemany(
                        """
                        INSERT INTO mydb.project_products (project_id, product_id)
                        VALUES ($1, $2) ON CONFLICT DO NOTHING
                        """,
                        [(project_id, pid) for pid in unique_product_ids],
                    )

        return await self._get_products(project_id)

    # --- Attribute operations ---

    async def replace_attributes(
        self, project_id: int, attributes: list[dict]
    ) -> list[dict]:
        """
        Полностью заменить атрибуты проекта: DELETE + INSERT в одной транзакции.

        attributes — список словарей с ключами type_id и value.
        Возвращает актуальный список атрибутов после замены.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "DELETE FROM mydb.project_attributes WHERE project_id = $1",
                    project_id,
                )
                if attributes:
                    await conn.executemany(
                        """
                        INSERT INTO mydb.project_attributes
                            (project_id, project_attribute_type_id, value)
                        VALUES ($1, $2, $3)
                        """,
                        [(project_id, a["type_id"], a["value"]) for a in attributes],
                    )

        return await self._get_attributes(project_id)

    async def replace_technologies(
        self, project_id: int, technologies: list[str]
    ) -> list[str]:
        """
        Полностью заменить технологии/материалы проекта: DELETE + INSERT в одной транзакции.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "DELETE FROM mydb.project_technologies WHERE project_id = $1",
                    project_id,
                )
                if technologies:
                    await conn.executemany(
                        """
                        INSERT INTO mydb.project_technologies (project_id, name)
                        VALUES ($1, $2)
                        ON CONFLICT (project_id, name) DO NOTHING
                        """,
                        [(project_id, name) for name in technologies],
                    )

        return await self._get_technologies(project_id)

    # --- Attribute types CRUD ---

    async def list_attribute_types(self) -> list[dict]:
        """Получить все типы атрибутов, отсортированные по sort_order, затем по id."""
        rows = await self.pool.fetch(
            """
            SELECT id, name, sort_order
            FROM mydb.project_attribute_types
            ORDER BY sort_order ASC, id ASC
            """
        )
        return [dict(r) for r in rows]

    async def get_attribute_type_by_id(self, type_id: int) -> dict | None:
        """Получить тип атрибута по ID. Возвращает None, если не найден."""
        row = await self.pool.fetchrow(
            "SELECT id, name, sort_order FROM mydb.project_attribute_types WHERE id = $1",
            type_id,
        )
        return dict(row) if row else None

    async def get_attribute_type_by_name(self, name: str) -> dict | None:
        """Получить тип атрибута по имени. Используется для проверки уникальности."""
        row = await self.pool.fetchrow(
            "SELECT id, name, sort_order FROM mydb.project_attribute_types WHERE name = $1",
            name,
        )
        return dict(row) if row else None

    async def create_attribute_type(self, name: str, sort_order: int) -> dict:
        """
        Создать новый тип атрибута.

        Возвращает созданную запись.
        """
        row = await self.pool.fetchrow(
            """
            INSERT INTO mydb.project_attribute_types (name, sort_order)
            VALUES ($1, $2)
            RETURNING id, name, sort_order
            """,
            name,
            sort_order,
        )
        return dict(row)

    async def update_attribute_type(
        self, type_id: int, fields: dict
    ) -> dict | None:
        """
        Обновить тип атрибута (только переданные поля).

        Возвращает None, если запись не найдена.
        """
        if not fields:
            return await self.get_attribute_type_by_id(type_id)

        set_parts = []
        params = []
        idx = 1
        for key, val in fields.items():
            set_parts.append(f"{key} = ${idx}")
            params.append(val)
            idx += 1

        params.append(type_id)
        query = f"""
            UPDATE mydb.project_attribute_types
            SET {', '.join(set_parts)}
            WHERE id = ${idx}
            RETURNING id, name, sort_order
        """
        row = await self.pool.fetchrow(query, *params)
        return dict(row) if row else None

    async def delete_attribute_type(self, type_id: int) -> bool:
        """
        Физически удалить тип атрибута (CASCADE удалит все project_attributes с этим type_id).

        Возвращает True, если запись была найдена и удалена.
        """
        result = await self.pool.execute(
            "DELETE FROM mydb.project_attribute_types WHERE id = $1",
            type_id,
        )
        affected = int(result.split()[-1])
        return affected > 0

    # --- Plan operations ---

    async def get_plans(self, project_id: int) -> list[dict]:
        """Получить планировки проекта, отсортированные по sort_order, затем по id."""
        rows = await self.pool.fetch(
            """
            SELECT id, file_url, thumbnail_url, file_name, content_type, sort_order
            FROM mydb.project_plans
            WHERE project_id = $1
            ORDER BY sort_order ASC, id ASC
            """,
            project_id,
        )
        return [dict(r) for r in rows]

    async def add_plan(
        self,
        project_id: int,
        file_url: str,
        thumbnail_url: str | None,
        file_name: str,
        content_type: str,
        sort_order: int = 0,
    ) -> dict:
        """Добавить планировку к проекту. Возвращает созданную запись."""
        row = await self.pool.fetchrow(
            """
            INSERT INTO mydb.project_plans
                (project_id, file_url, thumbnail_url, file_name, content_type, sort_order)
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING id, file_url, thumbnail_url, file_name, content_type, sort_order
            """,
            project_id,
            file_url,
            thumbnail_url,
            file_name,
            content_type,
            sort_order,
        )
        return dict(row)

    async def add_plans_with_limit(
        self, project_id: int, plans: list[dict], max_plans: int
    ) -> list[dict] | None:
        """Добавить планировки в конец, в переданном порядке, под блокировкой проекта.

        Как `add_images_with_limit`: два параллельных сохранения не обойдут
        лимит вдвоём. Всё или ничего: None, если вместе с уже привязанными
        выйдет больше `max_plans`.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("SELECT pg_advisory_xact_lock($1, $2)", 42_003, project_id)
                count = await conn.fetchval(
                    "SELECT COUNT(*) FROM mydb.project_plans WHERE project_id = $1",
                    project_id,
                )
                if count + len(plans) > max_plans:
                    return None
                rows = await conn.fetch(
                    """
                    WITH base AS (
                        SELECT COALESCE(MAX(sort_order), -1) AS top
                        FROM mydb.project_plans
                        WHERE project_id = $1
                    )
                    INSERT INTO mydb.project_plans
                        (project_id, file_url, thumbnail_url, file_name, content_type, sort_order)
                    SELECT $1, t.file_url, t.thumbnail_url, t.file_name, t.content_type, base.top + t.ord
                    FROM unnest($2::text[], $3::text[], $4::text[], $5::text[]) WITH ORDINALITY
                         AS t(file_url, thumbnail_url, file_name, content_type, ord), base
                    RETURNING id, file_url, thumbnail_url, file_name, content_type, sort_order
                    """,
                    project_id,
                    [plan["file_url"] for plan in plans],
                    [plan.get("thumbnail_url") for plan in plans],
                    [plan["file_name"] for plan in plans],
                    [plan["content_type"] for plan in plans],
                )
                return sorted((dict(row) for row in rows), key=lambda row: row["sort_order"])

    async def get_plan_by_id(self, plan_id: int) -> dict | None:
        """Получить планировку по ID. Возвращает None, если не найдена."""
        row = await self.pool.fetchrow(
            """
            SELECT id, project_id, file_url, thumbnail_url, file_name, content_type, sort_order
            FROM mydb.project_plans
            WHERE id = $1
            """,
            plan_id,
        )
        return dict(row) if row else None

    async def delete_plan(self, plan_id: int) -> bool:
        """Удалить планировку по ID. Возвращает True, если запись найдена и удалена."""
        result = await self.pool.execute(
            "DELETE FROM mydb.project_plans WHERE id = $1",
            plan_id,
        )
        return int(result.split()[-1]) > 0

    async def update_plans_order(
        self, project_id: int, items: list[dict]
    ) -> list[dict]:
        """
        Обновить sort_order для планировок проекта в одной транзакции.
        items — список словарей с ключами id и sort_order.
        Игнорирует id, не принадлежащие данному project_id.
        Возвращает актуальный список планировок после обновления.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.executemany(
                    """
                    UPDATE mydb.project_plans
                    SET sort_order = $1
                    WHERE id = $2 AND project_id = $3
                    """,
                    [(item["sort_order"], item["id"], project_id) for item in items],
                )
        return await self.get_plans(project_id)

    # --- projects_count helper (used by specialist detail) ---

    async def count_published_by_specialist(self, specialist_id: int) -> int:
        """Количество опубликованных и не удалённых проектов специалиста."""
        return await self.pool.fetchval(
            """
            SELECT COUNT(*)
            FROM mydb.projects
            WHERE specialist_id = $1
              AND is_active = true
              AND is_published = true
              AND deleted_at IS NULL
            """,
            specialist_id,
        )


def _with_object_place(row: dict) -> dict:
    """Город и ЖК объекта — вложенными {id, name}, площадь — числом, а не Decimal."""
    city_name = row.pop("object_city_name", None)
    rc_name = row.pop("residential_complex_name", None)
    row["object_city"] = (
        {"id": row["object_city_id"], "name": city_name} if row.get("object_city_id") else None
    )
    row["residential_complex"] = (
        {"id": row["residential_complex_id"], "name": rc_name}
        if row.get("residential_complex_id")
        else None
    )
    if row.get("area_m2") is not None:
        row["area_m2"] = float(row["area_m2"])
    return row
