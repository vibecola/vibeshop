import asyncio
from dataclasses import dataclass
from datetime import date

import asyncpg

from app.exceptions import CityNotFound, SegmentNotFound
from app.repositories.content_analytics import video_published
from app.utils.logging import get_logger

logger = get_logger("repositories.specialists")


@dataclass(frozen=True)
class PriorityRankUpdateResult:
    affected_ids: list[int]
    missing_ids: list[int]
    wrong_role_ids: list[int]


# Columns returned for a full specialist detail row
_SPECIALIST_DETAIL_COLS = """
    s.id,
    s.user_id,
    s.company_id,
    s.role,
    s.full_name,
    s.about,
    s.experience_years,
    s.phone_number,
    s.email,
    s.avatar,
    s.avatar_thumbnail,
    s.is_active,
    s.is_verified,
    s.created_at,
    s.updated_at
"""


class SpecialistRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    # --- Specialists ---

    async def list_specialists(
        self,
        role: str | None = None,
        specialization_id: int | None = None,
        city_id: int | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        """
        Список активных специалистов с фильтрацией.

        Возвращает (items, total). Фильтр по role, specialization_id и/или city_id применяется
        динамически через накопление условий.
        """
        # Удалённый аккаунт снимает специалиста с витрины, но флаги самого
        # профиля не трогает (чтобы восстановление в грейсе вернуло прежнее
        # состояние) — поэтому публичный список смотрит на владельца.
        conditions = [
            "s.is_active = TRUE",
            "s.is_published = TRUE",
            "s.deleted_at IS NULL",
            "NOT EXISTS (SELECT 1 FROM mydb.users u"
            " WHERE u.id = s.user_id AND u.deleted_at IS NOT NULL)",
        ]
        params: list = []
        idx = 1

        if role is not None:
            conditions.append(f"s.role = ${idx}")
            params.append(role)
            idx += 1

        if specialization_id is not None:
            conditions.append(
                f"EXISTS ("
                f"  SELECT 1 FROM mydb.specialist_specializations ss"
                f"  WHERE ss.specialist_id = s.id AND ss.specialization_id = ${idx}"
                f")"
            )
            params.append(specialization_id)
            idx += 1

        if city_id is not None:
            conditions.append(
                f"(s.is_nationwide = TRUE OR EXISTS ("
                f"  SELECT 1 FROM mydb.city_specialist cs"
                f"  WHERE cs.specialist_id = s.id AND cs.city_id = ${idx}"
                f"))"
            )
            params.append(city_id)
            idx += 1

        where_clause = " AND ".join(conditions)

        count_query = f"SELECT COUNT(*) FROM mydb.specialists s WHERE {where_clause}"
        total: int = await self.pool.fetchval(count_query, *params)

        list_query = f"""
            SELECT
                s.id,
                s.role,
                s.full_name,
                s.about,
                s.experience_years,
                s.avatar,
                s.avatar_thumbnail,
                s.is_verified,
                s.is_published,
                s.is_nationwide,
                s.call_time_from,
                s.call_time_to,
                s.created_at,
                s.priority_rank,
                COALESCE(
                    (SELECT array_agg(sp.name)
                     FROM mydb.specialist_specializations ss
                     JOIN mydb.specializations sp ON sp.id = ss.specialization_id
                     WHERE ss.specialist_id = s.id
                    ), ARRAY[]::text[]
                ) AS specializations,
                COALESCE(
                    (SELECT array_agg(seg.name)
                     FROM mydb.specialist_segments ssg
                     JOIN mydb.segments seg ON seg.id = ssg.segment_id
                     WHERE ssg.specialist_id = s.id
                    ), ARRAY[]::text[]
                ) AS segments
            FROM mydb.specialists s
            WHERE {where_clause}
            ORDER BY s.created_at DESC
            LIMIT ${idx} OFFSET ${idx + 1}
        """
        params.extend([limit, offset])
        rows = await self.pool.fetch(list_query, *params)

        result = []
        for r in rows:
            d = dict(r)
            d["specializations"] = list(d.get("specializations") or [])
            d["segments"] = list(d.get("segments") or [])
            result.append(d)
        return result, total

    async def get_by_id(self, specialist_id: int, include_login: bool = False) -> dict | None:
        """
        Получить специалиста по ID вместе со списком его специализаций,
        городами, контактами, опубликованными интерьерами
        и количеством опубликованных интерьеров.
        Возвращает None, если не найден или помечен как удалённый.

        include_login=True добавляет логин (username) и email для входа связанного
        пользователя — только для администраторов.
        """
        login_column = (
            "(SELECT u.username FROM mydb.users u WHERE u.id = s.user_id) AS login, "
            "(SELECT u.email FROM mydb.users u WHERE u.id = s.user_id) AS login_email,"
            if include_login
            else ""
        )
        query = f"""
            SELECT
                s.id,
                s.user_id,
                (SELECT u.deleted_at FROM mydb.users u WHERE u.id = s.user_id)
                    AS owner_deleted_at,
                s.company_id,
                s.role,
                s.full_name,
                s.about,
                s.experience_years,
                s.phone_number,
                s.email,
                s.avatar,
                s.avatar_thumbnail,
                s.is_active,
                s.is_verified,
                s.is_published,
                s.is_nationwide,
                s.call_time_from,
                s.call_time_to,
                s.created_at,
                s.updated_at,
                s.priority_rank,
                s.availability_status,
                s.busy_until,
                s.availability_confirmed_at,
                s.min_order_rub,
                s.pricing_note,
                (s.search_indexing_at IS NOT NULL) AS search_indexing,
                {login_column}
                (
                    SELECT COUNT(*)
                    FROM mydb.projects i
                    WHERE i.specialist_id = s.id
                      AND i.is_active = true
                      AND i.is_published = true
                      AND i.deleted_at IS NULL
                ) AS projects_count
            FROM mydb.specialists s
            WHERE s.id = $1
              AND s.deleted_at IS NULL
        """
        row = await self.pool.fetchrow(query, specialist_id)
        if not row:
            return None

        result = dict(row)

        specializations, segments, cities, contacts, projects, education = await asyncio.gather(
            self._get_specializations(specialist_id),
            self.get_segments(specialist_id),
            self.get_cities(specialist_id),
            self.get_contacts_by_specialist_id(specialist_id),
            self._get_published_projects(specialist_id),
            self.get_education_by_specialist_id(specialist_id),
        )
        result["specializations"] = specializations
        result["segments"] = segments
        result["cities"] = cities
        result["contacts"] = contacts
        result["projects"] = projects
        result["education"] = education
        return result

    async def _get_published_projects(self, specialist_id: int) -> list[dict]:
        """Получить опубликованные проекты специалиста с thumbnail первого изображения."""
        query = """
            SELECT
                i.id,
                i.name,
                i.type,
                i.is_idea,
                i.created_at,
                (SELECT ii.thumbnail_url FROM mydb.project_images ii
                 WHERE ii.project_id = i.id ORDER BY ii.sort_order ASC, ii.id ASC LIMIT 1) AS thumbnail_url
            FROM mydb.projects i
            WHERE i.specialist_id = $1
              AND i.is_active = true
              AND i.is_published = true
              AND i.deleted_at IS NULL
            ORDER BY i.created_at DESC
        """
        rows = await self.pool.fetch(query, specialist_id)
        return [dict(r) for r in rows]

    async def get_published_videos(self, specialist_id: int) -> list[dict]:
        """Опубликованные ролики специалиста для публичной карточки.

        author_type проверяется вместе с author_id: id компаний и специалистов
        из разных последовательностей. hls_master_url не выбирается намеренно:
        плеер получает манифест только через GET /video-posts/{ref}/playlist.
        """
        query = f"""
            SELECT
                v.id,
                v.title,
                v.description,
                v.poster_url,
                v.duration_seconds,
                v.width,
                v.height,
                v.created_at
            FROM mydb.video_posts v
            WHERE v.author_type = 'specialist'
              AND v.author_id = $1
              AND v.deleted_at IS NULL
              AND {video_published("v")}
            ORDER BY v.created_at DESC, v.id DESC
        """
        rows = await self.pool.fetch(query, specialist_id)
        return [dict(r) for r in rows]

    async def _get_specializations(self, specialist_id: int) -> list[dict]:
        """Получить все специализации конкретного специалиста."""
        query = """
            SELECT
                sp.id,
                sp.name,
                sp.role,
                sp.description
            FROM mydb.specializations sp
            JOIN mydb.specialist_specializations ss ON sp.id = ss.specialization_id
            WHERE ss.specialist_id = $1
            ORDER BY sp.name
        """
        rows = await self.pool.fetch(query, specialist_id)
        return [dict(r) for r in rows]

    async def get_segments(self, specialist_id: int) -> list[dict]:
        """Получить все сегменты конкретного специалиста."""
        query = """
            SELECT seg.id, seg.slug, seg.name, seg.sort_order
            FROM mydb.segments seg
            JOIN mydb.specialist_segments ss ON seg.id = ss.segment_id
            WHERE ss.specialist_id = $1
            ORDER BY seg.sort_order, seg.name, seg.id
        """
        rows = await self.pool.fetch(query, specialist_id)
        return [dict(r) for r in rows]

    # --- Specializations ---

    async def list_specializations(self, role: str | None = None) -> list[dict]:
        """
        Получить все специализации, опционально отфильтровав по role.
        Результат отсортирован по name.
        """
        if role is not None:
            query = """
                SELECT id, name, role, description
                FROM mydb.specializations
                WHERE role = $1
                ORDER BY name
            """
            rows = await self.pool.fetch(query, role)
        else:
            query = """
                SELECT id, name, role, description
                FROM mydb.specializations
                ORDER BY name
            """
            rows = await self.pool.fetch(query)

        return [dict(r) for r in rows]

    # --- Specialist write operations ---

    async def create_specialist(self, data: dict) -> dict:
        """
        Создать нового специалиста.

        data — словарь с ключами: full_name, role и любые опциональные поля.
        Возвращает полную карточку специалиста со списком специализаций.
        """
        columns = list(data.keys())
        placeholders = [f"${i + 1}" for i in range(len(columns))]
        values = list(data.values())

        query = f"""
            INSERT INTO mydb.specialists ({', '.join(columns)})
            VALUES ({', '.join(placeholders)})
            RETURNING
                id, user_id, company_id, role, full_name, about,
                experience_years, phone_number, email, avatar, avatar_thumbnail,
                is_active, is_verified, is_published, call_time_from, call_time_to,
                priority_rank, created_at, updated_at
        """
        row = await self.pool.fetchrow(query, *values)
        result = dict(row)
        result["specializations"] = []
        result["segments"] = []
        return result

    async def update_specialist(self, specialist_id: int, fields: dict) -> dict | None:
        """
        Обновить специалиста по ID (только переданные поля).

        Автоматически обновляет updated_at = NOW().
        Возвращает None, если специалист не найден или помечен как удалённый.
        """
        if not fields:
            return await self.get_by_id(specialist_id)

        set_parts = []
        params = []
        idx = 1
        for key, val in fields.items():
            set_parts.append(f"{key} = ${idx}")
            params.append(val)
            idx += 1

        params.append(specialist_id)
        query = f"""
            UPDATE mydb.specialists
            SET {', '.join(set_parts)}, updated_at = NOW()
            WHERE id = ${idx} AND deleted_at IS NULL
            RETURNING
                id, user_id, company_id, role, full_name, about,
                experience_years, phone_number, email, avatar, avatar_thumbnail,
                is_active, is_verified, is_published, call_time_from, call_time_to,
                priority_rank, availability_status, busy_until, availability_confirmed_at,
                min_order_rub, pricing_note,
                created_at, updated_at
        """
        row = await self.pool.fetchrow(query, *params)
        if not row:
            return None
        result = dict(row)
        result["specializations"] = await self._get_specializations(specialist_id)
        result["segments"] = await self.get_segments(specialist_id)
        return result

    async def soft_delete_specialist(self, specialist_id: int) -> bool:
        """
        Мягкое удаление специалиста: устанавливает deleted_at = NOW().

        Возвращает True, если запись была найдена и помечена. False — если не найдена.
        """
        query = """
            UPDATE mydb.specialists
            SET deleted_at = NOW()
            WHERE id = $1 AND deleted_at IS NULL
        """
        result = await self.pool.execute(query, specialist_id)
        # asyncpg возвращает строку вида "UPDATE N"
        affected = int(result.split()[-1])
        return affected > 0

    async def count_contacts(self, specialist_id: int) -> int:
        """Количество контактов специалиста."""
        return await self.pool.fetchval(
            "SELECT COUNT(*) FROM mydb.specialist_contacts WHERE specialist_id = $1",
            specialist_id,
        )

    # --- Specialist-specialization link operations ---

    async def count_specializations(self, specialist_id: int) -> int:
        """Количество специализаций специалиста."""
        return await self.pool.fetchval(
            "SELECT COUNT(*) FROM mydb.specialist_specializations WHERE specialist_id = $1",
            specialist_id,
        )

    async def add_specialization_to_specialist(
        self, specialist_id: int, specialization_id: int
    ) -> bool:
        """
        Привязать специализацию к специалисту.

        Возвращает True, если связь создана. False — если связь уже существует (ON CONFLICT).
        """
        query = """
            INSERT INTO mydb.specialist_specializations (specialist_id, specialization_id)
            VALUES ($1, $2)
            ON CONFLICT DO NOTHING
        """
        result = await self.pool.execute(query, specialist_id, specialization_id)
        affected = int(result.split()[-1])
        return affected > 0

    async def remove_specialization_from_specialist(
        self, specialist_id: int, specialization_id: int
    ) -> bool:
        """
        Отвязать специализацию от специалиста.

        Возвращает True, если связь удалена. False — если связь не существовала.
        """
        query = """
            DELETE FROM mydb.specialist_specializations
            WHERE specialist_id = $1 AND specialization_id = $2
        """
        result = await self.pool.execute(query, specialist_id, specialization_id)
        affected = int(result.split()[-1])
        return affected > 0

    # --- Specialization write operations ---

    async def get_specialization_by_id(self, specialization_id: int) -> dict | None:
        """Получить специализацию по ID. Возвращает None, если не найдена."""
        query = """
            SELECT id, name, role, description
            FROM mydb.specializations
            WHERE id = $1
        """
        row = await self.pool.fetchrow(query, specialization_id)
        return dict(row) if row else None

    async def create_specialization(
        self,
        name: str,
        role: str,
        description: str | None,
    ) -> dict:
        """
        Создать новую специализацию.

        Возвращает созданную запись как словарь.
        """
        query = """
            INSERT INTO mydb.specializations (name, role, description)
            VALUES ($1, $2, $3)
            RETURNING id, name, role, description
        """
        row = await self.pool.fetchrow(query, name, role, description)
        return dict(row)

    async def update_specialization(
        self, specialization_id: int, fields: dict
    ) -> dict | None:
        """
        Обновить специализацию (только переданные поля).

        Возвращает None, если запись не найдена.
        """
        if not fields:
            return await self.get_specialization_by_id(specialization_id)

        set_parts = []
        params = []
        idx = 1
        for key, val in fields.items():
            set_parts.append(f"{key} = ${idx}")
            params.append(val)
            idx += 1

        params.append(specialization_id)
        query = f"""
            UPDATE mydb.specializations
            SET {', '.join(set_parts)}
            WHERE id = ${idx}
            RETURNING id, name, role, description
        """
        row = await self.pool.fetchrow(query, *params)
        return dict(row) if row else None

    async def delete_specialization(self, specialization_id: int) -> bool:
        """
        Физически удалить специализацию.

        Возвращает True, если запись была найдена и удалена.
        """
        result = await self.pool.execute(
            "DELETE FROM mydb.specializations WHERE id = $1", specialization_id
        )
        affected = int(result.split()[-1])
        return affected > 0

    # --- Contacts ---

    async def get_by_user_id(self, user_id: int) -> dict | None:
        """Получить специалиста по user_id. Возвращает None, если не найден или удалён."""
        query = """
            SELECT id, user_id, company_id, role, full_name, about,
                   experience_years, phone_number, email, avatar, avatar_thumbnail,
                   is_active, is_verified, is_published, call_time_from, call_time_to,
                   availability_status, busy_until, availability_confirmed_at,
                   search_indexing_at, created_at, updated_at
            FROM mydb.specialists
            WHERE user_id = $1
              AND deleted_at IS NULL
        """
        row = await self.pool.fetchrow(query, user_id)
        return dict(row) if row else None

    async def set_availability(
        self, specialist_id: int, status: str, busy_until: date | None
    ) -> dict | None:
        """Записать статус занятости и отметить подтверждение.

        `availability_confirmed_at` двигается на каждой записи, в том числе когда
        статус не изменился: повтор «свободен» — это и есть подтверждение.
        """
        row = await self.pool.fetchrow(
            """
            UPDATE mydb.specialists
            SET availability_status = $2,
                busy_until = $3,
                availability_confirmed_at = NOW(),
                updated_at = NOW()
            WHERE id = $1 AND deleted_at IS NULL
            RETURNING availability_status, busy_until, availability_confirmed_at
            """,
            specialist_id,
            status,
            busy_until,
        )
        return dict(row) if row else None

    async def set_search_indexing(
        self,
        specialist_id: int,
        *,
        granted: bool,
        consent_version: str,
        actor_user_id: int | None,
        ip: str | None,
        user_agent: str | None,
    ):
        """Включить или выключить показ профиля в поисковиках и записать это в журнал.

        Повторное включение не сдвигает `search_indexing_at`: дата — когда
        согласие дано впервые в текущем непрерывном периоде. Журнал пишется на
        каждый запрос, в том числе повторный: это след того, что человек снова
        видел текст и снова согласился.
        """
        async with self.pool.acquire() as conn, conn.transaction():
            since = await conn.fetchval(
                """
                UPDATE mydb.specialists
                SET search_indexing_at = CASE
                        WHEN $2 THEN COALESCE(search_indexing_at, now())
                        ELSE NULL
                    END
                WHERE id = $1 AND deleted_at IS NULL
                RETURNING search_indexing_at
                """,
                specialist_id,
                granted,
            )
            await conn.execute(
                """
                INSERT INTO mydb.specialist_search_consents
                    (specialist_id, granted, consent_version, actor_user_id, ip, user_agent)
                VALUES ($1, $2, $3, $4, $5::inet, $6)
                """,
                specialist_id,
                granted,
                consent_version,
                actor_user_id,
                ip,
                user_agent,
            )
        return since

    async def get_user_type(self, user_id: int) -> str | None:
        """Получить user_type пользователя по его ID. Возвращает None, если пользователь не найден."""
        return await self.pool.fetchval(
            "SELECT user_type FROM mydb.users WHERE id = $1", user_id
        )

    async def add_contacts(self, specialist_id: int, contacts: list[dict]) -> list[dict]:
        """
        Пакетно вставить контакты специалиста.

        contacts — список словарей с ключами name и value.
        Возвращает список вставленных записей.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                rows = await conn.fetch(
                    """
                    INSERT INTO mydb.specialist_contacts (specialist_id, name, value)
                    SELECT $1, c.name, c.value
                    FROM unnest($2::text[], $3::text[]) AS c(name, value)
                    RETURNING id, specialist_id, name, value, created_at
                    """,
                    specialist_id,
                    [c["name"] for c in contacts],
                    [c["value"] for c in contacts],
                )
        return [dict(r) for r in rows]

    async def replace_contacts(self, specialist_id: int, contacts: list[dict]) -> list[dict]:
        """
        Полностью заменить контакты специалиста: удалить старые, вставить новые — в одной транзакции.

        contacts — список словарей с ключами name и value. Может быть пустым.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "DELETE FROM mydb.specialist_contacts WHERE specialist_id = $1",
                    specialist_id,
                )
                if not contacts:
                    return []
                rows = await conn.fetch(
                    """
                    INSERT INTO mydb.specialist_contacts (specialist_id, name, value)
                    SELECT $1, c.name, c.value
                    FROM unnest($2::text[], $3::text[]) AS c(name, value)
                    RETURNING id, specialist_id, name, value, created_at
                    """,
                    specialist_id,
                    [c["name"] for c in contacts],
                    [c["value"] for c in contacts],
                )
        return [dict(r) for r in rows]

    async def get_contacts_by_specialist_id(self, specialist_id: int) -> list[dict]:
        """Получить все контакты специалиста по specialist_id."""
        query = """
            SELECT id, specialist_id, name, value, created_at
            FROM mydb.specialist_contacts
            WHERE specialist_id = $1
            ORDER BY id
        """
        rows = await self.pool.fetch(query, specialist_id)
        return [dict(r) for r in rows]

    async def delete_contact(self, contact_id: int, specialist_id: int) -> bool:
        """Удалить контакт. Возвращает True если удалён, False если не найден."""
        result = await self.pool.execute(
            "DELETE FROM mydb.specialist_contacts WHERE id = $1 AND specialist_id = $2",
            contact_id,
            specialist_id,
        )
        return int(result.split()[-1]) > 0

    # --- Avatar ---

    async def update_avatar(
        self,
        specialist_id: int,
        avatar_url: str | None,
        avatar_thumbnail_url: str | None = None,
    ) -> None:
        """Обновить avatar и avatar_thumbnail специалиста."""
        await self.pool.execute(
            "UPDATE mydb.specialists SET avatar = $1, avatar_thumbnail = $2, updated_at = NOW() WHERE id = $3",
            avatar_url,
            avatar_thumbnail_url,
            specialist_id,
        )

    async def avatar_in_use(self, url: str) -> bool:
        """Стоит ли этот файл аватаром или его превью хоть у одного специалиста.

        Удалённые профили считаются (их можно восстановить). Зовётся после смены
        ссылки — см. CompanyRepository.logo_in_use, правило то же.
        """
        return await self.pool.fetchval(
            "SELECT EXISTS (SELECT 1 FROM mydb.specialists WHERE avatar = $1 OR avatar_thumbnail = $1)",
            url,
        )

    async def get_avatar_urls(self, specialist_id: int) -> tuple[str | None, str | None]:
        """Получить avatar и avatar_thumbnail url для последующего удаления из MediaBucket."""
        row = await self.pool.fetchrow(
            "SELECT avatar, avatar_thumbnail FROM mydb.specialists WHERE id = $1 AND deleted_at IS NULL",
            specialist_id,
        )
        if row is None:
            return None, None
        return row["avatar"], row["avatar_thumbnail"]

    # --- Cities ---

    async def exists(self, specialist_id: int) -> bool:
        """Проверить существование специалиста по ID (без загрузки связанных данных)."""
        return await self.pool.fetchval(
            "SELECT 1 FROM mydb.specialists WHERE id = $1 AND deleted_at IS NULL",
            specialist_id,
        ) is not None

    async def set_cities(self, specialist_id: int, city_ids: list[int]) -> bool:
        """Синхронизирует города для специалиста (атомарно: добавляет новые, удаляет лишние)."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                current_rows = await conn.fetch(
                    "SELECT city_id FROM mydb.city_specialist WHERE specialist_id = $1",
                    specialist_id,
                )
                current_city_ids = {row["city_id"] for row in current_rows}

                new_city_ids = set(city_ids)
                to_add = new_city_ids - current_city_ids
                to_remove = current_city_ids - new_city_ids

                if to_remove:
                    await conn.execute(
                        "DELETE FROM mydb.city_specialist WHERE specialist_id = $1 AND city_id = ANY($2::int[])",
                        specialist_id,
                        list(to_remove),
                    )

                if to_add:
                    try:
                        await conn.execute(
                            """
                            INSERT INTO mydb.city_specialist (specialist_id, city_id)
                            SELECT $1, unnest($2::int[])
                            """,
                            specialist_id,
                            list(to_add),
                        )
                    except asyncpg.ForeignKeyViolationError:
                        raise CityNotFound("Один или несколько указанных городов не найдены")
        return True

    async def get_cities(self, specialist_id: int) -> list[dict]:
        """Получить список городов (id, name), в которых работает специалист."""
        query = """
            SELECT c.id, c.name
            FROM mydb.cities c
            JOIN mydb.city_specialist cs ON c.id = cs.city_id
            WHERE cs.specialist_id = $1
            ORDER BY c.name
        """
        rows = await self.pool.fetch(query, specialist_id)
        return [dict(r) for r in rows]

    # --- Segments ---

    async def list_segments(self) -> list[dict]:
        """Получить справочник сегментов (премиум/бизнес/стандарт и т.п.)."""
        query = "SELECT id, slug, name, sort_order FROM mydb.segments ORDER BY sort_order, name, id"
        rows = await self.pool.fetch(query)
        return [dict(r) for r in rows]

    async def create_segment(
        self, slug: str, name: str, sort_order: int | None = None
    ) -> dict:
        """Создать новый сегмент."""
        query = """
            INSERT INTO mydb.segments (slug, name, sort_order)
            SELECT $1, $2, COALESCE($3, COALESCE(MAX(sort_order), -1) + 1)
            FROM mydb.segments
            RETURNING id, slug, name, sort_order
        """
        row = await self.pool.fetchrow(query, slug, name, sort_order)
        return dict(row)

    async def get_segment_by_id(self, segment_id: int) -> dict | None:
        """Получить сегмент по ID."""
        row = await self.pool.fetchrow(
            "SELECT id, slug, name, sort_order FROM mydb.segments WHERE id = $1",
            segment_id,
        )
        return dict(row) if row else None

    async def update_segment(
        self, segment_id: int, *, slug: str, name: str
    ) -> dict | None:
        """Обновить название и slug сегмента."""
        query = """
            UPDATE mydb.segments
            SET slug = $1, name = $2
            WHERE id = $3
            RETURNING id, slug, name, sort_order
        """
        row = await self.pool.fetchrow(query, slug, name, segment_id)
        return dict(row) if row else None

    async def reorder_segments(self, items: list[dict]) -> None:
        """Update segment sort_order values in one transaction."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                for item in items:
                    await conn.execute(
                        "UPDATE mydb.segments SET sort_order = $1 WHERE id = $2",
                        item["sort_order"],
                        item["id"],
                    )

    async def delete_segment(self, segment_id: int) -> bool:
        """Удалить сегмент. Возвращает True, если запись была найдена и удалена."""
        result = await self.pool.execute(
            "DELETE FROM mydb.segments WHERE id = $1", segment_id
        )
        return int(result.split()[-1]) > 0

    async def get_specialist_ids_by_segment(self, segment_id: int) -> list[int]:
        """ID специалистов, привязанных к сегменту (для ресинка Typesense перед удалением сегмента)."""
        rows = await self.pool.fetch(
            "SELECT specialist_id FROM mydb.specialist_segments WHERE segment_id = $1",
            segment_id,
        )
        return [r["specialist_id"] for r in rows]

    async def set_segments(self, specialist_id: int, segment_ids: list[int]) -> bool:
        """Синхронизирует сегменты специалиста (атомарно: добавляет новые, удаляет лишние)."""
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                current_rows = await conn.fetch(
                    "SELECT segment_id FROM mydb.specialist_segments WHERE specialist_id = $1",
                    specialist_id,
                )
                current_segment_ids = {row["segment_id"] for row in current_rows}

                new_segment_ids = set(segment_ids)
                to_add = new_segment_ids - current_segment_ids
                to_remove = current_segment_ids - new_segment_ids

                if to_remove:
                    await conn.execute(
                        "DELETE FROM mydb.specialist_segments WHERE specialist_id = $1 AND segment_id = ANY($2::int[])",
                        specialist_id,
                        list(to_remove),
                    )

                if to_add:
                    try:
                        await conn.execute(
                            """
                            INSERT INTO mydb.specialist_segments (specialist_id, segment_id)
                            SELECT $1, unnest($2::int[])
                            """,
                            specialist_id,
                            list(to_add),
                        )
                    except asyncpg.ForeignKeyViolationError:
                        raise SegmentNotFound("Один или несколько указанных сегментов не найдены")
        return True

    # --- Priority rank ---

    async def set_priority_ranks(
        self,
        role: str,
        ids: list[int],
    ) -> PriorityRankUpdateResult:
        """
        Задаёт кураторский порядок выдачи внутри одной роли.

        Возвращает ID всех затронутых специалистов (для точечного ресинка в Typesense).
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                # Два одновременных reorder одной роли не должны перемешать ранги.
                await conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtext($1))",
                    f"specialists-priority:{role}",
                )

                candidate_rows = await conn.fetch(
                    """
                    SELECT id, role
                    FROM mydb.specialists
                    WHERE id = ANY($1::int[]) AND deleted_at IS NULL
                    FOR UPDATE
                    """,
                    ids,
                )
                requested_ids = set(ids)
                found_ids = {row["id"] for row in candidate_rows}
                missing_ids = sorted(requested_ids - found_ids)
                wrong_role_ids = sorted(
                    row["id"] for row in candidate_rows if row["role"] != role
                )

                if missing_ids or wrong_role_ids:
                    return PriorityRankUpdateResult([], missing_ids, wrong_role_ids)

                cleared_rows = await conn.fetch(
                    """
                    UPDATE mydb.specialists SET priority_rank = NULL, updated_at = NOW()
                    WHERE role = $1 AND priority_rank IS NOT NULL AND deleted_at IS NULL
                    RETURNING id
                    """,
                    role,
                )
                ranked_rows = []
                if ids:
                    ranked_rows = await conn.fetch(
                        """
                        UPDATE mydb.specialists AS s
                        SET priority_rank = data.rank, updated_at = NOW()
                        FROM unnest($2::int[]) WITH ORDINALITY AS data(id, rank)
                        WHERE s.role = $1 AND s.id = data.id AND s.deleted_at IS NULL
                        RETURNING s.id
                        """,
                        role,
                        ids,
                    )
        affected = {r["id"] for r in cleared_rows} | {r["id"] for r in ranked_rows}
        return PriorityRankUpdateResult(
            affected_ids=sorted(affected),
            missing_ids=[],
            wrong_role_ids=[],
        )

    # --- Education ---

    async def add_education(self, specialist_id: int, records: list[dict]) -> list[dict]:
        """
        Пакетно вставить записи об образовании специалиста.

        records — список словарей с ключами institution, degree (опц.), graduation_year (опц.).
        Возвращает список вставленных записей.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                rows = await conn.fetch(
                    """
                    INSERT INTO mydb.specialist_education
                        (specialist_id, institution, degree, graduation_year)
                    SELECT $1, e.institution, e.degree, e.graduation_year
                    FROM unnest($2::text[], $3::text[], $4::smallint[])
                        AS e(institution, degree, graduation_year)
                    RETURNING id, specialist_id, institution, degree, graduation_year, created_at
                    """,
                    specialist_id,
                    [r["institution"] for r in records],
                    [r.get("degree") for r in records],
                    [r.get("graduation_year") for r in records],
                )
        return [dict(r) for r in rows]

    async def replace_education(self, specialist_id: int, records: list[dict]) -> list[dict]:
        """
        Полностью заменить список образований специалиста: удалить старые, вставить новые.

        records — список словарей с ключами institution, degree, graduation_year. Может быть пустым.
        """
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "DELETE FROM mydb.specialist_education WHERE specialist_id = $1",
                    specialist_id,
                )
                if not records:
                    return []
                rows = await conn.fetch(
                    """
                    INSERT INTO mydb.specialist_education
                        (specialist_id, institution, degree, graduation_year)
                    SELECT $1, e.institution, e.degree, e.graduation_year
                    FROM unnest($2::text[], $3::text[], $4::smallint[])
                        AS e(institution, degree, graduation_year)
                    RETURNING id, specialist_id, institution, degree, graduation_year, created_at
                    """,
                    specialist_id,
                    [r["institution"] for r in records],
                    [r.get("degree") for r in records],
                    [r.get("graduation_year") for r in records],
                )
        return [dict(r) for r in rows]

    async def get_education_by_specialist_id(self, specialist_id: int) -> list[dict]:
        """Получить все записи об образовании специалиста."""
        query = """
            SELECT id, specialist_id, institution, degree, graduation_year, created_at
            FROM mydb.specialist_education
            WHERE specialist_id = $1
            ORDER BY graduation_year DESC NULLS LAST, id
        """
        rows = await self.pool.fetch(query, specialist_id)
        return [dict(r) for r in rows]
